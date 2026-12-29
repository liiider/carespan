"""固定入口只展示医生批准的独立说明或本人可见记录。普通问答不入档。"""
import json
import re

import evidence
import gateway
import knowledge
import records
from catalog import j
from core import Fault, require

GAP = '暂时没有找到适合您这个问题的说明。可以把问题提交给医生核对。'
CONFLICT = '相关说明不一致，请提交给医生核对。'
MATERIAL = re.compile('文章|患教|指南|文献|说明|规则|经验|课程|课件|《|准备|要带|需要带|带哪些|怎么带|材料|资料|'
                      '注意事项|笔记|依据|原文|怎么办|须知|怎么上传|如何上传|如何提交|怎么提交|需要什么')
URGENT = re.compile('急救|紧急|喘不上气|呼吸困难|失去意识|叫不醒|昏迷|大出血|无法呼吸|快救我')
CLINICAL = re.compile('吃.{0,6}药|加量|减量|用药|停药|换药|吃几|吃多少|剂量|开.{0,5}药|药量|处方|治疗方案|'
                      '诊断|确诊|复发|恶性|良性|严重[嘛吗不]|正常[嘛吗不]|[要需做]手术|手术[吗么]|有危险|'
                      '要不要.{0,4}(检查|治疗|住院)|病情|有没有问题|能不能.{0,4}药|药.{0,6}(停|换|减|加|翻倍)')
REFER = re.compile(r'^(那|这[个条份]|[它他她]|刚才|刚刚|上[条次面]|你说|您说|你刚|您刚|再说|再讲|再发|还需|还有|如果|假如)|刚才的|再说一遍')
REPEAT = re.compile(r'再说|再讲|再发|刚[刚才]说|上条|上一条')
FIELDS = ('提交状态', '医生公开回复', '个人随访安排', '任务清单', '最近填答记录')


def continue_question(question, previous):
    """短追问继承问题的指向。明确提到另一回执、日期或安排时重新定位。"""
    if not previous or URGENT.search(previous) or CLINICAL.search(previous):
        return question
    if records.RECEIPT.fullmatch(question.strip(' 。！？?')) and not records.RECEIPT.search(previous):
        if records.EDITION.search(previous) or records.PAST_FORM.search(previous):
            return previous + '\n' + question
    if (not REFER.search(question) or len(question) > 100 or records.PATH.search(question)
            or re.search(r'昨天|前天|今天|回执|\d+[-月/]\d+', question)):
        return question
    receipt = records.RECEIPT.search(previous)
    if (receipt and not re.search('上次|上一|最新|《', question)
            and (records.REPLY.search(question) or records.PAST_FORM.search(question) or records.EDITION.search(question))):
        return receipt[0] + ' ' + question
    if REPEAT.search(question) and not records.REPORT.search(question):
        return previous + '\n' + question
    if records.REPLY.search(question) and not records.REPORT.search(question):
        if records.REPORT.search(previous) or '回执' in previous or '转交' in previous:
            return previous + '\n' + question
    if (not records.REPLY.search(question) and not records.STATUS.search(question)
            and (MATERIAL.search(previous) or records.INSTRUCTIONS.search(previous))):
        return previous + '\n' + question
    return question


def follow_up(question, history):
    if not REFER.search(question) and not records.RECEIPT.fullmatch(question.strip(' 。！？?')):
        return question
    previous = ''
    for msg in history[-4:]:
        if msg['who'] == 'user':
            previous = continue_question(msg['content'], previous)
    return continue_question(question, previous)


def prepare(s, eid, question, history):
    e = s.enrollment(eid)
    if URGENT.search(question):
        return {'answer': '如情况紧急，请立即拨打 120 或就近寻求急救。这里不能实时处理急症，请不要等待网页回复。',
                'urgent': True}, None
    if CLINICAL.search(question):
        return {'answer': '涉及您个人的诊疗判断，请直接联系医生确认。', 'transfer': True}, None
    resolved = follow_up(question, history)
    choices = []
    answer = records.patient_answer(s, eid, resolved, choices)
    if answer:
        return {'answer': answer, 'record': True, 'choices': choices,
                'transfer': '未解析' in answer or '请联系医生' in answer}, None
    selection = knowledge.select(s, e, resolved)
    if selection['conflict']:
        return {'answer': CONFLICT, 'transfer': True}, None
    if not selection['refs'] and (MATERIAL.search(resolved) or records.INSTRUCTIONS.search(resolved)):
        return {'answer': GAP, 'transfer': True}, None
    # 已经消歧的问题不必附上对话。只在重复提问、仍需指代时保留最近一轮。
    last = next((x['content'] for x in reversed(history) if x['who'] == 'user'), '')
    repeat = not selection['refs'] and resolved == question and (question == last or REFER.search(question))
    recent = history[-2:] if repeat and history and history[-1]['who'] == 'assistant' else history[-1:] if repeat else ()
    messages, citations = evidence.prepare(s, eid, resolved, recent, selection=selection)
    if citations:
        # 适用条件已由服务端核对，匹配说明不需要读取病程和本轮的其余对话。
        payload = json.loads(messages[-1]['content'])
        payload['当前资料'] = {'参考摘录': payload['当前资料']['参考摘录']}
        messages[-1]['content'] = j(payload)
        messages[0]['content'] += ('\n本轮只做说明匹配。选出能直接回答问题的参考摘录，按相关度只返回 JSON '
                                   '{"引用":[1]}，序号从 1 开始，最多两条。没有依据则返回 {"引用":[]}。')
    else:
        messages[0]['content'] += ('\n本轮只选择问题需要的已提供栏目。只返回 JSON 对象，例如 {"栏目":["任务清单"]}。'
                                   '可选栏目为' + '、'.join(FIELDS) + '。不能判断时返回 {"栏目":[]}。')
    return None, (messages, citations, selection)


def record_sections(facts):
    sections = {}
    for x in facts.get('提交状态', [])[:5]:
        sections.setdefault('提交状态', []).append(f"回执 {x['receipt']}　{x['title']} · {x['status']}")
    for x in facts.get('医生公开回复', [])[:5]:
        sections.setdefault('医生公开回复', []).append(f"回执 {x['receipt']} · 医生回复\n{x['content']}")
    plans = facts.get('个人随访安排')
    if isinstance(plans, list):
        sections['个人随访安排'] = ['随访安排　' + x['due'] + '　' + x['content'] for x in plans]
    tasks = facts.get('任务清单')
    if isinstance(tasks, dict):
        tasks = tasks.get('未完成', [])
    if isinstance(tasks, list):
        sections['任务清单'] = ['　'.join(str(x[k]) for k in ('标题', '任务日', '状态') if x.get(k))
                              for x in tasks[:10]] or ['目前没有待提交的任务。']
    for x in facts.get('最近填答记录', [])[:2]:
        sections.setdefault('最近填答记录', []).extend(v['题目'] + '　' + str(v['选择']) for v in x['作答'])
    return sections


def from_records(raw, messages):
    """只取本次允许的栏目。兼容仅回显单一公开值的文本模型，不接收新增事实。"""
    prompt = json.loads(messages[-1]['content'])
    facts = prompt.get('当前资料', {}).get('系统记录', {})
    question = prompt['用户提问']
    sections = record_sections(facts)
    try:
        keys = json.loads(raw).get('栏目')
    except (ValueError, AttributeError):
        keys = None
    if not isinstance(keys, list) or not all(isinstance(k, str) and k in FIELDS for k in keys):
        # 部分兼容服务返回列名和原值。只保留可由服务端按原值重建的整段文字。
        clean = re.sub('。{2,}', '。', raw.strip())
        if records.FOLLOW.search(question) or records.TASKS.search(question):
            for x in facts.get('医生公开回复', []):
                if clean == x['content']:
                    return {'answer': x['content'], 'record': True}
            label = re.fullmatch(r'(当前项目|随访项目|回答|答复|项目)([　 ：:]*)(.+)', clean)
            if label and label[3] == facts.get('当前项目'):
                return {'answer': label[1] + label[2] + facts['当前项目']}
        if re.search('任务|待交|待办', question):
            keys = ['任务清单']
        elif re.search('问卷|量表|选了|填了|作答', question):
            keys = ['最近填答记录']
        elif re.search('随访|随诊|进展', question) and not re.search('判断|好转|比较|变化|恶化', question):
            keys = list(FIELDS[:3])
        else:
            keys = []
    content = '\n'.join(line for k in dict.fromkeys(keys) for line in sections.get(k, []))
    if not content:
        return {'answer': GAP, 'transfer': True}
    return {'answer': content, 'record': True}


def reply(prepared, cfg):
    messages, citations, selection = prepared
    if not citations and gateway.cloud(cfg):
        return from_records('', messages)
    try:
        raw, _ = ('', {}) if gateway.cloud(cfg) else gateway.answer(messages, lambda _: None, cfg)
    except Fault:
        if not citations:
            local = from_records('', messages)
            if local.get('record'):
                return local
            raise Fault('AI 暂不可用，请联系医生', 503)
        raw = ''
    if not citations:
        return from_records(raw, messages)
    # 不允许模型改写获准原文或自行附上来源。模型离线时仍可按既定规则查阅说明。
    indices = list(range(1, min(len(citations), 2) + 1))
    try:
        chosen = json.loads(raw).get('引用')
        if isinstance(chosen, list) and all(type(i) is int and 1 <= i <= len(citations) for i in chosen):
            indices = list(dict.fromkeys(chosen))[:2]
    except (ValueError, AttributeError, TypeError):
        pass
    if not indices:
        return {'answer': GAP, 'transfer': True}
    return {'answer': '\n\n'.join(selection['refs'][i-1]['body'] for i in indices),
            'sources': [citations[i-1] for i in indices]}


def recheck(s, eid, question, history, prepared):
    direct, current = prepare(s, eid, question, history)
    require(not direct and prepared == current, '资料有更新，请重新提问。', 409)
