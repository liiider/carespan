"""模型边界。云端重新组装限定输入，不通过删字段或正则替换放行自由文本。"""
import json
import re

import model
from catalog import j
from core import Fault

INTENTS = (
    ('任务|待办|待交|几项', '核对待办和任务数量'),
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


def local_sections(data):
    facts = data.get('系统记录', {})
    pending = [f'{k} {facts[k]} 项' for k in COUNTS if k in facts]
    plan = facts.get('个人随访安排')
    arrangements = ([p['due'] + ' ' + p['content'] for p in plan] if isinstance(plan, list) else [plan] if plan else [])
    if facts.get('个人复诊预约'):
        arrangements.append(facts['个人复诊预约'])
    records = []
    for x in facts.get('提交状态', [])[:4]:
        records.append(f"回执 {x['receipt']}　{x['title']} · {x['status']}")
    for x in facts.get('医生公开回复', [])[:3]:
        records.append(f"回执 {x['receipt']} · 医生回复　{x['content']}")
    for x in facts.get('近期病程', [])[:4]:
        records.append(f"回执 {x['回执']}　{x.get('患者转交原话') or x.get('提交摘要') or x['事项']}")
    for x in facts.get('随访记录', [])[:3]:
        records.append(f"档案 {x['档案']} · {x['来源']}　{x['原文']}")
    for x in facts.get('监测序列', [])[:6]:
        value = (x['记录'] + ' ' + x['单位']) if x['记录'] is not None else '未测 · ' + x['未测原因']
        records.append(f"{x['测量时间']}　{x['字段']}　{value} · {x['来源']}")
    for x in facts.get('最近填答记录', [])[:2]:
        records.extend(v['题目'] + '　' + str(v['选择']) for v in x['作答'])
    material = data.get('参考摘录')
    references = [r['来源'] + '\n' + r['正文'][:700] for r in material] if isinstance(material, list) else []
    return {'待处理': pending, '个人安排': arrangements, '已知记录': records, '专业依据': references}


def answer(messages, emit, cfg):
    if not cloud(cfg):
        return model.complete(messages, emit, cfg=cfg)
    prompt = json.loads(messages[-1]['content'])
    data = prompt.get('当前资料', {})
    panels = local_sections(data)
    if not any(panels.values()):
        raise Fault('未找到能直接核对的资料。云端不接收自由提问，请查看原始记录或联系医生。', 503)
    try:
        order, metrics = layout(cfg, drafting=False, facts=data.get('系统记录', {}), question=prompt['用户提问'])
    except Fault:
        order, metrics = LAYOUT, {'boundary': '按记录整理'}
    result = [metrics['boundary']]
    for key in order:
        if panels[key]:
            result.append(key + '\n' + '\n'.join(panels[key]))
    body = '\n\n'.join(result)
    emit(body)
    return body, metrics
