import base64
import binascii
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from catalog import j, one, rows, scalar
from core import ARCHIVE_PROGRAM, ENROLL, Fault, choice, date_string, day, found, hydrate, integer, job, notice, require, stamp, text
from programs import program

EXPERIENCE = {'title': '小满虚构测试·体验问卷', 'question': '你能看清今天的任务说明吗？', 'options': ['能看清', '需要更大字体']}


def people(s, d):
    q = text(d.get('q', ''), '搜索', 150, True).lower()
    return rows(s.db, """SELECT m.id,m.name,m.mrn,m.sex,m.birth,m.phone,m.created,count(e.id) AS total,
             count(CASE WHEN e.state='在管' THEN 1 END) AS active
             FROM member m LEFT JOIN enrollment e ON e.member=m.id
             WHERE (? OR m.family=?) AND (instr(lower(m.name),?) OR instr(lower(m.mrn),?))
             GROUP BY m.id ORDER BY m.id DESC""", s.doctor, s.owner, q, q)


def memberships(s, mid=None):
    require(mid or not s.doctor)
    flt = 'e.member=?' if mid else 'm.family=?'
    result = rows(s.db, ENROLL + 'WHERE ' + flt + ' ORDER BY e.id DESC', mid or s.owner)
    for x in result:
        x.pop('family')
    return result


def person(s, d):
    m = s.member(d.get('id'))
    m['enrollments'] = memberships(s, m['id'])
    return m


def add_member(s, d):
    s.patient()
    name = text(d.get('name'), '姓名', 60)
    mrn = text(d.get('mrn'), '院内 MRN', 80)
    birth = text(d.get('birth', ''), '生日', 10, True)
    if birth:
        birth = date_string(birth)
        require(birth <= day(), '生日不能晚于今天')
    phone = text(d.get('phone', ''), '联系电话', 20, True)
    require(not phone or re.fullmatch(r'[\d -]{6,20}', phone), '联系电话格式有误')
    sex = choice(d.get('sex', '其他'), ('女', '男', '其他'), '性别')
    try:
        mid = s.db.execute('INSERT INTO member(family,name,mrn,sex,birth,phone,created) VALUES(?,?,?,?,?,?,?)',
                           (s.owner, name, mrn, sex, birth, phone, stamp())).lastrowid
    except sqlite3.IntegrityError:
        raise Fault('此账号下院内 MRN 已存在', 409)
    return {'id': mid}


def remove_member(s, d):
    s.patient()
    mid = s.member(d.get('id'))['id']
    require(not scalar(s.db, 'SELECT 1 FROM enrollment WHERE member=?', mid), '该成员已有入组记录，请保留档案', 409)
    s.db.execute('DELETE FROM member WHERE id=?', (mid,))
    return {'id': mid}


def join(s, d):
    m = s.member(d.get('member'))
    p = program(s.db, d.get('ref'))
    require(not p['archived'], '该项目已归档，不能新入组')
    require(p['current'] == integer(d.get('ver')), '方案版本已更新，请刷新并重新确认', 409)
    try:
        eid = s.db.execute("""INSERT INTO enrollment(member,program,ver,state,started)
                        VALUES(?,?,?,'在管',?)""", (m['id'], p['ref'], p['current'], stamp())).lastrowid
    except sqlite3.IntegrityError:
        raise Fault('该成员已加入此项目', 409)
    job(s.db, eid, '每日任务派发', {'尝试次数': 1, '患者旅程': '空', '随访契约': '无', '新建任务': 0})
    return {'eid': eid}


def end_care(s, d):
    e = s.enrollment(d.get('eid'))
    state = choice(d.get('state'), ('已退出', '已完成') if s.doctor else ('已退出',), '入组状态')
    s.db.execute('UPDATE enrollment SET state=?,ended=? WHERE id=?', (state, stamp(), e['id']))
    return {'eid': e['id'], 'state': state}


def notifications(s, mark=False):
    s.patient()
    if mark:
        s.db.execute('UPDATE notice SET opened=? WHERE opened IS NULL AND member IN (SELECT id FROM member WHERE family=?)',
                     (stamp(), s.owner))
    return rows(s.db, """SELECT n.*,m.name FROM notice n JOIN member m ON n.member=m.id
           WHERE m.family=? ORDER BY n.id DESC""", s.owner)


def survey_spec(d):
    question = text(d.get('question'), '问题', 500)
    options = d.get('options')
    require(isinstance(options, list) and 2 <= len(options) <= 20, '单选题需提供 2 至 20 个选项')
    labels = [text(v, '选项', 160) for v in options]
    require(len(labels) == len(set(labels)), '选项不能重复')
    return {'title': text(d.get('title'), '问卷标题', 160), 'question': question, 'options': labels}


def task_content(c, d):
    kind = choice(d.get('kind'), ('survey', 'scale', 'article', 'instruction'), '任务类型')
    if kind == 'survey':
        spec = survey_spec(d)
        return spec['title'], {'questions': [{'key': 'q1', 'label': spec['question'],
                 'options': [{'label': x} for x in spec['options']]}]}, None, None
    if kind == 'instruction':
        return text(d.get('title'), '任务标题', 160), {'body': text(d.get('body'), '嘱托', 3000)}, None, None
    ref = text(d.get('ref'), '材料编号', 50)
    a = found(one(c, """SELECT a.state,a.current,e.title,e.content,e.info FROM asset a
           JOIN edition e ON a.ref=e.ref AND a.current=e.ver WHERE a.ref=? AND a.kind=?""", ref, kind), '材料')
    require(a['state'] == ('启用' if kind == 'scale' else '已发布'), '材料当前不可派发')
    require(a['current'] == integer(d.get('ver')), '版本已改变，请重新选择', 409)
    payload = json.loads(a['info']) if kind == 'scale' else {'body': a['content']}
    return a['title'], payload, ref, a['current']


def dispatch(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'))
    require(d.get('confirmed') is True, '请确认收件人、日期和任务内容')
    due = date_string(d.get('due', day()))
    title, payload, ref, revision = task_content(s.db, d)
    digest = hashlib.sha256(j([e['id'], d['kind'], title, due, payload, ref, revision]).encode()).hexdigest()
    tid = scalar(s.db, 'SELECT id FROM task WHERE dedupe=?', digest)
    if tid:
        return {'id': tid, 'duplicate': True}
    tid = s.db.execute("""INSERT INTO task(eid,kind,title,due,created,payload,asset,revision,dedupe)
            VALUES(?,?,?,?,?,?,?,?,?)""", (e['id'], d['kind'], title, due, stamp(), j(payload), ref, revision, digest)).lastrowid
    notice(s.db, e, f'收到新任务「{title}」')
    return {'id': tid, 'duplicate': False}


def grade(spec, answers, scored):
    require(isinstance(answers, dict), '请先作答')
    result, scores = [], {}
    for q in spec['questions']:
        idx = integer(answers.get(q['key']), 0, len(q['options']) - 1, '单选题答案')
        option = q['options'][idx]
        result.append({'key': q['key'], 'label': q['label'], 'answer': option['label'], 'index': idx})
        if scored:
            scores[q['key']] = option['score']
    require(len(result) == len(answers), '答案数量与题目不符')
    if not scored:
        return result, None
    total = round(sum(scores.values()), 4)
    bands = [label for label, lo, hi, incl in spec['bounds'] if lo <= total and (total < hi or (incl and total == hi))]
    alerts = [msg for key, lo, msg in spec['alerts'] if scores[key] >= lo]
    return result, {'score': total, 'band': ' / '.join(bands) or '未分级', 'alerts': alerts}

def record(c, eid, kind, headline, content, task=None, file=None):
    return c.execute("""INSERT INTO document(eid,kind,headline,content,created,task,file)
                       VALUES(?,?,?,?,?,?,?)""", (eid, kind, headline, content, stamp(), task, file)).lastrowid


def submission(s, d):
    s.patient()
    c = s.db
    task = s.task(d.get('id'))
    tid, eid = task['id'], task['eid']
    if task['submitted']:
        return {'id': tid, 'duplicate': True}
    require(task['due'] <= day(), '该任务尚未到填写日期')
    kind, grade_info = task['kind'], None
    if kind in ('survey', 'scale'):
        result, grade_info = grade(task['payload'], d.get('answers'), kind == 'scale')
    else:
        require(d.get('read') is True, '请先确认已阅读')
        result = []
    time = stamp()
    result_json = j(result)
    cursor = c.execute('UPDATE task SET response=?,submitted=? WHERE id=? AND submitted IS NULL',
                       (result_json, time, tid))
    if cursor.rowcount != 1:
        return {'id': tid, 'duplicate': True}
    if grade_info:
        c.execute('INSERT INTO assessment(eid,task,asset,revision,score,band,alerts,created) VALUES(?,?,?,?,?,?,?,?)',
                  (eid, tid, task['asset'], task['revision'], grade_info['score'], grade_info['band'],
                   j(grade_info['alerts']), time))
    if result:
        a = '；'.join(f'题{i}「{v["label"]}」答「{v["answer"]}」' for i, v in enumerate(result, 1))
        b = '；'.join(f'题{i}答「{v["answer"]}」' for i, v in enumerate(result, 1))
        e = s.enrollment(eid)
        suffix = '；无肺癌相关观测指标' if e['program'] == ARCHIVE_PROGRAM and kind == 'survey' and task['title'] == EXPERIENCE['title'] else ''
        label = '体验问卷' if kind == 'survey' else task['title']
        record(c, eid, '量表', label + '提交：' + a + suffix, a, task=tid)
        record(c, eid, '打卡', f'量表「{task["title"]}」填答记录：{b}' + suffix, b, task=tid)
        job(c, eid, '指标抽取', {'任务': tid, '新记录': 0, '说明': '问卷答案按原文归档，未自动推断观测值'})
        job(c, eid, '旅程更新', {'任务': tid, '档案来源': ['量表', '打卡'], '说明': '已登记填答，未推断疾病阶段'})
    else:
        record(c, eid, '打卡', '已阅读「' + task['title'] + '」', task['payload']['body'], task=tid)
    return {'id': tid, 'duplicate': False}


def task_view(t, doctor):
    t.pop('dedupe', None)
    if not doctor and t.get('payload'):
        payload = t['payload']
        if 'questions' in payload:
            t['payload'] = {'questions': [{'key': x['key'], 'label': x['label'],
                     'options': [{'label': o['label']} for o in x['options']]} for x in payload['questions']]}
    return t


def observed_values(c, eid):
    values = []
    for item in rows(c, 'SELECT * FROM observation WHERE eid=? ORDER BY observed DESC,id DESC', eid):
        meta = json.loads(item['source'])
        values.append({**item, 'label': meta['label'], 'unit': meta['unit'], 'source': meta['document']})
    return values


def explicit_values(metrics, body):
    lookup = {}
    for m in metrics:
        for name in {m['key'], m['label']}:
            lookup.setdefault(name, {})[m['key']] = m
    groups = {}
    for line in re.split(r'[\n；;]', body):
        pair = re.fullmatch(r'\s*([^:：=\n]+?)\s*[:：=]\s*(.*?)\s*', line)
        if not pair or len(lookup.get(pair[1], {})) != 1:
            continue
        metric = next(iter(lookup[pair[1]].values()))
        groups.setdefault(metric['key'], []).append((metric, pair[2]))
    for group in groups.values():
        if len(group) == 1:
            metric, raw = group[0]
            matched = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)\s*' + re.escape(metric['unit']), raw)
            if matched:
                yield metric, matched[1]


def extract_observations(s, e, documents):
    c, eid = s.db, e['id']
    metrics = rows(c, "SELECT * FROM metric WHERE ref=? AND type='number' AND enabled", e['program'])
    seen = {(x['source'], x['key']) for x in observed_values(c, eid)}
    count = 0
    for doc in documents:
        for metric, value in explicit_values(metrics, doc['content']):
            pair = doc['id'], metric['key']
            if pair in seen:
                continue
            source = {'document': doc['id'], 'label': metric['label'], 'unit': metric['unit']}
            c.execute('INSERT INTO observation(eid,key,value,observed,source) VALUES(?,?,?,?,?)',
                      (eid, metric['key'], value, doc['created'], j(source)))
            count += 1
            seen.add(pair)
    job(c, eid, '指标抽取', {'本地随访记录': len(documents), '新记录': count,
                          '说明': '只读取明确标注字段和单位的数值，按来源文档去重'})
    return count


def save_note(s, eid, body):
    s.medical()
    e = s.enrollment(eid)
    body = text(body, '随访记录', 3500)
    docid = record(s.db, eid, '随访记录', body.splitlines()[0][:100], body)
    doc = one(s.db, 'SELECT id,created,content FROM document WHERE id=? AND eid=?', docid, eid)
    return docid, extract_observations(s, e, [doc])


def reextract(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'))
    documents = rows(s.db, "SELECT id,created,content FROM document WHERE eid=? AND kind='随访记录' ORDER BY id", e['id'])
    return {'documents': len(documents), 'added': extract_observations(s, e, documents)}


def overview(s, d):
    e = s.enrollment(d.get('eid'), False)
    eid = e['id']
    c = s.db
    task_list = rows(c, """SELECT id,kind,title,due,created,submitted,asset,revision FROM task
             WHERE eid=? ORDER BY due DESC,id DESC""", eid)
    docs = rows(c, """SELECT d.*,f.name AS filename FROM document d LEFT JOIN attachment f ON f.id=d.file
            WHERE d.eid=? ORDER BY d.id DESC""", eid)
    obs = observed_values(c, eid)
    data = {'enrollment': e, 'tasks': task_list, 'documents': docs, 'observations': obs, 'today': day()}
    if s.doctor:
        data.update(metrics=rows(c, 'SELECT * FROM metric WHERE ref=? AND enabled ORDER BY position,rowid', e['program']),
                    jobs=[hydrate(x, 'details') for x in rows(c, 'SELECT * FROM job WHERE eid=? ORDER BY id DESC', eid)],
                    decisions=rows(c, 'SELECT * FROM decision WHERE eid=? ORDER BY id', eid),
                    stages=rows(c, 'SELECT position,title FROM stage WHERE ref=? AND ver=? ORDER BY position', e['program'], e['ver']),
                    assessments=[hydrate(x, 'alerts') for x in rows(c, """SELECT a.*,t.title FROM assessment a
                         JOIN task t ON t.id=a.task WHERE a.eid=? ORDER BY a.id DESC""", eid)])
    return data


def decode_file(d, allowed):
    name = text(d.get('name'), '文件名', 240)
    require(Path(name).name == name and not re.search(r'[\\\x00-\x1f]', name), '文件名无效')
    ext = Path(name).suffix.lower()
    require(ext in allowed, '不支持该格式，请选择 ' + ' / '.join(allowed))
    raw = d.get('data')
    require(isinstance(raw, str) and raw, '请选择文件')
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        raise Fault('文件内容损坏')
    require(data and len(data) <= 20 * 1024 * 1024, '单个本地上传文件上限为 20 MB，且不能为空')
    headers = {'.pdf': b'%PDF-', '.jpg': b'\xff\xd8\xff', '.jpeg': b'\xff\xd8\xff',
               '.png': b'\x89PNG\r\n\x1a\n', '.docx': b'PK', '.xlsx': b'PK'}
    require(ext not in headers or data.startswith(headers[ext]), '文件格式与扩展名不符')
    return name, ext, data


def attach(s, d):
    eid = s.optional_enrollment(d)
    allowed = ['.pdf', '.png', '.jpeg', '.jpg']
    if s.doctor:
        allowed.extend(['.doc', '.docx', '.xls', '.xlsx', '.txt', '.csv'])
    name, ext, data = decode_file(d, allowed)
    fid = s.db.execute('INSERT INTO attachment(owner,eid,name,mime,body,created) VALUES(?,?,?,?,?,?)',
                       (s.owner, eid, name, ext, data, stamp())).lastrowid
    if not s.doctor:
        record(s.db, eid, '报告', name, '患者上传报告', file=fid)
    return {'id': fid, 'name': name}


def download(s, fid):
    f = found(one(s.db, 'SELECT * FROM attachment WHERE id=?', integer(fid)), '文件')
    if f['owner'] != s.owner:
        s.medical()
        found(one(s.db, 'SELECT id FROM document WHERE file=? AND eid=?', f['id'], f['eid']), '档案')
    if f['eid']:
        s.enrollment(f['eid'], False)
    return f['name'], f['body']
