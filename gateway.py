"""模型边界。云端重新组装限定输入，不通过删字段或正则替换放行自由文本。"""
import json
import re

import case_review
import course
import grounding
import model
from catalog import j
from core import Fault

INTENTS = (
    ('任务|待办|待交|几项|工作台|待处理|待提交|待反馈|应发|超时|逾期', '核对待办和任务数量'),
    ('安排|计划|预约', '核对已有随访安排'),
    ('病程|变化|草稿|近况|记录|指标', '回顾本次管理记录'),
    ('文章|指南|知识|经验|材料|文献', '查找适用资料'),
    ('阶段|方案', '核对方案内容'),
    ('问卷|填答|选择', '核对填写记录'),
)
COUNTS = ('医生待处理数', '患者待提交数')
LAYOUT = ('待处理', '个人安排', '已知记录', '专业依据')
DRAFT_LAYOUT = ('已收到', '待补充', '获准说明', '既有安排')


def intent(q):
    return next((name for pattern, name in INTENTS if re.search(pattern, q)), '核对随访信息')


def cloud(cfg):
    return cfg.get('deployment_mode') == 'cloud'


def select(question, history, tools, cfg):
    if cfg.get('provider') == 'disabled':
        return {'names': [], 'ms': 0, 'unavailable': '模型未启用'}
    if cloud(cfg):
        question, history = intent(question), []
    return model.select_tools(question, history, tools, cfg=cfg)


def layout(cfg, *, drafting, facts, question=''):
    labels = DRAFT_LAYOUT if drafting else LAYOUT
    fields = {'任务': '组织随访反馈' if drafting else intent(question), '可选段落': labels}
    if cfg.get('cloud_counts') is True:
        fields['数量'] = {k: facts[k] for k in COUNTS if type(facts.get(k)) is int and 0 <= facts[k] < 1000000}
    messages = [
        {'role': 'system', 'content': '请按任务需要排列全部可选段落。仅返回 JSON 对象，键为“顺序”，值是段落名称数组。'},
        {'role': 'user', 'content': j(fields)},
    ]
    # 只使用可验证的排序结果。原文、事实、知识、医生改稿全部留在业务服务。
    raw, metrics = model.complete(messages, lambda _: None, cfg=cfg)
    try:
        selected = json.loads(raw)['顺序']
        if (isinstance(selected, list) and all(isinstance(x, str) for x in selected) and
                sorted(selected) == sorted(labels)):
            return selected, {**metrics, 'boundary': '云端仅编排段落'}
    except (ValueError, KeyError, TypeError):
        pass
    raise Fault('未取得有效段落顺序', 502)


def local_sections(data, question=''):
    facts = data.get('系统记录', {})
    pending = [f'{k} {facts[k]} 项' for k in COUNTS if k in facts]
    if '到期复查核对' in facts:
        review = facts['到期复查核对']
        pending.extend([f"截至 {review['截止']}，到期安排 {review['到期安排']} 项，到期待核对 {review['到期待核对']} 项。",
                        review['口径']])
        for row in review.get('依据', ()):
            pending.append(' · '.join(f'{k} {v}' for k, v in row.items()))
        if '依据' in review and review['到期安排'] > len(review['依据']):
            pending.append('仅列出最早到期的 20 项，请到工作台核对其余安排。')
    if '今日应发数' in facts:
        pending += [f"待反馈 {facts['待反馈数']} 项，需跟进 {facts['应跟进数']} 项。",
                    f"今日应发 {facts['今日应发数']} 项。待交任务中，已转发未逾期 {facts['已转发待交数']} 项，"
                    f"逾期 {facts['已逾期数']} 项。"]
    for x in facts.get('未解决事项', [])[:4]:
        follow = ' · ' + x['医生跟进日期'] + ' 跟进' if x.get('医生跟进日期') else ''
        pending.append(f"回执 {x['回执']} · {x['处理状态']}　{x['事项']}" + follow)
    for x in facts.get('患者待提交任务', [])[:4]:
        pending.append(f"患者待交 · {x['due']}　{x['title']}")
    if facts.get('待澄清'):
        pending.append(facts['待澄清'])
    for gap in facts.get('待补充与待核实', [])[:5]:
        location = '档案 ' + str(gap['document']) if gap.get('document') else '回执 ' + str(gap['todo']) if gap.get('todo') else ''
        pending.append('待核对　' + gap['text'] + (' · ' + location if location else ''))
    plan = facts.get('个人随访安排')
    arrangements = ([p['due'] + ' ' + p['content'] for p in plan] if isinstance(plan, list) else [plan] if plan else [])
    if facts.get('个人复诊预约'):
        arrangements.append(facts['个人复诊预约'])
    if facts.get('历史旅程安排（待核对）'):
        arrangements.append('历史旅程安排（待核对）　' + facts['历史旅程安排（待核对）'])
    records = [course.describe_change(x) for x in facts.get('上次以来的变化', [])[:6]]
    if '当前阶段' in facts and ('阶段' in question or facts.get('阶段确认')):
        marker = facts.get('阶段确认')
        line = '当前随访阶段　' + facts['当前阶段']
        if marker:
            line += (f" · {marker['状态']} · {marker['确认人']} · {marker['生效日期']} · 档案 {marker['档案']}"
                     f"\n核对依据　{marker['核对依据']}")
        records.append(line)
    if (isinstance(facts.get('任务清单'), list) and not facts.get('患者待提交任务')
            and (not facts.get('近期病程') or re.search('任务|几项|完成|终止|逾期', question))):
        for x in facts['任务清单'][:6]:
            records.append(f"{x['任务日']}　{x['标题']} · {x['状态']}")
    if '派发问卷数' in facts:
        records.append(f"派发问卷 {facts['派发问卷数']} 份")
        for x in facts.get('派发记录', [])[:6]:
            state = '已提交' if x['提交时间'] else '已终止' if x['终止时间'] else '患者待交'
            records.append(f"{x['派发时间']}　{x['标题']} · {state}")
    if '提交状态' in facts and not facts['提交状态']:
        records.append('未查到对应的提交记录。')
    replies = facts.get('医生公开回复', [])[:3]
    latest = {x['receipt'] for x in replies}
    for x in facts.get('提交状态', [])[:4]:
        if x['receipt'] not in latest or facts.get('待澄清'):
            records.append(f"回执 {x['receipt']}　{x['title']} · {x['status']}")
    for x in replies:
        records.append(f"回执 {x['receipt']} · 医生回复　{x['content']}")
    if '医生公开回复' in facts and not facts['医生公开回复'] and not facts.get('待澄清'):
        records.append('未查到对应的公开回复。')
    if not facts.get('待澄清') and '医生公开回复' not in facts:
        for x in facts.get('对应反馈', [])[:3]:
            records.append(f"回执 {x['回执']} · 医生已公开　{x['医生回复']}")
    for x in facts.get('近期病程', [])[:4]:
        if x['回执'] in latest and x.get('提交摘要') == '已提交监测记录':
            continue
        if not x.get('患者作答') or not facts.get('最近填答记录'):
            records.append(f"回执 {x['回执']}　{x.get('患者转交原话') or x.get('提交摘要') or x['事项']}")
    for x in facts.get('随访记录', [])[:3]:
        records.append(f"档案 {x['档案']} v{x['版本']} · {x['来源']}　{x['原文'][:500]}")
    for x in facts.get('原始资料', [])[:5]:
        records.append(f"档案 {x['档案']} · 报告日期 {x['报告日期']} · {x['状态']}")
    for x in ([] if facts.get('上次以来的变化') else facts.get('监测序列', [])[:6]):
        value = (x['记录'] + ' ' + x['单位']) if x['记录'] is not None else '未测 · ' + x['未测原因']
        records.append(f"{x['测量时间']}　{x['字段']}　{value} · {x['来源']} · 档案 {x['来源档案']}")
    for x in facts.get('观测记录', [])[:6]:
        if x['测量时间'] == '测量时间未记录':
            records.append(f"档案 {x['来源档案']}　{x['字段']}　{x['记录']} {x['单位']} · 测量时间未记录")
    for x in facts.get('最近填答记录', [])[:2]:
        pointer = f"回执 {x['回执']} · " if '回执' in x else ''
        records.append(pointer + x['提交日'] + '　' + (x.get('问卷') or x.get('量表') or ''))
        records.extend(v['题目'] + '　' + str(v['选择']) for v in x['作答'])
    if facts.get('提交次数') == 0:
        records.append('未查到对应的问卷或量表作答。')
    if '管理方案' in facts and '方案' in question:
        records.extend(facts['管理方案'] or ['未查到在用方案。'])
    if '知识目录' in facts and re.search('知识空间|知识库|目录|有哪些.*(?:文献|量表|文章)', question):
        kinds = {'literature': '文献', 'scale': '量表', 'article': '文章'}
        requested = {k for k, v in kinds.items() if v in question}
        items = [x for x in facts['知识目录'] if not requested or x['类别'] in requested]
        records.extend([f"{kinds.get(x['类别'], '资料')} · {x['名称']} · {x['状态']}" for x in items[:20]]
                       or ['未查到对应的知识条目。'])
    if '本机在管入组数' in facts and '在管' in question:
        records.append(f"本机在管入组 {facts['本机在管入组数']} 项")
    material = data.get('参考摘录')
    references = [data['需核对']] if data.get('需核对') else []
    for r in material if isinstance(material, list) else []:
        limits = '\n'.join(key + '　' + r[key] for key in ('适用', '例外', '限制', '引用说明') if r.get(key))
        references.append(r['来源'] + '\n' + r['正文'] + ('\n' + limits if limits else ''))
    if data.get('不适用原因'):
        references.append('未选用部分资料　' + '、'.join(data['不适用原因']))
    return {'待处理': pending, '个人安排': arrangements, '已知记录': records, '专业依据': references}


def answer(messages, emit, cfg, *, allow_records=False):
    prompt = json.loads(messages[-1]['content'])
    data = prompt.get('当前资料', {})
    question = prompt['用户提问']
    records = data.get('参考摘录')
    originals = [x for x in records if x.get('类别') == '原文参考'] if isinstance(records,list) else []
    status = {}
    if allow_records and '到期复查核对' in data.get('系统记录', {}) and not originals:
        body = '\n'.join(local_sections(data, question)['待处理'])
        emit(body)
        return body, {'boundary': '按记录整理', 'channel': 'records'}
    if not cloud(cfg):
        if data.get('个案核对') and allow_records:
            groups = case_review.panels(data['系统记录'],data['个案核对'])
            try:
                if cfg.get('provider')=='disabled':
                    raise Fault('模型未启用',503)
                body,status = case_review.select(question,groups,cfg)
            except Fault as error:
                if error.status<500:
                    raise
                reason = '模型未启用' if cfg.get('provider')=='disabled' else '病程标注未完成，请核对记录'
                boundary = '按记录整理 · '+reason
                status = dict(channel='records',boundary=boundary)
                body = boundary+'\n\n'+case_review.render(groups)
            emit(body)
            return body,status
        elif originals and allow_records:
            highlights, status, reason = grounding.focus(question, originals, cfg)
            if highlights:
                rest = [x for x in records if x.get('类别') != '原文参考']
                panels = local_sections(dict(data,参考摘录=rest),question)
                result = ['原文核对', *grounding.excerpts(originals, highlights, question, status.get('coverage'))]
                for key in LAYOUT:
                    if panels[key]:
                        result.append(key + '\n' + '\n'.join(panels[key]))
                body = '\n\n'.join(result)
                emit(body)
                return body, dict(status, boundary='原文核对', focus_count=len(highlights))
            status = dict(status, reason=reason)
        else:
            try:
                return model.complete(messages, emit, cfg=cfg)
            except Fault as error:
                if not allow_records or error.status < 500:
                    raise
    panels = local_sections(data, question)
    if not any(panels.values()) and not allow_records:
        raise Fault('未找到能直接核对的资料。云端不接收自由提问，请查看原始记录或联系医生。', 503)
    reason = '模型未启用' if cfg.get('provider') == 'disabled' else '模型暂不可用'
    order, metrics = LAYOUT, {**status, 'boundary': '按记录整理 · ' + (status.get('reason') or reason), 'channel': 'records'}
    if cloud(cfg) and cfg.get('provider') != 'disabled' and any(panels.values()):
        try:
            order, metrics = layout(cfg, drafting=False, facts=data.get('系统记录', {}), question=prompt['用户提问'])
        except Fault:
            pass
    result = [metrics['boundary']]
    if not data:
        result.append('本次未创建或派发任务。进入指定在管个案后，可起草今日单题单选问卷。确认对象、题目和选项后，再生成链接手动转发。')
    elif not any(panels.values()):
        result.append('未查到能直接回答这个问题的记录。请核对原件或补充问题。')
    for key in order:
        if panels[key]:
            result.append(key + '\n' + '\n'.join(panels[key]))
    body = '\n\n'.join(result)
    emit(body)
    return body, metrics
