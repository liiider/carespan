"""限时任务与主动转交。写操作均在请求的 BEGIN IMMEDIATE 内完成。"""
import datetime as dt
import json
import re
import secrets

import care
import course
import inbox
from catalog import j, one, rows, scalar
from core import Scope, choice, date_string, day, found, integer, require, stamp, text

CLOSED = '本次随访已结束。如需补充，请联系医生'


def deadline(d, due):
    expires = d.get('expires')
    if expires is None:
        date = dt.date.fromisoformat(max(due, day()))
        require(date <= dt.date.max - dt.timedelta(days=2), '请检查任务日期')
        expires = (date + dt.timedelta(days=2)).isoformat() + ' 23:59:00'
    value = inbox.timestamp(expires)
    require(value > stamp() and value[:10] >= due, '截止时间须晚于现在，且不早于任务日期')
    return value


def issue(c, e, tid, expires):
    token = secrets.token_urlsafe(32)
    lid = c.execute("""INSERT INTO task_link(task,eid,member,token_hash,expires,created)
                       VALUES(?,?,?,?,?,?)""", (tid, e['id'], e['member'], care.digest(token), expires, stamp())).lastrowid
    contact = care.profile(c)['doctor_contact']
    if not contact.startswith('请'):
        contact = '请通过' + contact + '联系医生'
    return {'id': tid, 'task': tid, 'link_id': lid, 'expires': expires, 'link': '/t/' + token,
            'message': '您好，请打开下方链接补充本次随访资料。若打不开或需要更正，' + contact.rstrip('。') + '。',
            'duplicate': False}


def recipients(s, _):
    s.medical()
    return rows(s.db, """SELECT e.id AS eid,m.name,m.code,v.title AS program,e.started,e.ver
        FROM enrollment e JOIN member m ON m.id=e.member JOIN version v ON v.ref=e.program AND v.ver=e.ver
        WHERE e.state='在管' ORDER BY m.name,e.id DESC""")


def received_reports(s, d):
    """发起或重发上传任务前提示核对。只取本次入组已经确认转交的材料。"""
    s.medical()
    e = s.enrollment(d.get('eid'))
    files = rows(s.db, """SELECT d.id AS document,d.file,f.name,d.created,x.occurred,t.id AS receipt,
             count(*) OVER() AS total
        FROM document d JOIN attachment f ON f.id=d.file AND f.eid=d.eid
        JOIN handoff h ON h.eid=d.eid AND f.owner='handoff:'||h.id
        JOIN todo t ON t.handoff=h.id AND t.eid=h.eid AND t.member=h.member
        LEFT JOIN document_detail x ON x.document=d.id AND x.eid=d.eid
        WHERE d.eid=? AND h.member=? AND d.kind='报告' AND t.kind='handoff'
        ORDER BY d.id DESC LIMIT 3""", e['id'], e['member'])
    total = files[0]['total'] if files else 0
    for f in files:
        del f['total']
    return dict(latest=files[0]['document'] if files else 0, count=total, files=files)


def check_reports(s, d, eid):
    if 'reviewed_report' in d:
        previous = integer(d['reviewed_report'], 0)
        require(previous == received_reports(s, {'eid': eid})['latest'],
                '患者刚提交了新的报告，请核对后再决定是否需要上传', 409)


def create(s, d, *, supplement=False, guidance=False):
    s.medical()
    require(d.get('confirmed') is True, '请确认收件人、日期和任务内容')
    c = s.db
    parent = s.task(d.get('parent_task', d.get('task'))) if supplement else None
    if parent:
        require(parent['submitted'], '原任务尚未提交', 409)
        require(integer(d.get('eid', parent['eid'])) == parent['eid'], '原任务与项目不符')
    e = s.enrollment(parent['eid'] if parent else d.get('eid'))
    due = date_string(d.get('due', day()))
    expires = deadline(d, due)
    if parent and not d.get('kind'):
        kind = parent['kind']
        title, payload, ref, revision = (parent[k] for k in ('title', 'payload', 'asset', 'revision'))
    else:
        kind = d.get('kind')
        if kind == 'monitor':
            title, payload, ref, revision = course.snapshot(s, d)
        elif kind == 'report':
            title = text(d.get('title') or '上传报告', '标题', 160)
            payload, ref, revision = {}, None, None
        else:
            title, payload, ref, revision = care.task_content(c, d)
            if guidance:
                payload['guidance'] = True
    allow = d.get('allow_upload', bool(parent and parent['allow_upload']))
    require(type(allow) is bool, '请检查上传选项')
    allow = allow or kind == 'report'
    hint = text(d.get('upload_hint', parent['upload_hint'] if parent else ''), '材料提示', 240, True) if allow else ''
    pid = parent['id'] if parent else None
    plan = integer(d['plan']) if d.get('plan') is not None else None
    key, old = care.task_keys(e['id'], due, kind, title, payload, ref, revision, allow, hint, pid, plan)
    tid = scalar(c, 'SELECT id FROM task WHERE eid=? AND dedupe IN (?,?)', e['id'], key, old)
    if tid:
        # 原始令牌不落库。重试只确认原任务，补领链接必须显式重发。
        return {'id': tid, 'task': tid, 'eid': e['id'], 'duplicate': True}
    if allow:
        check_reports(s, d, e['id'])
    tid = c.execute("""INSERT INTO task(eid,kind,title,due,created,payload,asset,revision,dedupe,
                       allow_upload,upload_hint,parent_task) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (e['id'], kind, title, due, stamp(), j(payload), ref, revision, key, allow, hint, pid)).lastrowid
    if plan:
        changed = c.execute("""UPDATE followup_plan SET task=?,state='已发起',updated=?
            WHERE id=? AND eid=? AND member=? AND state='待发起'""", (tid, stamp(), plan, e['id'], e['member']))
        require(changed.rowcount, '该安排已变更，请刷新', 409)
        inbox.sync_plan(c, e['id'])
    return issue(c, e, tid, expires)


def reissue(s, d):
    s.medical()
    t = s.task(d.get('task', d.get('id')))
    require(not t['submitted'] and not t['terminated'] and not t['termination_reason'], '任务已结束', 409)
    e = s.enrollment(t['eid'])
    if 'expected_link' in d:
        require(d.get('confirmed') is True, '请确认签发链接')
        current = scalar(s.db, 'SELECT coalesce(max(id),0) FROM task_link WHERE eid=? AND task=?', e['id'], t['id'])
        require(integer(d['expected_link'], 0) == current, '链接已更新，请重新打开任务核对', 409)
    expires = deadline(d, t['due'])
    if t['allow_upload']:
        check_reports(s, d, e['id'])
    s.db.execute("""UPDATE task_link SET revoked_at=? WHERE task=? AND revoked_at IS NULL
                    AND consumed_at IS NULL""", (stamp(), t['id']))
    s.db.execute("""DELETE FROM staged_file WHERE owner_kind='task_link' AND owner_ref IN
                    (SELECT CAST(id AS TEXT) FROM task_link WHERE task=?)""", (t['id'],))
    return issue(s.db, e, t['id'], expires)


def change_link(s, d, *, revoke=False):
    s.medical()
    lid = integer(d.get('link_id', d.get('id')))
    link = found(one(s.db, 'SELECT * FROM task_link WHERE id=?', lid), '链接')
    t = s.task(link['task'])
    require(not (link['revoked_at'] or link['consumed_at'] or t['submitted'] or t['terminated'])
            and (revoke or link['expires'] > stamp()), '链接已失效', 409)
    action = 'revoked' if revoke else choice(d.get('action'), ('copied', 'forwarded'), '链接状态')
    field = action + '_at'
    s.db.execute(f'UPDATE task_link SET {field}=coalesce({field},?) WHERE id=?', (stamp(), lid))
    if revoke:
        s.db.execute("DELETE FROM staged_file WHERE owner_kind='task_link' AND owner_ref=?", (str(lid),))
    return inbox.links(s.db, t['id'], t['eid'])[0]


def public_task(c, name, d, cookie):
    token = d.get('token')
    require(isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9_-]{43}', token), CLOSED, 410)
    if name == 'task-receipt':
        # 仅供同一页面在响应丢失时恢复。网址本身无法换取任何历史资料。
        device = care.binding(c, cookie)
        key = care.digest(text(d.get('request_id'), '请求编号', 80))
        saved = scalar(c, """SELECT 1 FROM task_link l JOIN enrollment e ON e.id=l.eid AND e.member=l.member
            WHERE token_hash=? AND l.member=? AND request_hash=? AND submitted_by=? AND consumed_at IS NOT NULL
            AND e.state='在管' AND l.expires>?""", care.digest(token), device['member'], key, device['id'], stamp())
        return {'state': 'submitted' if saved else 'unknown'}
    link = one(c, """SELECT l.id,l.task,l.member,l.eid,l.expires,t.allow_upload FROM task_link l
        JOIN task t ON t.id=l.task AND t.eid=l.eid JOIN enrollment e ON e.id=l.eid AND e.member=l.member
        WHERE l.token_hash=? AND l.expires>? AND l.consumed_at IS NULL AND l.revoked_at IS NULL
        AND e.state='在管' AND t.submitted IS NULL AND t.terminated IS NULL AND t.termination_reason IS NULL""",
               care.digest(token), stamp())
    require(link, CLOSED, 410)
    # 链接只定位任务，微信预览、转发或清除凭证后不能据此读取题面。
    require(cookie, '请用建档时的设备打开，或联系医生更换绑定。', 401)
    binding = scalar(c, """SELECT id FROM device_binding WHERE token_hash=? AND member=?
                       AND last_seen IS NOT NULL AND revoked IS NULL AND expires>?""",
                     care.digest(cookie), link['member'], stamp())
    require(binding, CLOSED, 410)
    owner = ('task_link', str(link['id']), link['member'], link['eid'])
    scope = Scope(c, None, bound_member=link['member'])
    t = scope.task(link['task'])
    if name == 'task':
        public = care.task_view(t, False)
        return {**care.profile(c), 'expires': link['expires'], 'today': day(),
                **{k: public[k] for k in ('kind', 'title', 'due', 'payload', 'allow_upload', 'upload_hint', 'revision')}}
    if name == 'task-upload':
        require(t['due'] <= day(), '该任务尚未到填写日期')
        require(link['allow_upload'], '本次随访无需附件')
        return stage(c, owner, d, min(link['expires'], care.after(24)))
    require(name == 'task-submit', '地址无效', 404)
    files = selected_files(d)
    require(bool(files) == bool(t['allow_upload']), '请上传所需报告' if t['allow_upload'] else '本次随访无需附件')
    care.submission(scope, {**d, 'id': t['id']}, via_link=True)
    saved = promote(c, owner, files, 'task:' + str(t['id']), task=t['id'], dates=d.get('file_dates', {}))
    alerts = json.loads(scalar(c, 'SELECT alerts FROM assessment WHERE task=? AND eid=?', t['id'], t['eid']) or '[]')
    reasons = ['随访提交'] + (['测评提醒'] if alerts else []) + (['新报告'] if saved else [])
    answers = scope.task(t['id'])['response']
    summary = '、'.join(x['answer'] for x in answers) or ('已上传报告' if t['kind'] == 'report' else '已阅读')
    inbox.enqueue(c, t['eid'], link['member'], 'task:' + str(t['id']), t['title'], summary[:300],
                  reasons, task=t['id'], priority=bool(alerts))
    now = stamp()
    recovery = care.digest(text(d['request_id'], '请求编号', 80)) if 'request_id' in d else None
    changed = c.execute("""UPDATE task_link SET consumed_at=?,submitted_by=?,request_hash=?
                           WHERE id=? AND consumed_at IS NULL AND revoked_at IS NULL AND expires>?""",
                        (now, binding, recovery, link['id'], now))
    require(changed.rowcount, CLOSED, 410)
    return {'state': 'submitted'}


OWNER = 'owner_kind=? AND owner_ref=? AND member=? AND eid=?'


def stage(c, owner, d, expires):
    c.execute('DELETE FROM staged_file WHERE expires<=?', (stamp(),))
    if 'delete' in d:
        changed = c.execute(f'DELETE FROM staged_file WHERE {OWNER} AND consumed=0 AND id=?',
                            (*owner, integer(d['delete'])))
        require(changed.rowcount, '附件不可用')
        return {'deleted': True}
    name, ext, body = care.decode_file(d, ['.pdf', '.png', '.jpg', '.jpeg'])
    mime = {'.pdf': 'application/pdf', '.png': 'image/png'}.get(ext, 'image/jpeg')
    fid = c.execute("""INSERT INTO staged_file(owner_kind,owner_ref,member,eid,name,mime,body,created,expires)
                       VALUES(?,?,?,?,?,?,?,?,?)""", (*owner, name, mime, body, stamp(), expires)).lastrowid
    return {'id': fid, 'name': name, 'mime': mime}


def selected_files(d):
    values = d.get('files', [])
    require(isinstance(values, list) and len(values) <= 20, '每次最多提交 20 份附件')
    ids = [integer(x) for x in values]
    require(len(set(ids)) == len(ids), '请勿重复选择附件')
    return ids


def archive_report(c, eid, item, author, task, occurred=None):
    aid = c.execute("""INSERT INTO attachment(owner,eid,name,mime,body,created) VALUES(?,?,?,?,?,?)""",
                    (author, eid, item['name'], item['mime'], item['body'], stamp())).lastrowid
    doc = care.record(c, eid, '报告', item['name'], '患者上传报告', task=task, file=aid)
    course.describe(c, eid, doc, occurred, '原始资料', '患者', basis='患者上传，内容未解析')
    return aid


def promote(c, owner, files, author, *, task=None, dates=None):
    saved = []
    eid = owner[3]
    require(isinstance(dates, dict) and set(dates) <= {str(fid) for fid in files}, '报告日期与附件不符')
    for fid in files:
        occurred = course.event_time(dates.get(str(fid)), date_only=True)
        item = one(c, f"""SELECT name,mime,body FROM staged_file WHERE {OWNER}
                       AND id=? AND consumed=0 AND expires>?""", *owner, fid, stamp())
        require(item, '附件不可用，请重新上传')
        aid = archive_report(c, eid, item, author, task, occurred)
        saved.append(aid)
        c.execute("UPDATE staged_file SET consumed=1,body=X'' WHERE id=?", (fid,))
    if owner[0] == 'task_link':
        c.execute(f'DELETE FROM staged_file WHERE {OWNER} AND consumed=0', owner)
    return saved


def consultation(c, key, member, name, d):
    _, eid, _ = key
    owner = ('consult', care.digest(j(key)), member, eid)
    if name == 'handoff-receipt':
        # 请求编号与有效设备、入组和本轮共同限定。仅返回状态。
        request = text(d.get('request_id'), '请求编号', 80)
        source = 'handoff:' + care.digest(j([key, request]))
        saved = scalar(c, """SELECT 1 FROM todo WHERE source_key=? AND eid=? AND member=?
                          AND kind='handoff'""", source, eid, member)
        return {'state': 'received' if saved else 'unknown'}
    if name == 'exit':
        c.execute(f'DELETE FROM staged_file WHERE {OWNER}', owner)
        return {'ok': True}
    if name == 'upload':
        return stage(c, owner, d, care.after(1))
    require(name == 'handoff' and d.get('confirmed') is True, '请确认提交给医生')
    question = text(d.get('question'), '问题', 4000)
    summary = text(d.get('summary', ''), '摘要', 1000, True)
    files = selected_files(d)
    request = text(d.get('request_id', ''), '请求编号', 80, True)
    occurred = course.event_time(d.get('occurred'))
    dates = d.get('file_dates', {})
    require(isinstance(dates, dict) and set(dates) <= {str(fid) for fid in files}, '报告日期与附件不符')
    submitted = [[fid, course.event_time(dates.get(str(fid)), date_only=True)] for fid in files]
    fingerprint = care.digest(j([question, summary, occurred, submitted]))
    source = 'handoff:' + care.digest(j([key, request or [question, summary, files]]))
    previous = one(c, """SELECT h.request_hash FROM todo t JOIN handoff h
                    ON t.handoff=h.id AND t.eid=h.eid AND t.member=h.member
                    WHERE t.source_key=? AND t.eid=? AND t.member=?""", source, eid, member)
    if previous:
        require(previous['request_hash'] == fingerprint, '已收到之前的提交，内容有变动请另行确认', 409)
        return {'state': 'received'}
    hid = c.execute("""INSERT INTO handoff(eid,member,question,summary,created,occurred,request_hash)
                    VALUES(?,?,?,?,?,?,?)""", (eid, member, question, summary, stamp(), occurred, fingerprint)).lastrowid
    saved = promote(c, owner, files, 'handoff:' + str(hid), dates=dates)
    c.execute('UPDATE handoff SET files=? WHERE id=?', (j(saved), hid))
    inbox.enqueue(c, eid, member, source, '主动提问', summary, ['患者转交'] + (['新报告'] if saved else []),
                  handoff=hid)
    return {'state': 'received'}
