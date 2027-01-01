"""在单次入组内组织有来源的记录、实测序列和变化。跨入组只供医生主动回看。"""
import datetime as dt
import json
import re
from collections import defaultdict
from decimal import Decimal
import workload

from catalog import j, one, rows, scalar
from core import (confirmed_write, date_string, day, found, integer, number, objects,
                  require, stamp, text)


def event_time(value, *, date_only=False):
    """保留原有精度。未知时间不从登记时间推算。"""
    if value in (None, ''):
        return None
    value = text(value, '发生时间', 19)
    if len(value) == 10:
        result = date_string(value)
    else:
        require(not date_only and re.fullmatch(r'\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?', value), '请检查发生时间')
        try:
            result = dt.datetime.fromisoformat(value).isoformat(' ', timespec='seconds')
        except ValueError:
            require(False, '请检查发生时间')
    require(result <= stamp(), '发生时间不能晚于现在')
    return result


def author(c):
    return scalar(c, "SELECT value FROM meta WHERE key='doctor_name'") or '医生'


def describe(c, eid, document, occurred, category, who, *, basis='', source=None, todo=None,
             previous=None, version=1, legacy_visible=False):
    c.execute("""INSERT INTO document_detail(document,eid,occurred,category,author,basis,
                 source_document,todo,previous,version,legacy_visible) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
              (document, eid, occurred, category, who, basis, source, todo, previous, version, legacy_visible))


def stage_fact(s, e):
    """只取医生对该次入组的最后一次确认。无记录的旧标记仍由入组字段展示。"""
    s.medical()
    doc = one(s.db, """SELECT d.id,d.created,x.occurred,x.version,x.basis,x.author
        FROM document d JOIN document_detail x ON x.document=d.id AND x.eid=d.eid
        WHERE d.eid=? AND d.kind='随访阶段' AND x.category='医生确认' ORDER BY d.id DESC LIMIT 1""", e['id'])
    if doc:
        return {'档案': doc['id'], '版本': doc['version'], '确认人': doc['author'], '生效日期': doc['occurred'],
                '登记时间': doc['created'], '核对依据': doc['basis'], '阶段序号': e['stage'],
                '状态': '医生确认' if e['stage'] else '医生已撤回标记'}


def monitor_fields(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'))
    metrics = rows(s.db, """SELECT key,label,type,unit,options FROM metric
        WHERE ref=? AND enabled AND type IN ('number','text','enum') ORDER BY position,rowid""", e['program'])
    for m in metrics:
        m['options'] = list(dict.fromkeys(x.strip() for x in re.split(r'[\n,，、;；|]', m['options'] or '') if x.strip()))
        m['unit'] = m['unit'] or ''
    return [m for m in metrics if m['type'] != 'enum' or m['options']]


def snapshot(s, d):
    requested = objects(d.get('fields'), '监测项目')
    known = {m['key']: m for m in monitor_fields(s, d)}
    fields = []
    for field in requested:
        key = text(field.get('key'), '监测项目编号', 100)
        require(key in known and field == known[key], '监测项目已变化，请重新核对', 409)
        fields.append(known.pop(key))
    require(len(fields) <= 20, '一次最多收集 20 种指标')
    return text(d.get('title') or '居家监测记录', '标题', 160), {'fields': fields}, None, None


def parse_value(metric, raw):
    if isinstance(raw, (float, int)) and not isinstance(raw, bool):
        raw = str(raw)
    value = text(raw, metric['label'], 500 if metric['type'] == 'text' else 100)
    if metric['type'] == 'number':
        require(re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)', value), '请填写有效的' + metric['label'] + '数值')
        number(value, metric['label'])
    if metric['type'] == 'enum':
        require(value in metric['options'], '请按原始选项填写' + metric['label'])
    return value


def patient_readings(task, data):
    fields = {x['key']: x for x in task['payload']['fields']}
    incoming = objects(data.get('readings'), '监测记录')
    require(len(incoming) <= 100, '一次最多提交 100 条记录')
    readings, seen = [], set()
    for row in incoming:
        key = text(row.get('key'), '指标', 100)
        require(key in fields and set(row) <= {'key', 'observed', 'value', 'missing'}, '请按本次要求填写')
        field = fields[key]
        observed = event_time(row.get('observed'))
        require(observed and (key, observed) not in seen, '请填写测量时间，同一指标和时间不要重复')
        seen.add((key, observed))
        missing = text(row.get('missing', ''), '未测原因', 200, True)
        raw = row.get('value')
        require((raw in (None, '')) == bool(missing), '请填写测量结果或说明未测原因')
        value = None if missing else parse_value(field, raw)
        answer = '未测 · ' + missing if missing else (value + ' ' + field['unit']).strip()
        readings.append(dict(key=key, observed=observed, value=value, missing=missing,
                             label=field['label'], unit=field['unit'], answer=answer))
    require({x['key'] for x in readings} == set(fields), '每个项目都需要填写结果或未测原因')
    return sorted(readings, key=lambda x: x['observed'])


def save_readings(c, task, doc, readings, created):
    fields = {x['key']: x for x in task['payload']['fields']}
    for r in readings:
        c.execute("""INSERT INTO reading(eid,document,metric,value,missing,observed,created,author,basis,category)
                     VALUES(?,?,?,?,?,?,?,'患者','监测任务填报','患者自述')""",
                  (task['eid'], doc, j(fields[r['key']]), r['value'], r['missing'], r['observed'], created))


def reading_metric(raw):
    # 早期演示库的肌酐基线只有键名，按原演示单位回读，不改动历史记录。
    if raw == 'creatinine':
        return dict(key=raw, label='肌酐', unit='μmol/L', type='number', options=[])
    return json.loads(raw)


def review(s, d):
    s.medical()
    eid = s.enrollment(d.get('eid'))['id']
    c = s.db
    def apply():
        old = found(one(c, """SELECT r.* FROM reading r JOIN document d ON d.id=r.document AND d.eid=r.eid
                    WHERE r.id=? AND r.eid=?""", integer(d.get('id')), eid), '监测记录')
        require(not scalar(c, 'SELECT 1 FROM reading WHERE previous=?', old['id']), '这条记录已有新版，请刷新核对', 409)
        reason = text(d.get('basis'), '核对依据', 500)
        metric = reading_metric(old['metric'])
        missing = text(d.get('missing', ''), '未测原因', 200, True)
        if missing:
            require(d.get('value') in ('', None), '未测时不能同时填写数值')
            value = None
        else:
            value = parse_value(metric, d.get('value', old['value']))
        observed = event_time(d.get('observed', old['observed']))
        require(observed, '请补充测量时间')
        version = old['version'] + 1
        rid = c.execute("""INSERT INTO reading(eid,document,metric,value,missing,observed,created,author,basis,category,
                          previous,version) VALUES(?,?,?,?,?,?,?,?,?,'医生确认',?,?)""",
                        (eid, old['document'], old['metric'], value, missing, observed, stamp(), author(c),
                         reason, old['id'], version)).lastrowid
        return {'id': rid, 'version': version}
    return confirmed_write(s, 'reading-review', d, apply)


def note_values(c, eid, *, all_versions=False, timed_only=False):
    """旧记录的 observed 可能只是登记日。只有医生明确填写实测时间才用于前后对照。"""
    values = rows(c, """SELECT o.id,o.eid,o.key,o.value,o.observed,o.source,d.id AS document,d.task,d.created,
                       x.author,x.category,x.basis,x.todo,coalesce(x.version,1) AS version,n.document AS superseded
                FROM observation o JOIN document d
                    ON d.eid=o.eid AND d.id=json_extract(o.source,'$.document') AND d.kind='随访记录'
                LEFT JOIN document_detail x ON x.eid=d.eid AND x.document=d.id
                LEFT JOIN document_detail n ON n.eid=d.eid AND n.previous=d.id
                WHERE o.eid=? AND (? OR n.document IS NULL)
                AND (NOT ? OR (x.category='医生确认' AND json_extract(o.source,'$.measured_at') IS NOT NULL))
                ORDER BY o.observed DESC,o.id DESC""", eid, all_versions, timed_only)
    for r in values:
        meta = json.loads(r['source'])
        r.update(label=meta['label'], unit=meta['unit'] or '', source=r['document'], measured_at=meta.get('measured_at'))
    return values


def series(c, eid, *, all_versions=False):
    readings = rows(c, """SELECT r.*,n.id AS superseded,d.task,coalesce(x.todo,b.id) AS todo
                    FROM reading r JOIN document d ON d.id=r.document AND d.eid=r.eid
                    LEFT JOIN document_detail x ON x.document=d.id AND x.eid=r.eid
                    LEFT JOIN todo b ON b.task=d.task AND b.eid=r.eid
                    LEFT JOIN reading n ON n.previous=r.id AND n.eid=r.eid
                    WHERE r.eid=? AND (? OR n.id IS NULL)
                    ORDER BY r.observed DESC,r.id DESC""", eid, all_versions)
    for r in readings:
        r.update(reading_metric(r.pop('metric')))
    for r in note_values(c, eid, all_versions=all_versions, timed_only=True):
        readings.append(dict(r, id='note-' + str(r['id']), observed=r['measured_at'],
                             type='number', missing='', origin='note'))
    readings.sort(key=lambda r: r['observed'] or '', reverse=True)
    return readings


def changes(readings, missing):
    # 保留每一次上报。相同项目和时点的重复值不能充当「上一次」。
    groups = defaultdict(lambda: defaultdict(list))
    for r in readings:
        if r['observed'] and r['category'] != 'AI 提取待核对':
            groups[(r['key'], r['label'], r['unit'], r['type'])][r['observed']].append(r)
    result = []
    for moments in groups.values():
        def point(x):
            return {k: x[k] for k in ('id', 'observed', 'document', 'category', 'value', 'version', 'missing')}
        values = []
        for observed, samples in moments.items():
            date = observed[:10]
            if len(observed) > 10 and date in moments:
                for group in (g for time, g in moments.items() if time[:10] == date):
                    for x in group:
                        missing.append(dict(text=f"{date} {x['label']}测量时间精度不同，请核实先后",
                                            document=x['document'], reading=x['id']))
                break
            numbers = {Decimal(x['value']) if x['type'] == 'number' and x['value'] is not None
                       else x['value'] for x in samples}
            if len(numbers) > 1:
                for x in samples:
                    missing.append(dict(text=f"{observed} {x['label']}同一时点有不同结果，请核对原记录",
                                        document=x['document'], reading=x['id']))
                # 最新时点有冲突就没有可信的现值。前一次有冲突时也不应跨过它作比较。
                break
            values.append(next((x for x in samples if x['category'] == '医生确认'), samples[0]))
            if len(values) == 2:
                break
        if not values:
            continue
        first = values[0]
        result.append(dict(label=first['label'], unit=first['unit'], current=point(first),
                           previous=point(values[1]) if len(values) > 1 else None))
    return result


def describe_change(x, *, stacked=False):
    """问答、起草共用同一组时间和出处。"""
    def point(item, label=''):
        source = '档案 ' + str(item['document']) if item.get('document') else '回执 ' + str(item['todo'])
        result = '未测 · ' + item['missing'][:80] if item['value'] is None else (str(item['value'])[:80] + ' ' + x['unit']).strip()
        revision = f" · 已订正 v{item['version']}" if item.get('version',1)>1 else ''
        if stacked:
            return f"{label}　{item['observed'][:16]}\n{result}\n{item['category']}{revision} · {source}"
        return f"{item['observed'][:16]} {result}（{item['category']}{revision} · {source}）"
    if stacked:
        previous = point(x['previous'],'前次') + '\n\n' if x.get('previous') else ''
        return x['label'] + '\n' + previous + point(x['current'],'最近')
    return x['label'] + '　' + (point(x['previous']) + ' → ' if x.get('previous') else '') + point(x['current'])


def documents(c, eid):
    return rows(c, """SELECT d.*,f.name AS filename,x.author,x.occurred,x.category,x.basis,
                x.source_document,x.previous,coalesce(x.version,1) AS version,n.document AS superseded,
                coalesce(x.todo,b.id) AS todo
                FROM document d LEFT JOIN attachment f ON f.id=d.file AND f.eid=d.eid
                LEFT JOIN document_detail x ON x.document=d.id AND x.eid=d.eid
                LEFT JOIN document_detail n ON n.previous=d.id AND n.eid=d.eid
                LEFT JOIN todo b ON b.eid=d.eid AND (b.task=d.task OR f.owner='handoff:'||b.handoff)
                WHERE d.eid=? ORDER BY d.id DESC""", eid)


def issues(c, eid):
    """每次入站一条，不按附件数或问卷派生文档数计数。"""
    return rows(c, f"""SELECT t.id AS todo,t.title,t.task,t.handoff,t.summary,{workload.STATE} AS state,t.created,t.next_due,
                    t.priority,t.reasons,h.question,h.occurred,k.kind AS task_kind,k.response,
                    k.revision,a.score,a.band,a.alerts
                    FROM todo t JOIN enrollment e ON t.eid=e.id AND t.member=e.member
                    {workload.LAST_CONTACT}
                    LEFT JOIN handoff h ON h.id=t.handoff AND h.eid=t.eid AND h.member=t.member
                    LEFT JOIN task k ON k.id=t.task AND k.eid=t.eid
                    LEFT JOIN assessment a ON a.task=k.id AND a.eid=t.eid
                    WHERE t.eid=? ORDER BY t.created DESC,t.id DESC""", eid)


def overview(s, eid, plans, focus=None, *, docs=None, receipts=None, for_context=False):
    s.medical()
    s.enrollment(eid, False)
    c = s.db
    items = issues(c, eid)
    for item in items:
        for key in ('reasons', 'response', 'alerts'):
            item[key] = json.loads(item[key] or '[]')
        if item['task_kind'] == 'monitor':
            item['response'] = []  # 数值及修正统一从 reading 取
            item['summary'] = '已提交监测记录'
    # 指定回执必须在截取最近几条之前定位。医生待办总数仍按本次入组统计。
    open_count = sum(x['state'] != '已办结' for x in items)
    if receipts is not None:
        items = [x for x in items if x['todo'] in receipts]
    chosen = None
    if focus is not None:
        chosen = found(next((x for x in items if x['todo'] == focus), None), '待办')
    if docs is None:
        docs = documents(c, eid)
    latest = [d for d in docs if not d['superseded']]
    latest.sort(key=lambda x: (x['occurred'] or x['created'] or '', x['id']), reverse=True)
    notes = [d for d in latest if d['kind'] == '随访记录']
    reports = [d for d in latest if d['kind'] == '报告']
    if receipts is not None:
        allowed = {d['id'] for d in docs if d['todo'] in receipts}
        notes = [d for d in notes if d['todo'] in receipts or d['source_document'] in allowed]
        # 医生可以引用同次入组更早的原件。只沿已核对的来源取该份材料，不捎带原回执的回复。
        allowed.update(d['source_document'] for d in notes if d['todo'] in receipts)
        reports = [d for d in reports if d['id'] in allowed]
    feedback = rows(c, """SELECT a.id,a.todo,a.content,a.created,a.visible_to_patient,b.title
        FROM todo_action a JOIN todo b ON b.eid=a.eid AND b.id=a.todo
        WHERE a.eid=? AND a.kind='public_reply' AND (? IS NULL OR a.todo=?)
        ORDER BY a.id DESC""", eid, focus, focus)
    if receipts is not None:
        feedback = [x for x in feedback if x['todo'] in receipts]
    if for_context:
        feedback = [x for x in feedback if x['visible_to_patient']]
    outstanding = [x for x in items if x['state'] != '已办结']
    pending = rows(c, """SELECT id,title,due,kind FROM task WHERE eid=? AND submitted IS NULL
                    AND terminated IS NULL AND termination_reason IS NULL ORDER BY due,id""", eid)
    readings = series(c, eid)
    if receipts is not None:
        readings = [r for r in readings if r['todo'] in receipts]
    primary = chosen or (items[0] if items else None)
    if primary and (for_context or focus):
        docs_in_focus = {x['id'] for x in docs if x['todo'] == primary['todo']}
        notes.sort(key=lambda x: not (x['todo'] == primary['todo'] or x['source_document'] in docs_in_focus))
        docs_in_focus.update(x['source_document'] for x in notes if x['todo'] == primary['todo'] and x['source_document'])
        reports.sort(key=lambda x: (x['todo'] != primary['todo'], x['id'] not in docs_in_focus))
    missing = []
    measurements = changes(readings, missing)
    for r in readings:
        if r['category'] == 'AI 提取待核对':
            missing.append(dict(text=r['label'] + '的提取结果待医生核对', document=r['document']))
        elif r['missing'] and r['category'] != '医生确认':
            missing.append(dict(text=r['observed'] + ' ' + r['label'] + '未测 · ' + r['missing'],
                                document=r['document'], reading=r['id']))
    reviewed = {x['source_document'] for x in notes}
    for report in reports:
        if not report['occurred']:
            missing.append(dict(text='报告日期待补充', document=report['id']))
        if report['id'] not in reviewed:
            missing.append(dict(text='报告内容未解析，请核对原件', document=report['id']))
    for x in outstanding:
        if x['state'] == '待补充':
            comment = scalar(c, """SELECT content FROM todo_action WHERE todo=? AND eid=? AND kind='complete'
                                ORDER BY id DESC LIMIT 1""", x['todo'], eid)
            missing.append(dict(text=(comment or '待补充') + ' · ' + (x['next_due'] or '') + ' 跟进', todo=x['todo']))
    if primary and (for_context or focus):
        missing.sort(key=lambda x: not (x.get('document') in docs_in_focus or x.get('todo') == primary['todo']))
    if not (items or notes or reports or readings):
        missing.append(dict(text='暂无可核对的个案记录'))
    # 比较本次和上次同题记录。不同题面不推断变化。
    comparisons = []
    current = primary
    if current and current['response']:
        prior = [x for x in items if x['todo'] < current['todo'] and x['task_kind'] == current['task_kind']
                 and x['title'] == current['title'] and x['revision'] == current['revision']]
        for answer in current['response']:
            prev = next(((item, r) for item in prior for r in item['response']
                         if r['label'] == answer['label'] and r['key'] == answer['key']), None)
            if prev:
                old, value = prev
                comparisons.append(dict(label=answer['label'], unit='',
                    previous=dict(value=value['answer'], observed=old['created'], todo=old['todo'], category='患者自述'),
                    current=dict(value=answer['answer'], observed=current['created'], todo=current['todo'], category='患者自述')))
    return dict(focus=chosen, recent=items if for_context else items[:8], open=outstanding,
                pending=pending, notes=notes, reports=reports, readings=readings, changes=measurements + comparisons,
                feedback=feedback if for_context else feedback[:12], plans=plans, missing=missing,
                count=len(items), open_count=open_count)


def model_facts(data, *, monitor_only=False, full_notes=False):
    """只取可核实的片段和来源指针。原件、内部备注、未确认候选和被修正的旧值不进生成上下文。"""
    def item(x):
        fact = {'回执': x['todo'], '登记时间': x['created'], '事项': x['title'], '处理状态': x['state']}
        if x['next_due']:
            fact['医生跟进日期'] = x['next_due']
        if x['question']:
            fact.update(患者转交原话=x['question'], 发生时间=x['occurred'] or '待补充', 患者确认摘要=x['summary'])
        else:
            fact.update(任务=x['task'], 提交摘要=x['summary'])
            if x['response']:
                fact['患者作答'] = [{'题目': r['label'], '选择': r['answer']} for r in x['response'][:12]]
            if x['score'] is not None:
                fact.update(原版计分=x['score'], 量表版本=x['revision'], 分级=x['band'], 提醒=x['alerts'])
        return fact

    result = {'监测序列': [{'来源档案': r['document'], '回执': r['todo'], '记录编号': r['id'],
            '版本': r['version'], '测量时间': r['observed'],
            '登记时间': r['created'], '字段': r['label'], '单位': r['unit'], '记录': r['value'],
            '来源': r['category'], '依据': r['basis'], '未测原因': r['missing']}
            for r in data['readings'] if r['category'] != 'AI 提取待核对'][:24],
              '上次以来的变化': data['changes'][:12], '待补充与待核实': data['missing'][:12]}
    if monitor_only:
        return result
    if data['focus']:
        result['本次待办'] = item(data['focus'])
    result['近期病程'] = [item(x) for x in data['recent'] if x != data['focus']][:6]
    result['医生待处理数'] = data['open_count']
    result['患者待提交数'] = len(data['pending'])
    result['患者待提交任务'] = data['pending'][:10]
    result['未解决事项'] = [item(x) for x in data['open'] if x != data['focus']][:5]
    result['随访记录'] = [{'档案': x['id'], '回执': x['todo'], '版本': x['version'], '发生时间': x['occurred'] or '待补充',
                     '登记时间': x['created'], '依据档案': x['source_document'], '核对依据': x['basis'],
                     '来源': x['category'] or '旧记录待核对', '原文': x['content'] if full_notes else x['content'][:1500]}
                    for x in data['notes'][:5]]
    primary = data['focus'] or next(iter(data['recent']), {})
    own = [x for x in data['reports'] if x['todo'] == primary.get('todo')]
    result['本次报告份数'] = len(own)
    referenced = {x['依据档案'] for x in result['随访记录']}
    previous = [x for x in data['reports'] if x['todo'] != primary.get('todo')]
    linked = [x for x in previous if x['id'] in referenced]
    reports = own + linked + [x for x in previous if x['id'] not in referenced][:max(0, 10 - len(own) - len(linked))]
    related = {x['依据档案'] for x in result['随访记录'] if x['回执'] == primary.get('todo')}
    result['本次关联的历史报告'] = [x['id'] for x in linked if x['id'] in related]
    reviewed = {x['source_document']: x['id'] for x in reversed(data['notes']) if x['source_document']}
    result['原始资料'] = [{'档案': x['id'], '回执': x['todo'], '报告日期': x['occurred'] or '待补充',
                     '收到时间': x['created'], '状态': '已收到，内容未解析',
                     '医生关联记录': reviewed.get(x['id'])} for x in reports]
    result['对应反馈'] = [{'回执': x['todo'], '反馈编号': x['id'], '登记时间': x['created'],
                     '已公开': bool(x['visible_to_patient']), '医生回复': x['content'][:1000]}
                     for x in data['feedback'] if x['visible_to_patient']][:6]
    result['个人随访安排'] = data['plans'] or '未查到已登记的个人随访安排'
    return result
