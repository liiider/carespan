import base64
import binascii
import datetime as dt
import hashlib
import json
import re
import secrets
import sqlite3
from pathlib import Path

import course
import inbox
from core import confirmed_write
from catalog import j, one, rows, scalar
from core import (ARCHIVE_PROGRAM, DOCTOR_DEFAULTS, ENROLL, ZONE, Fault, choice, date_string, day,
                  found, hydrate, integer, job, member_code, notice, require, stamp, text)
from programs import program

EXPERIENCE = {'title': '随桥·体验问卷', 'question': '你能看清今天的任务说明吗？', 'options': ['能看清', '需要更大字体']}


UNAVAILABLE = '邀请已失效，请联系医生'
UNBOUND = '请先联系医生完成身份绑定'
DEVICE_DAYS = 90


def profile(c):
    fields = dict(c.execute("SELECT key,value FROM meta WHERE key LIKE 'doctor_%'"))
    return {key: fields.get(key) or default for key, default in DOCTOR_DEFAULTS.items()}


def save_profile(s, d):
    s.medical()
    fields = {'doctor_name': ('公开称谓', 30), 'doctor_dept': ('科室', 60),
              'doctor_contact': ('备用联系方式', 150), 'doctor_hours': ('服务时间', 80)}
    changes = [(key, text(d[key], *spec)) for key, spec in fields.items() if key in d]
    require(changes, '请填写医生信息')
    s.db.executemany('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)', changes)
    return profile(s.db)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def after(hours):
    return (dt.datetime.now(ZONE) + dt.timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')


def invite_create(s, d):
    s.medical()
    kind = choice(d.get('kind'), ('register', 'rebind'), '邀请类型')
    member = s.member(d.get('member'))['id'] if kind == 'rebind' else None
    hours = integer(d.get('hours', 24), 1, 168, '有效小时数')
    token, pair, expires = secrets.token_urlsafe(32), f'{secrets.randbelow(10000):04d}', after(hours)
    iid = s.db.execute("""INSERT INTO invite(token_hash,kind,member,state,pair_code,expires,created)
                          VALUES(?,?,?,'pending',?,?,?)""",
                       (digest(token), kind, member, pair, expires, stamp())).lastrowid
    return {'id': iid, 'link': '/invite/' + token, 'pair_code': pair, 'expires': expires}


def invite_revoke(s, d):
    s.medical()
    iid = integer(d.get('id'))
    changed = s.db.execute("""UPDATE invite SET state='revoked',resolved=? WHERE id=?
                              AND state IN ('pending','submitted')""", (stamp(), iid))
    require(changed.rowcount, '此邀请已结束', 409)
    s.db.execute('DELETE FROM invite_receipt WHERE invite=?', (iid,))
    return {'id': iid, 'state': 'revoked'}


def invites(s, _, *, submitted=False):
    s.medical()
    now = stamp()
    where = "state='submitted' AND expires>?" if submitted else """(state IN ('submitted','pending')
             AND expires>?) OR id IN (SELECT id FROM invite ORDER BY id DESC LIMIT 30)"""
    items = rows(s.db, f"""SELECT id,kind,member,state,pair_code,payload,created,expires,resolved,eid
                           FROM invite WHERE {where} ORDER BY id DESC""", now)
    for item in items:
        hydrate(item, 'payload')
        item['expired'] = item['state'] in ('pending', 'submitted') and item['expires'] <= now
        if item['member']:
            item['target'] = s.member(item['member'])
        if item['state'] == 'submitted' and not item['expired']:
            data = item['payload']
            item['matches'] = rows(s.db, """SELECT id,code,name,mrn,phone FROM member WHERE name=?
                     OR replace(replace(phone,' ',''),'-','')=? OR (mrn<>'' AND lower(mrn)=lower(?))
                     ORDER BY id""", data['name'], data['phone'], data['mrn'])
    return items


def binding_revoke(s, d):
    s.medical()
    mid = s.member(d.get('member'))['id']
    s.db.execute('UPDATE device_binding SET revoked=? WHERE member=? AND revoked IS NULL', (stamp(), mid))
    s.db.execute("DELETE FROM staged_file WHERE member=?", (mid,))
    return {'member': mid, 'bound': False}


def invite_review(s, d):
    s.medical()
    c = s.db
    action = choice(d.get('action'), ('approve', 'reject'), '审核操作')
    item = found(one(c, 'SELECT * FROM invite WHERE id=?', integer(d.get('id'))), '邀请')
    iid = item['id']
    if item['state'] == ('approved' if action == 'approve' else 'rejected'):
        return {k: item[k] for k in ('id', 'state', 'member', 'eid')}
    require(item['state'] == 'submitted' and item['expires'] > stamp(), '申请已失效', 409)
    if action == 'reject':
        c.execute("UPDATE invite SET state='rejected',resolved=? WHERE id=?", (stamp(), iid))
        c.execute('DELETE FROM invite_receipt WHERE invite=?', (iid,))
        return {'id': iid, 'state': 'rejected'}
    require(scalar(c, 'SELECT 1 FROM invite_receipt WHERE invite=? AND expires>?', iid, stamp()),
            '申请已失效', 409)
    data = json.loads(item['payload'])
    mid = item['member']
    if d.get('member') is not None:
        target = s.member(d['member'])['id']
        require(item['kind'] != 'rebind' or target == mid, '换绑患者不匹配', 409)
        mid = target
    if not mid:
        require(item['kind'] == 'register', '缺少换绑患者')
        # 独立归属，电话或病历号相同也不产生旧家庭登录权限。
        mid = c.execute("""INSERT INTO member(family,name,phone,mrn,created,code) VALUES(?,?,?,?,?,?)""",
                        ('individual-' + secrets.token_urlsafe(20), data['name'], data['phone'],
                         data['mrn'], stamp(), member_code(c))).lastrowid
    eid = None
    if d.get('program') not in (None, ''):
        eid = join(s, {'member': mid, 'ref': d['program'], 'ver': d.get('ver')})['eid']
    # 一个患者保留一个有效浏览器。核验后先预留绑定，领取时换发新随机凭证。
    binding_revoke(s, {'member': mid})
    bid = c.execute("""INSERT INTO device_binding(member,token_hash,remember,expires,created)
                       VALUES(?,?,?,?,?)""", (mid, digest(secrets.token_urlsafe(32)), data['remember'],
                                              item['expires'], stamp())).lastrowid
    c.execute('UPDATE invite_receipt SET binding=? WHERE invite=?', (bid, iid))
    c.execute("UPDATE invite SET state='approved',member=?,eid=?,resolved=? WHERE id=?", (mid, eid, stamp(), iid))
    return {'id': iid, 'state': 'approved', 'member': mid, 'eid': eid}


def invite_token(data):
    token = data.get('token')
    require(isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9_-]{43}', token), UNAVAILABLE, 410)
    return token


def public_invite(c, token, receipt):
    item = one(c, """SELECT i.id,i.kind,i.state,i.expires,i.pair_code,r.binding
                     FROM invite i LEFT JOIN invite_receipt r ON r.invite=i.id
                     LEFT JOIN device_binding b ON b.id=r.binding AND b.member=i.member
                     WHERE i.token_hash=? AND i.expires>? AND (i.state='pending' OR
                        (r.session_hash=? AND r.expires>? AND (i.state='submitted' OR
                         (i.state='approved' AND b.id IS NOT NULL AND b.revoked IS NULL AND b.expires>?))))""",
               digest(token), stamp(), digest(receipt), stamp(), stamp())
    require(item, UNAVAILABLE, 410)
    return item


def public_status(c, item):
    result = {**profile(c), 'kind': item['kind'], 'state': item['state']}
    if item['state'] == 'submitted':
        result['pair_code'] = item['pair_code']
    return result


def invite_submit(c, item, d):
    require(item['state'] == 'pending', UNAVAILABLE, 410)
    require(d.get('consent') is True, '请先确认授权')
    remember = d.get('remember', True)
    require(type(remember) is bool, '请检查设备选项')
    phone = text(d.get('phone'), '联系电话', 24).replace(' ', '').replace('-', '')
    require(re.fullmatch(r'\+?[0-9]{6,20}', phone), '请检查联系电话')
    payload = {'name': text(d.get('name'), '姓名', 60), 'phone': phone,
               'mrn': text(d.get('mrn', ''), '院内病历号', 80, True),
               'consent': True, 'remember': remember, 'submitted': stamp()}
    receipt = secrets.token_urlsafe(32)
    expires = min(item['expires'], after(24))
    c.execute("UPDATE invite SET state='submitted',payload=?,expires=? WHERE id=?", (j(payload), expires, item['id']))
    c.execute('INSERT INTO invite_receipt(invite,session_hash,expires) VALUES(?,?,?)',
              (item['id'], digest(receipt), expires))
    return public_status(c, {**item, 'state': 'submitted'}), receipt


def invite_claim(c, item):
    require(item['state'] == 'approved', '等待医生确认', 409)
    bid = item['binding']
    remember = scalar(c, 'SELECT remember FROM device_binding WHERE id=?', bid)
    token = secrets.token_urlsafe(32)
    hours = DEVICE_DAYS * 24 if remember else 12
    c.execute('UPDATE device_binding SET token_hash=?,last_seen=?,expires=? WHERE id=?',
              (digest(token), stamp(), after(hours), bid))
    c.execute('DELETE FROM invite_receipt WHERE invite=?', (item['id'],))
    return token, hours * 3600 if remember else None


def binding(c, token):
    row = one(c, """SELECT id,member FROM device_binding WHERE token_hash=? AND last_seen IS NOT NULL
                    AND revoked IS NULL AND expires>?""", digest(token), stamp())
    require(row, UNBOUND, 401)
    return row


def consult_session(c, device, eid=None):
    projects = rows(c, """SELECT e.id AS eid,coalesce(v.title,p.title) AS title FROM enrollment e
                          JOIN program p ON p.ref=e.program JOIN version v ON e.program=v.ref AND e.ver=v.ver
                          WHERE e.member=? AND e.state='在管' ORDER BY e.id DESC""", device['member'])
    doctor = profile(c)
    if eid is not None:
        eid = integer(eid)
        require(any(x['eid'] == eid for x in projects), '本次随访已结束，请联系医生', 409)
    if not projects:
        return {'doctor_name': doctor['doctor_name'], 'message': '当前暂无进行中的随访项目，请联系医生'}
    if eid is None and len(projects) == 1:
        eid = projects[0]['eid']
    progress = inbox.public_progress(c, eid) if eid else {}
    return {**doctor, 'projects': projects, 'today': day(), **progress}


def workbench(s, _):
    """保留按派发任务统计的三个旧分类，待办与今日应发独立查询。"""
    s.medical()
    today = day()
    tasks = rows(s.db, """
        SELECT t.id,t.eid,t.title,t.kind,t.due,t.submitted,m.name,m.mrn,m.code,coalesce(v.title,p.title) AS program,
               l.forwarded_at,l.expires AS link_expires,
               CASE WHEN t.submitted IS NOT NULL THEN 'submitted'
                    WHEN t.due < ?1 THEN 'overdue' ELSE 'today' END AS bucket
        FROM task t JOIN enrollment e ON e.id=t.eid
        JOIN member m ON m.id=e.member JOIN program p ON p.ref=e.program JOIN version v ON v.ref=e.program AND v.ver=e.ver
        LEFT JOIN task_link l ON l.task=t.id AND l.eid=t.eid AND l.member=e.member
          AND l.revoked_at IS NULL AND l.consumed_at IS NULL AND l.expires>?2
        WHERE e.state='在管' AND t.terminated IS NULL AND t.termination_reason IS NULL
          AND ((t.submitted IS NULL AND t.due <> '' AND t.due <= ?1)
               OR substr(t.submitted,1,10) BETWEEN date(?1,'-6 days') AND ?1)
        ORDER BY t.submitted IS NOT NULL, t.submitted DESC, t.due, t.id DESC
    """, today, stamp())
    applications = invites(s, {}, submitted=True)
    due = rows(s.db, """SELECT f.*,m.name,m.code,m.mrn,v.title AS program FROM followup_plan f
        JOIN enrollment e ON f.eid=e.id AND f.member=e.member JOIN member m ON m.id=f.member
        JOIN version v ON e.program=v.ref AND e.ver=v.ver
        WHERE f.state='待发起' AND f.due<=? AND e.state='在管' ORDER BY f.due,f.id""", today)
    return {'today': today, 'tasks': tasks, 'invites': applications, 'invite_count': len(applications),
            'todos': inbox.queue(s, resolved_since=day(-6)), 'due_plans': due}


def people(s, d):
    q = text(d.get('q', ''), '搜索', 150, True).lower()
    return rows(s.db, """SELECT m.id,m.name,m.mrn,m.code,m.sex,m.birth,m.phone,m.created,count(e.id) AS total,
             count(CASE WHEN e.state='在管' THEN 1 END) AS active
             FROM member m LEFT JOIN enrollment e ON e.member=m.id
             WHERE (? OR m.family=?) AND (instr(lower(m.name),?) OR instr(lower(m.mrn),?) OR instr(lower(m.code),?))
             GROUP BY m.id ORDER BY m.id DESC""", s.doctor, s.owner, q, q, q)


def memberships(s, mid=None):
    require(mid or not s.doctor)
    flt = 'e.member=?' if mid else 'm.family=?'
    result = rows(s.db, ENROLL + 'WHERE ' + flt + ' ORDER BY e.id DESC', mid or s.owner)
    for x in result:
        x.pop('family')
    return result


def person(s, d):
    m = s.member(d.get('id'))
    if s.doctor:
        device = one(s.db, """SELECT last_seen FROM device_binding WHERE member=? AND revoked IS NULL
                              AND expires>? ORDER BY id DESC LIMIT 1""", m['id'], stamp())
        m['timeline'] = inbox.timeline(s, m['id'])
        m['bound'] = bool(device and device['last_seen'])
        m['awaiting_claim'] = bool(device and not device['last_seen'])
    m['enrollments'] = memberships(s, m['id'])
    return m


def add_member(s, d):
    s.patient()
    name = text(d.get('name'), '姓名', 60)
    mrn = text(d.get('mrn', ''), '院内病历号', 80, True)
    birth = text(d.get('birth', ''), '生日', 10, True)
    if birth:
        birth = date_string(birth)
        require(birth <= day(), '生日不能晚于今天')
    phone = text(d.get('phone', ''), '联系电话', 20, True)
    require(not phone or re.fullmatch(r'[\d -]{6,20}', phone), '联系电话格式有误')
    sex = choice(d.get('sex', '其他'), ('女', '男', '其他'), '性别')
    try:
        mid = s.db.execute('INSERT INTO member(family,name,mrn,sex,birth,phone,created,code) VALUES(?,?,?,?,?,?,?,?)',
                           (s.owner, name, mrn, sex, birth, phone, stamp(), member_code(s.db))).lastrowid
    except sqlite3.IntegrityError:
        raise Fault('该病历号已存在', 409)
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
    ended = stamp()
    s.db.execute('UPDATE enrollment SET state=?,ended=? WHERE id=?', (state, ended, e['id']))
    s.db.execute("""UPDATE task SET terminated=?,termination_reason=?
                    WHERE eid=? AND submitted IS NULL AND terminated IS NULL""",
                 (ended, f'随入组终止（{state}）', e['id']))
    s.db.execute("""UPDATE task_link SET revoked_at=? WHERE eid=? AND consumed_at IS NULL AND revoked_at IS NULL""",
                 (ended, e['id']))
    s.db.execute('DELETE FROM staged_file WHERE eid=?', (e['id'],))
    cancelled = s.db.execute("""UPDATE followup_plan SET state='已取消',updated=?
                                WHERE eid=? AND state='待发起'""", (ended, e['id']))
    if cancelled.rowcount:
        inbox.sync_plan(s.db, e['id'])
    return {'eid': e['id'], 'state': state}


def notifications(s, mark=False):
    s.patient()
    if mark:
        s.db.execute('UPDATE notice SET opened=? WHERE opened IS NULL AND member IN (SELECT id FROM member WHERE family=?)',
                     (stamp(), s.owner))
    return rows(s.db, """SELECT n.id,n.member,m.name,n.created,n.opened,e.id AS eid,t.id AS task,
           CASE WHEN e.id IS NULL THEN '该记录不可用或无权访问' ELSE n.content END AS content,
           e.state AS enrollment_state,e.ended AS enrollment_ended,coalesce(v.title,p.title) AS program_title,
           t.title AS task_title,t.submitted AS task_submitted,t.terminated AS task_terminated
           FROM notice n JOIN member m ON n.member=m.id
           LEFT JOIN enrollment e ON e.id=n.eid AND e.member=n.member AND
                (n.task IS NULL OR EXISTS(SELECT 1 FROM legacy_task WHERE id=n.task AND eid=e.id))
           LEFT JOIN version v ON v.ref=e.program AND v.ver=e.ver
           LEFT JOIN program p ON p.ref=e.program
           LEFT JOIN legacy_task t ON t.id=n.task AND t.eid=e.id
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


def task_keys(eid, due, kind, title, payload, ref, revision, allow=False, hint='', parent=None, plan=None):
    """同一份简单问卷无论从助手或手动发起都只建一次。兼认原助手创建的旧任务。"""
    current = digest(j(['followup', eid, due, kind, title, payload, ref, revision, allow, hint, parent, plan]))
    earlier = digest(j([eid, kind, title, due, payload, ref, revision])) if not (allow or hint or parent or plan) else None
    return current, earlier


def dispatch(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'))
    require(d.get('confirmed') is True, '请确认收件人、日期和任务内容')
    due = date_string(d.get('due', day()))
    title, payload, ref, revision = task_content(s.db, d)
    current, original = task_keys(e['id'], due, d['kind'], title, payload, ref, revision)
    tid = scalar(s.db, f'SELECT id FROM {"legacy_task" if s.legacy_qa else "task"} WHERE eid=? AND dedupe IN (?,?)',
                 e['id'], original, None if s.legacy_qa else current)
    if tid:
        return {'id': tid, 'duplicate': True}
    tid = s.db.execute("""INSERT INTO task(eid,kind,title,due,created,payload,asset,revision,dedupe)
            VALUES(?,?,?,?,?,?,?,?,?)""", (e['id'], d['kind'], title, due, stamp(), j(payload), ref, revision,
                                            original if s.legacy_qa else current)).lastrowid
    notice(s.db, e, f'收到新任务「{title}」', task=tid)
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


def submission(s, d, *, via_link=False):
    s.patient()
    c = s.db
    task = s.task(d.get('id'))
    tid, eid = task['id'], task['eid']
    require(via_link or not scalar(c, 'SELECT 1 FROM task_link WHERE task=?', tid), '请使用本次随访链接', 403)
    require(task['terminated'] is None, '该任务已终止', 409)
    if task['submitted']:
        return {'id': tid, 'duplicate': True}
    require(task['due'] <= day(), '该任务尚未到填写日期')
    kind, grade_info = task['kind'], None
    if kind in ('survey', 'scale'):
        result, grade_info = grade(task['payload'], d.get('answers'), kind == 'scale')
    elif kind == 'monitor':
        result = course.patient_readings(task, d)
    elif kind == 'report':
        result = []
    else:
        require(d.get('read') is True, '请先确认已阅读')
        result = []
    time = stamp()
    result_json = j(result)
    cursor = c.execute('UPDATE task SET response=?,submitted=? WHERE id=? AND submitted IS NULL AND terminated IS NULL',
                       (result_json, time, tid))
    if cursor.rowcount != 1:
        require(s.task(tid)['submitted'], '该任务已终止', 409)
        return {'id': tid, 'duplicate': True}
    if grade_info:
        c.execute('INSERT INTO assessment(eid,task,asset,revision,score,band,alerts,created) VALUES(?,?,?,?,?,?,?,?)',
                  (eid, tid, task['asset'], task['revision'], grade_info['score'], grade_info['band'],
                   j(grade_info['alerts']), time))
    if kind == 'monitor':
        body = '\n'.join(f"{r['observed']}　{r['label']}　{r['answer']}" for r in result)
        doc = record(c, eid, '监测记录', task['title'], body, task=tid)
        course.describe(c, eid, doc, result[-1]['observed'], '患者自述', '患者')
        course.save_readings(c, task, doc, result, time)
    elif result:
        a = '；'.join(f'题{i}「{v["label"]}」答「{v["answer"]}」' for i, v in enumerate(result, 1))
        b = '；'.join(f'题{i}答「{v["answer"]}」' for i, v in enumerate(result, 1))
        e = s.enrollment(eid)
        suffix = '；无肺癌相关观测指标' if e['program'] == ARCHIVE_PROGRAM and kind == 'survey' and task['title'] == EXPERIENCE['title'] else ''
        label = '问卷' if kind == 'survey' else '量表'
        title = task['title']
        record(c, eid, label, f'{title}提交：{a}{suffix}', a, task=tid)
        record(c, eid, '打卡', f'{label}「{title}」填答记录：{b}{suffix}', b, task=tid)
        job(c, eid, '指标抽取', {'任务': tid, '新记录': 0, '说明': '问卷答案按原文归档，未自动推断观测值'})
        job(c, eid, '旅程更新', {'任务': tid, '档案来源': [label, '打卡'], '说明': '已登记填答，未推断疾病阶段'})
    elif kind != 'report':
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
    return course.note_values(c, eid)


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
            if doc.get('measured_at'):
                course.parse_value(metric, value)
                source['measured_at'] = doc['measured_at']
            c.execute('INSERT INTO observation(eid,key,value,observed,source) VALUES(?,?,?,?,?)',
                      (eid, metric['key'], value, doc.get('measured_at') or doc.get('occurred') or doc['created'], j(source)))
            count += 1
            seen.add(pair)
    job(c, eid, '指标抽取', {'本地随访记录': len(documents), '新记录': count,
                          '说明': '只读取明确标注字段和单位的数值，按来源文档去重'})
    return count


def save_note(s, eid, body, *, occurred=None, measured_at=None, **origin):
    s.medical()
    e = s.enrollment(eid)
    body = text(body, '随访记录', 3500)
    docid = record(s.db, eid, '随访记录', body.splitlines()[0][:100], body)
    course.describe(s.db, eid, docid, occurred, '医生确认', course.author(s.db), **origin)
    doc = one(s.db, 'SELECT id,created,content FROM document WHERE id=? AND eid=?', docid, eid)
    doc.update(occurred=occurred, measured_at=measured_at)
    count = extract_observations(s, e, [doc])
    require(not measured_at or count, '请按提示写明指标、数值和单位。同一指标只写一次，或清空测量时间。')
    return docid, count


def confirm_note(s, d):
    s.medical()
    c, eid = s.db, s.enrollment(d.get('eid'))['id']

    def save():
        previous = integer(d['previous']) if d.get('previous') else None
        source = integer(d['source_document']) if d.get('source_document') else None
        todo = integer(d['todo']) if d.get('todo') else None
        version = 1
        if previous:
            old = found(one(c, """SELECT x.*,doc.id FROM document doc LEFT JOIN document_detail x
                ON x.document=doc.id AND x.eid=doc.eid WHERE doc.eid=? AND doc.id=? AND doc.kind='随访记录'""",
                            eid, previous), '上版记录')
            require(not scalar(c, 'SELECT 1 FROM document_detail WHERE previous=?', previous), '记录已更新，请刷新', 409)
            version = (old['version'] or 1) + 1
            source, todo = source or old['source_document'], todo or old['todo']
        if source:
            found(one(c, 'SELECT id FROM document WHERE eid=? AND id=?', eid, source), '依据')
        if todo:
            found(one(c, 'SELECT id FROM todo WHERE eid=? AND id=?', eid, todo), '待办')
        occurred = course.event_time(d.get('occurred'))
        measured_at = course.event_time(d.get('measured_at'))
        require(not measured_at or len(measured_at) > 10, '测量时间请至少精确到分钟')
        basis = text(d.get('basis', ''), '核对依据', 500, True) or ('核对档案原文' if source else '医生直接记录')
        doc, _ = save_note(s, eid, d.get('content'), occurred=occurred, measured_at=measured_at, source=source, basis=basis,
                           todo=todo, previous=previous, version=version)
        return {'id': doc, 'version': version}

    return confirmed_write(s, 'course-note', d, save)


def stage_material(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'), False)
    return found(one(s.db, """SELECT position,title,body,ver FROM stage
                 WHERE ref=? AND ver=? AND position=?""",
                     e['program'], e['ver'], integer(d.get('position'))), '本版方案阶段')


def confirm_stage(s, d):
    """只改变在管入组的随访阶段，保留旧标记和依据，不生成任务、计划或诊疗判断。"""
    s.medical()
    e, c = s.enrollment(d.get('eid')), s.db

    def save():
        previous = course.stage_fact(s, e)
        expected = integer(d.get('previous'), 0) or None
        require(expected == (previous and previous['档案']) and integer(d.get('ver')) == e['ver'],
                '随访阶段已更新，请刷新后核对', 409)
        position = integer(d.get('position'), 0, label='方案阶段') or None
        require(position != e['stage'] or (position and not previous), '当前阶段没有变化', 409)
        stage = stage_material(s, d) if position else None
        date = course.event_time(d.get('occurred'), date_only=True) or day()
        require(date >= e['started'][:10] and (not previous or date >= previous['生效日期']),
                '生效日期不能早于入组或上次阶段确认')
        basis = text(d.get('basis', ''), '确认依据' if position else '撤回原因', 500, bool(position))
        title = f"第 {position} 阶段 · {stage['title']}" if stage else '撤回阶段标记'
        prior = f"第 {e['stage']} 阶段 · {e['stage_title']}" if e['stage'] else '未记录'
        content = f"{e['title']} · 方案 v{e['ver']}\n此前　{prior}\n本次　{title}"
        doc = record(c, e['id'], '随访阶段', title, content)
        version = previous['版本'] + 1 if previous else 1
        course.describe(c, e['id'], doc, date, '医生确认', course.author(c), basis=basis or '医生按随访方案确认',
                        previous=expected, version=version)
        c.execute('UPDATE enrollment SET stage=? WHERE id=?', (position, e['id']))
        return dict(id=doc, version=version, position=position)

    return confirmed_write(s, 'course-stage', d, save)


def reextract(s, d):
    s.medical()
    e = s.enrollment(d.get('eid'))
    documents = rows(s.db, """SELECT d.id,d.created,d.content,x.occurred FROM document d LEFT JOIN document_detail x
                     ON x.document=d.id AND x.eid=d.eid WHERE d.eid=? AND d.kind='随访记录'
                     AND NOT EXISTS(SELECT 1 FROM document_detail n WHERE n.previous=d.id) ORDER BY d.id""", e['id'])
    return {'documents': len(documents), 'added': extract_observations(s, e, documents)}


def job_history(c, eid):
    jobs = rows(c, 'SELECT * FROM job WHERE eid=? ORDER BY id DESC', eid)
    for item in jobs:
        try:
            hydrate(item, 'details')
        except (ValueError, TypeError):
            item['details'] = None
        if not isinstance(item['details'], dict):
            item['details'] = {'说明': '旧作业详情无法解析，待核对'}
    return jobs


def overview(s, d):
    e = s.enrollment(d.get('eid'), False)
    eid = e['id']
    c = s.db
    task_list = rows(c, f"""SELECT id,eid,kind,title,due,created,submitted,terminated,termination_reason,asset,revision
             FROM {s.task_table}
             WHERE eid=? ORDER BY due DESC,id DESC""", eid)
    docs = course.documents(c, eid) if s.doctor else rows(c, f"""SELECT d.*,f.name AS filename FROM {s.document_table} d LEFT JOIN attachment f ON f.id=d.file AND f.eid=d.eid
            WHERE d.eid=? ORDER BY d.id DESC""", eid)
    obs = observed_values(c, eid)
    if not s.doctor:
        visible = {x['id'] for x in docs} if s.bound_member is None else set()
        obs = [{k: x[k] for k in ('id', 'eid', 'key', 'label', 'unit', 'value', 'observed', 'source')}
               for x in obs if x['source'] in visible]
    data = {'enrollment': e, 'tasks': task_list, 'documents': docs, 'observations': obs, 'today': day()}
    if s.doctor:
        data['course'] = course.overview(s, eid, inbox.plans(c, eid), docs=docs)
        data.update(todos=inbox.queue(s, eid=eid), metrics=rows(c, 'SELECT * FROM metric WHERE ref=? AND enabled ORDER BY position,rowid', e['program']),
                    jobs=job_history(c, eid), journey=one(c, 'SELECT * FROM journey_state WHERE eid=?', eid),
                    decisions=rows(c, 'SELECT * FROM decision WHERE eid=? ORDER BY id', eid),
                    stages=rows(c, 'SELECT position,title FROM stage WHERE ref=? AND ver=? ORDER BY position', e['program'], e['ver']),
                    assessments=[hydrate(x, 'alerts') for x in rows(c, """SELECT a.*,t.title FROM assessment a
                         JOIN task t ON t.id=a.task WHERE a.eid=? ORDER BY a.id DESC""", eid)])
    return data


def task_detail(s, d):
    task = task_view(s.task(d.get('id'), False), s.doctor)
    if s.doctor:
        e = s.enrollment(task['eid'], False)
        task['recipient'] = dict(name=e['name'], program=e['title'], state=e['state'])
        task['links'] = inbox.links(s.db, task['id'], task['eid'])
        task['todo'] = scalar(s.db, 'SELECT id FROM todo WHERE task=? AND eid=?', task['id'], task['eid'])
    return task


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
    require(data and len(data) <= 20 * 1024 * 1024, '请选择 20 MB 以内的非空文件')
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
