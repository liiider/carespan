"""固定入口只展示医生批准的独立说明或本人可见记录。普通问答不入档。"""
import json
import re

import evidence
import knowledge
import gateway
import records
from core import Fault, require

GAP = '暂时没有找到适合您这个问题的说明。可以把问题提交给医生核对。'
CONFLICT = '相关说明不一致，请提交给医生核对。'
MATERIAL = re.compile('文章|患教|指南|文献|说明|规则|经验|课程|课件|《|准备|要带|需要带|怎么带|材料|资料|注意事项|笔记|依据|原文|怎么办|须知')
CLINICAL = re.compile('能吃.{0,5}药|加量|减量|用药|停药|换药|吃几|吃多少|剂量|开药|处方|治疗方案|诊断|确诊|复发|恶性|良性|严重吗|正常吗|要做手术|要不要.{0,3}(检查|治疗)')


def prepare(s, eid, question, history):
    e = s.enrollment(eid)
    if CLINICAL.search(question):
        return {'answer': '涉及您个人的诊疗判断，请直接联系医生确认。', 'transfer': True}, None
    answer = records.patient_answer(s, eid, question)
    if answer:
        return {'answer': answer, 'record': True}, None
    selection = knowledge.select(s, e, question)
    if selection['conflict']:
        return {'answer': CONFLICT, 'transfer': True}, None
    if not selection['refs'] and MATERIAL.search(question):
        return {'answer': GAP, 'transfer': True}, None
    messages, citations = evidence.prepare(s, eid, question, history, selection=selection)
    if citations:
        messages[0]['content'] += ('\n本轮只做说明匹配。选出能直接回答问题的参考摘录，按相关度只返回 JSON '
                                   '{"引用":[1]}，序号从 1 开始，最多两条。没有依据则返回 {"引用":[]}。')
    return None, (messages, citations, selection)


def reply(prepared, cfg):
    messages, citations, selection = prepared
    try:
        raw, _ = ('', {}) if citations and gateway.cloud(cfg) else gateway.answer(messages, lambda _: None, cfg)
    except Fault:
        if not citations:
            raise Fault('AI 暂不可用，请联系医生', 503)
        raw = ''
    if not citations:
        return {'answer': re.sub('。{2,}', '。', raw)}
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
