import json
import re
import secrets

from catalog import add_metrics, import_terms, one, rows, scalar
from core import ARCHIVE_PROGRAM, ENROLL, choice, day, found, hydrate, integer, number, objects, require, text


def programs(s):
    result = rows(s.db, """SELECT p.*, (SELECT count(*) FROM stage WHERE ref=p.ref AND ver=p.current) AS stages,
        (SELECT count(*) FROM enrollment WHERE program=p.ref AND state='在管') AS active,
        (SELECT count(*) FROM enrollment WHERE program=p.ref) AS local_total,
        CASE WHEN p.ref=? THEN 1 ELSE 0 END AS shared
        FROM program p WHERE ? OR archived=0 ORDER BY p.rowid""", ARCHIVE_PROGRAM, s.doctor)
    for p in result:
        p['active_count'] = p['active_base'] - p['shared'] + p['active']
        p['total_count'] = p['total_base'] - p['shared'] + p['local_total']
        if not s.doctor:
            for key in ['active_base', 'total_base', 'shared', 'local_total', 'active', 'active_count', 'total_count']:
                p.pop(key)
    return result


def program(c, ref):
    return found(one(c, 'SELECT * FROM program WHERE ref=?', text(ref, '方案编号', 50)), '方案')


def get_program(s, d):
    s.medical()
    c = s.db
    p = program(c, d.get('ref'))
    ref = p['ref']
    p['versions'] = rows(c, 'SELECT * FROM version WHERE ref=? ORDER BY ver DESC', ref)
    for item in p['versions']:
        item['stages'] = [hydrate(x, 'sections') for x in rows(c,
            'SELECT * FROM stage WHERE ref=? AND ver=? ORDER BY position', ref, item['ver'])]
    p['metrics'] = rows(c, 'SELECT * FROM metric WHERE ref=? ORDER BY position,rowid', ref)
    p['people'] = rows(c, ENROLL + 'WHERE e.program=? ORDER BY e.id DESC', ref)
    for person in p['people']:
        person.pop('family')
    return p


def sections(body, headings):
    parts = []
    for line in body.splitlines():
        header = re.match(r'^#{1,6}\s+(.+)$', line)
        if header or line.strip() in headings:
            parts.append({'heading': header[1] if header else line.strip(), 'text': ''})
        else:
            if not parts:
                parts.append({'heading': '', 'text': ''})
            parts[-1]['text'] += line + '\n'
    return parts


def save_program(s, d):
    s.medical()
    c = s.db
    title = text(d.get('title'), '项目名称', 120)
    disease = text(d.get('disease'), '病种', 120)
    desc = text(d.get('description', ''), '描述', 10000, True)
    ref = text(d.get('ref', ''), '方案编号', 50, True)
    previous = {}
    if ref:
        p = program(c, ref)
        require(not p['archived'], '请先恢复方案')
        require(p['current'] == integer(d.get('current')), '方案已更新，请刷新后再编辑', 409)
        previous = {x['body'].strip(): json.loads(x['sections']) for x in rows(c,
                    'SELECT body,sections FROM stage WHERE ref=? AND ver=?', ref, p['current'])}
    headings = {part['heading'] for parts in previous.values() for part in parts if part['heading']}
    stages = []
    for it in objects(d.get('stages'), '阶段'):
        stage_title = text(it.get('title'), '阶段名称', 240)
        body = text(it.get('body', ''), '阶段内容', 100000, True)
        parts = previous[body] if body in previous else sections(body, headings)
        stages.append(dict(title=stage_title, body=body, sections=parts))
    if ref:
        ver = p['current'] + 1
        c.execute('UPDATE program SET title=?,disease=?,description=?,current=? WHERE ref=?',
                  (title, disease, desc, ver, ref))
        c.execute("DELETE FROM chunks WHERE kind='stage' AND ref=?", (ref,))
    else:
        ref = 'P' + secrets.token_hex(5).upper()
        ver = 1
        c.execute('INSERT INTO program VALUES (?,?,?,?,?,1,0,0,0)',
                  (ref, 'PRG-' + ref[1:9], title, disease, desc))
    c.execute('INSERT INTO version VALUES(?,?,?,?,?,?)', (ref, ver, f'方案全文 (v{ver} · {len(stages)} 个阶段)',
                                                         title, disease, desc))
    import_terms(c, ref, ver, stages, True)
    return {'ref': ref, 'ver': ver}


def program_state(s, d):
    s.medical()
    c = s.db
    ref = program(c, d.get('ref'))['ref']
    action = choice(d.get('action'), ('archive', 'restore', 'delete'), '操作')
    if action == 'delete':
        require(not scalar(c, 'SELECT total_base FROM program WHERE ref=?', ref)
                and not scalar(c, 'SELECT 1 FROM enrollment WHERE program=?', ref), '已有入组记录，不可删除', 409)
        c.execute("DELETE FROM chunks WHERE kind='stage' AND ref=?", (ref,))
        c.execute('DELETE FROM program WHERE ref=?', (ref,))
    else:
        c.execute('UPDATE program SET archived=? WHERE ref=?', (action == 'archive', ref))
    return {'ref': ref}


def save_metrics(s, d):
    s.medical()
    c = s.db
    ref = program(c, d.get('ref'))['ref']
    checked, seen = [], set()
    for raw in objects(d.get('metrics'), '指标', True):
        if not raw.get('key') and not raw.get('label'):
            continue
        key = text(raw.get('key'), '字段 key', 100)
        require(re.fullmatch(r'[A-Za-z_][a-zA-Z_0-9]*', key), '字段 key 格式不正确')
        require(key not in seen, '字段 key 不能重复')
        seen.add(key)
        kind = choice(raw.get('type'), ('number', 'text', 'enum'), '指标类型')
        label = text(raw.get('label'), '指标名称', 200)
        options = text(raw.get('options', ''), '枚举值', 4000, kind != 'enum')
        low, high = [text(str(raw.get(a, '')), '范围', 35, True) for a in ('min', 'max')]
        if kind == 'number':
            if low:
                number(low, '下界')
            if high:
                number(high, '上界')
            if low and high:
                require(float(low) <= float(high), '正常范围下界不能高于上界')
        require(raw.get('enabled') in (0, 1), '启用状态无效')
        checked.append(dict(key=key, type=kind, label=label, unit=text(raw.get('unit', ''), '单位', 100, True),
                            options=options if kind == 'enum' else '', min=low if kind == 'number' else '',
                            max=high if kind == 'number' else '', enabled=raw['enabled'],
                            position=integer(raw.get('position'), 0, 100000, '排序')))
    c.execute('DELETE FROM metric WHERE ref=?', (ref,))
    add_metrics(c, ref, checked)
    return {'ref': ref, 'count': len(checked)}


def statistics(s, d):
    s.medical()
    ref = program(s.db, d.get('ref'))['ref']
    days = integer(d.get('days', 0), 0, 30, '范围')
    require(days in (0, 7, 30), '请选择全部、近 7 天或近 30 天')
    start = day(1-days) if days else ''
    today = day()
    people = rows(s.db, """SELECT e.id,m.name,e.state,coalesce(st.title,'未记录') AS stage,
       count(t.id) AS tasks, count(t.submitted) AS done,
       count(t.id) FILTER (WHERE e.state='在管' AND t.submitted IS NULL AND t.terminated IS NULL) AS pending,
       count(t.id) FILTER (WHERE e.state='在管' AND t.submitted IS NULL AND t.terminated IS NULL AND t.due<?) AS overdue,
       count(t.id) FILTER (WHERE t.submitted IS NULL AND (t.terminated IS NOT NULL OR e.state!='在管')
                           AND t.due<substr(coalesce(t.terminated,e.ended,?),1,10)) AS historical_overdue,
       count(t.id) FILTER (WHERE t.submitted IS NULL AND (t.terminated IS NOT NULL OR e.state!='在管')) AS terminated,
       (SELECT count(*) FROM job WHERE eid=e.id AND coalesce(created,'')>=?) AS jobs
       FROM enrollment e JOIN member m ON m.id=e.member LEFT JOIN stage st
       ON e.program=st.ref AND e.ver=st.ver AND st.position=e.stage
       LEFT JOIN task t ON t.eid=e.id AND coalesce(t.created,'')>=?
       WHERE e.program=? GROUP BY e.id ORDER BY e.id DESC""", today, today, start, start, ref)
    return {'people': people, 'start': start, 'end': today}
