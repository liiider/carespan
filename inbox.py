"""医生待办、病程和固定咨询共用的公开投影。"""
import datetime as dt
import json
import re

import course
import extraction
import workload
from catalog import j, one, rows, scalar
from core import choice, date_string, day, found, hydrate, integer, require, stamp, text, write_once

ACTION = {'read': '已阅', 'internal_note': '内部备注', 'public_reply': '患者回复',
          'contact_log': '登记联系', 'schedule_next': '安排随访', 'complete': '处理结果'}


def enqueue(c, eid, member, source, title, summary, reasons, *, task=None, handoff=None, priority=False):
    now = stamp()
    return c.execute("""INSERT INTO todo(eid,member,kind,priority,reasons,source_key,task,handoff,
                        title,summary,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,'待处理',?,?)""",
                     (eid, member, 'handoff' if handoff else 'submission', priority, j(reasons), source,
                      task, handoff, title, summary, now, now)).lastrowid


def plans(c, eid):
    return rows(c, """SELECT f.id,f.due,f.content FROM followup_plan f JOIN enrollment e
                      ON e.id=f.eid AND e.member=f.member WHERE f.eid=? AND f.state='待发起'
                      AND e.state='在管' ORDER BY f.due,f.id""", eid)


def current_plan(c, eid):
    return plans(c, eid) or '未查到已登记的个人随访安排'


def legacy_plan(c, eid):
    """创建结构化安排后，旅程缓存跟随新安排变化，不再视为独立的历史来源。"""
    return scalar(c, """SELECT plan FROM journey_state WHERE eid=? AND NOT EXISTS
                    (SELECT 1 FROM followup_plan f WHERE f.eid=journey_state.eid)""", eid)


def sync_plan(c, eid):
    value = '\n'.join(x['due'] + ' ' + x['content'] for x in plans(c, eid))
    c.execute("""INSERT INTO journey_state(eid,plan,updated) VALUES(?,?,?)
                 ON CONFLICT(eid) DO UPDATE SET plan=excluded.plan,updated=excluded.updated""",
              (eid, value or None, stamp()))


def by_title(items, question):
    """明确点名的标题必须相符，不能在没找到时退回最近的另一份。"""
    titles = set(re.findall('《([^》]+)》', question))
    if titles:
        return [x for x in items if x['title'] in titles]
    names = {x['title'] for x in items if x['title'] and x['title'] in question}
    if not names:
        return items
    names = {n for n in names if not any(n != other and n in other for other in names)}
    return [x for x in items if x['title'] in names]


def public_progress(c, eid, *, date=None, report=False, handoff=False, receipt=None, question=''):
    # 只从这个白名单投影读取。患者查询不接触操作 meta、内部记录、草稿或文件名。
    statuses = rows(c, """SELECT t.id AS receipt,t.kind,t.title,t.created,
        CASE WHEN EXISTS(SELECT 1 FROM todo_action a WHERE a.todo=t.id AND a.eid=t.eid
             AND a.kind='public_reply' AND a.visible_to_patient=1) THEN '医生已回复'
             WHEN t.read_at IS NOT NULL THEN '医生已阅' ELSE '已收到' END AS status,
        EXISTS(SELECT 1 FROM document d WHERE d.eid=t.eid AND d.task=t.task AND d.kind='报告')
        OR EXISTS(SELECT 1 FROM handoff h WHERE h.id=t.handoff AND h.eid=t.eid AND h.files!='[]') AS report
        FROM todo t JOIN enrollment e ON e.id=t.eid AND e.member=t.member
        WHERE t.eid=? AND t.kind IN ('submission','handoff')
        AND (? IS NULL OR substr(t.created,1,10)=?) AND (? IS NULL OR t.id=?)
        AND (NOT ? OR t.kind='handoff') AND (NOT ? OR report)
        ORDER BY t.created DESC,t.id DESC""", eid, date, date, receipt, receipt, handoff, report)
    statuses = by_title(statuses, question)
    if '最近一次' in question or '最新' in question:
        statuses = statuses[:1]
    # 日期限定的是原提交，答复可以在此后任意一天。先选回执，再取这些回执的公开答复。
    statuses = statuses[:30]
    selected = {x['receipt'] for x in statuses}
    query = """SELECT t.id AS receipt,t.title,a.content,a.created FROM todo_action a
        JOIN todo t ON t.id=a.todo AND t.eid=a.eid JOIN enrollment e ON e.id=t.eid AND e.member=t.member
        WHERE a.eid=? AND a.kind='public_reply' AND a.visible_to_patient=1 AND t.kind IN ('submission','handoff')"""
    if not (question or date or report or handoff or receipt):
        # 固定入口最新公开答复可能属于很早的提交，不能受最近三十份回执的展示上限影响。
        replies = rows(c, query + ' ORDER BY a.created DESC,a.id DESC LIMIT 30', eid)
    else:
        replies = rows(c, query + ' AND a.todo IN (' + ','.join('?' for _ in selected)
                       + ') ORDER BY a.created DESC,a.id DESC', eid, *selected) if selected else []
    return {'statuses': statuses, 'replies': replies, 'plans': plans(c, eid)}


def links(c, tid, eid):
    return rows(c, """SELECT id,expires,created,copied_at,forwarded_at,consumed_at,revoked_at,
                     expires<=? AS expired FROM task_link WHERE task=? AND eid=? ORDER BY id DESC""",
                stamp(), tid, eid)


def queue(s, *, eid=None, todo_id=None, resolved_since=None, as_of=None):
    s.medical()
    result = rows(s.db, f"""SELECT t.*,m.name,m.code,m.mrn,v.title AS program,e.state AS enrollment_state,
        e.started, a.score,a.band,a.alerts,h.question, {workload.STATE} AS visible_state, last.created AS last_at
        FROM todo t JOIN enrollment e ON e.id=t.eid AND e.member=t.member JOIN member m ON m.id=t.member
        JOIN version v ON v.ref=e.program AND v.ver=e.ver
        LEFT JOIN assessment a ON a.task=t.task AND a.eid=t.eid
        LEFT JOIN handoff h ON h.id=t.handoff AND h.member=t.member AND h.eid=t.eid
        {workload.LAST_CONTACT}
        WHERE (? IS NULL OR t.eid=?) AND (? IS NULL OR t.id=?)
        AND (? IS NULL OR t.resolved_at IS NULL OR t.resolved_at>=?)
        ORDER BY t.priority DESC,t.created,t.id""", eid, eid, todo_id, todo_id, resolved_since, resolved_since)
    if not result:
        return []
    by_id = {x['id']: x for x in result}
    as_of = as_of or stamp()
    now = dt.datetime.fromisoformat(as_of)
    for item in result:
        item['state'] = item.pop('visible_state')
        hydrate(item, 'reasons', 'alerts')
        item['wait_minutes'] = max(0, int((now - dt.datetime.fromisoformat(item['created'])).total_seconds() // 60))
        item['files'] = []
    workload.review_pending(result, workload.reminder_hours(s), as_of)
    if resolved_since:
        # 工作台只需要原因标签，原件清单在打开个案或处理详情时取。
        result.sort(key=lambda x: (-x['priority'], 'reminder' not in x))
        return result
    files = rows(s.db, """SELECT b.id AS todo,f.id,f.name,f.mime FROM document d
        JOIN attachment f ON f.id=d.file AND f.eid=d.eid
        JOIN todo b ON b.eid=d.eid AND (d.task=b.task OR f.owner='handoff:'||b.handoff)
        WHERE d.kind='报告' AND (? IS NULL OR d.eid=?) AND (? IS NULL OR b.id=?) ORDER BY f.id""",
                 eid, eid, todo_id, todo_id)
    for file in files:
        by_id[file.pop('todo')]['files'].append(file)
    return result


def detail(s, d):
    s.medical()
    tid = integer(d.get('id'))
    result = queue(s, todo_id=tid)
    item = found(result[0] if result else None, '待办')
    c, eid = s.db, item['eid']
    if item['task']:
        task = s.task(item['task'], False)
        require(task['eid'] == eid, '任务归属不符', 409)
        task.pop('dedupe', None)
        item['original'] = task
        item['links'] = links(c, task['id'], eid)
        item['assessment'] = one(c, 'SELECT * FROM assessment WHERE task=? AND eid=?', task['id'], eid)
        if item['assessment']:
            hydrate(item['assessment'], 'alerts')
    item['actions'] = [hydrate(x, 'meta') for x in rows(c, """SELECT * FROM todo_action
                        WHERE todo=? AND eid=? ORDER BY id DESC""", tid, eid)]
    item['recent'] = rows(c, """SELECT created,kind,headline,file FROM document WHERE eid=?
        UNION ALL SELECT created,'转交',question,NULL FROM handoff WHERE eid=?
        ORDER BY created DESC LIMIT 8""", eid, eid)
    item['plans'] = plans(c, eid)
    item['course'] = course.overview(s, eid, item['plans'], tid)
    fields = course.monitor_fields(s, {'eid': eid}) if item['enrollment_state'] == '在管' else []
    item['note_metrics'] = [x for x in fields if x['type'] == 'number']
    if item['handoff']:
        item['candidates'] = extraction.listed(c, eid, tid)
        item['can_extract'] = any(m['type'] in ('number', 'enum') for m in fields)
    return item


def act(s, d, *, draft=None):
    s.medical()
    c = s.db
    item = found(one(c, 'SELECT * FROM todo WHERE id=?', integer(d.get('id'))), '待办')
    tid, eid = item['id'], item['eid']
    e = s.enrollment(eid, False)
    require(e['member'] == item['member'], '入组归属不符', 409)
    kind = choice(d.get('kind'), ACTION, '操作')
    request = text(d.get('request_id', ''), '操作编号', 80, True)

    def apply():
        return record_action(c, item, e, kind, d, request, draft)

    if request:
        write_once(s, 'todo-act', d, apply)
    else:
        apply()
    # 重试时只复用操作回执，重新读取最新状态，不复制整份病程。
    return detail(s, d)


def record_action(c, item, e, kind, d, request, draft):
    tid, eid = item['id'], item['eid']
    if request:
        # 老库的操作只有编号，无从核对当时的全部输入。
        history = c.execute('SELECT meta FROM todo_action WHERE todo=? AND eid=?', (tid, eid))
        require(not any(json.loads(r[0]).get('request_id') == request for r in history),
                '该编号已有历史处理，请刷新后核对', 409)
    if 'expected_action' in d:
        last = scalar(c, "SELECT max(id) FROM todo_action WHERE todo=? AND eid=? AND kind!='read'", tid, eid)
        require(integer(d['expected_action'], 0) == (last or 0), '处理记录已更新，请重新打开这条待办核对', 409)
    state, due, now = item['state'], item['next_due'], stamp()
    meta = {'doctor': scalar(c, "SELECT value FROM meta WHERE key='doctor_name'") or '医生'}
    if draft:
        meta.update(draft=draft[0], draft_version=draft[1])
    if request:
        meta['request_id'] = request
    content = ''
    visible = kind == 'public_reply' and d.get('visible_to_patient') is True
    if kind == 'read':
        if item['read_at']:
            return tid
        c.execute('UPDATE todo SET read_at=? WHERE id=?', (now, tid))
    elif kind in ('internal_note', 'public_reply'):
        content = text(d.get('content'), ACTION[kind], 4000)
        if kind == 'public_reply':
            require(not visible or e['state'] == '在管', '该入组已结束，无法在患者入口公开', 409)
            # 保存回复不取消已经定下的补充材料跟进日。登记联系与办结各自独立。
            state = '待反馈'
    elif kind == 'contact_log':
        reply = scalar(c, "SELECT max(id) FROM todo_action WHERE todo=? AND eid=? AND kind='public_reply'", tid, eid)
        if 'reply' in d:
            require(integer(d['reply']) == reply, '请核对最近一次回复后再登记联系', 409)
        if reply:
            meta['reply'] = reply
        method = text(d.get('method', d.get('content')), '联系方式', 120)
        when = timestamp(d.get('contacted_at', now))
        require(when <= now, '联系时间不能晚于现在')
        content = method
        meta.update(method=method, contacted_at=when)
        if d.get('complete') is True:
            state, due = '已办结', None
        elif due and state == '待反馈':
            state = '待补充'
    elif kind == 'schedule_next':
        require(e['state'] == '在管', '该入组已经结束', 409)
        date = date_string(d.get('due'))
        require(date >= day(), '随访日期不能早于今天')
        content = text(d.get('content'), '随访内容', 1000)
        require(not scalar(c, """SELECT 1 FROM followup_plan WHERE eid=? AND state='待发起'
                    AND due=? AND content=?""", eid, date, content), '已有相同安排，请核对待发事项', 409)
        plan = c.execute("""INSERT INTO followup_plan(eid,member,due,content,state,created,updated)
                         VALUES(?,?,?,?,'待发起',?,?)""", (eid, item['member'], date, content, now, now)).lastrowid
        meta.update(plan=plan, due=date)
        sync_plan(c, eid)
    else:
        require(state != '已办结', '该待办已办结', 409)
        state = choice(d.get('state', '已办结'), ('已办结', '待补充'), '处理结果')
        if state == '待补充':
            require(e['state'] == '在管', '该入组已经结束', 409)
            due = date_string(d.get('next_due'))
            require(due >= day(), '请检查跟进日期')
            content = text(d.get('content', ''), '补充要求', 1000, True) or '待补充'
            meta['next_due'] = due
        else:
            due = None
            latest = scalar(c, """SELECT kind FROM todo_action WHERE todo=? AND eid=?
                               AND kind IN ('public_reply','contact_log') ORDER BY id DESC LIMIT 1""", tid, eid)
            if latest == 'contact_log' and not d.get('no_feedback'):
                content = '已联系'
            else:
                content = '无需反馈 · ' + text(d.get('reason', d.get('content')), '无需反馈原因', 1000)
    meta['state'] = state
    c.execute("""INSERT INTO todo_action(todo,eid,kind,content,visible_to_patient,meta,created)
                 VALUES(?,?,?,?,?,?,?)""", (tid, eid, kind, content, visible, j(meta), now))
    if kind != 'read':
        resolved = (item['resolved_at'] or now) if state == '已办结' else None
        c.execute("""UPDATE todo SET state=?,updated=?,next_due=?,resolved_at=?
                     WHERE id=?""", (state, now, due, resolved, tid))
    return tid


def timestamp(value):
    try:
        when = dt.datetime.fromisoformat(str(value))
        require(when.tzinfo is None and len(str(value)) >= 16, '请检查时间')
        return when.isoformat(sep=' ', timespec='seconds')
    except ValueError:
        require(False, '请检查时间')


def answer_text(task):
    """只用当时的作答。监测数值在监测记录中按订正链展示。"""
    if task['kind'] not in ('survey', 'scale'):
        return ''
    return '、'.join(x['label'] + ' · ' + x['answer'] for x in json.loads(task['response'] or '[]'))


def recent_submissions(c, eid):
    """首页按提交取最近两次。历史任务不一定有回执，同一次提交的档案不重复计入。"""
    records = rows(c, """SELECT k.id AS task,k.kind,k.title,k.submitted AS at,k.response,
                           b.id AS todo,CASE WHEN k.kind IN ('article','instruction','report')
                               THEN b.summary END AS excerpt
                    FROM task k JOIN enrollment e ON e.id=k.eid
                    LEFT JOIN todo b ON b.eid=e.id AND b.member=e.member AND b.task=k.id AND b.kind='submission'
                    WHERE k.eid=? AND k.submitted IS NOT NULL
                    UNION ALL
                    SELECT NULL,'handoff',b.title,h.created,NULL,b.id,h.question
                    FROM handoff h JOIN enrollment e ON e.id=h.eid AND e.member=h.member
                    JOIN todo b ON b.eid=h.eid AND b.member=h.member AND b.handoff=h.id AND b.kind='handoff'
                    WHERE h.eid=?
                    ORDER BY at DESC,todo DESC,task DESC LIMIT 2""", eid, eid)
    for record in records:
        record['summary'] = record.pop('excerpt') or answer_text(record)
        del record['response']
    return records


def case_timeline(s, d):
    """个案中的旅程按需读取，只查本次入组，包括已结案的历史。"""
    s.medical()
    e = s.enrollment(d.get('eid'), False)
    return timeline(s, e['member'], only=e['id'])


def timeline(s, mid, *, only=None):
    """只在医生主动打开患者详情时跨入组。按发生时间排列，缺失时明确回退到登记时间。"""
    s.medical()
    s.member(mid)
    c = s.db
    events = []
    for e in rows(c, """SELECT e.id AS eid,e.started,e.ended,e.state,e.ver,v.title AS program FROM enrollment e
                  JOIN version v ON v.ref=e.program AND v.ver=e.ver
                  WHERE e.member=? AND (? IS NULL OR e.id=?)""", mid, only, only):
        eid = e['eid']

        def add(kind, content, registered, category, *, occurred=None, **fields):
            events.append(dict(eid=eid, program=e['program'], started=e['started'], kind=kind,
                               content=content, category=category, registered=registered, occurred=occurred,
                               at=occurred or registered, **fields))

        add('入组', f"{e['program']} · 方案 v{e['ver']}", e['started'], '流程事件', occurred=e['started'])
        for t in rows(c, f"""SELECT k.*,t.id AS todo,{workload.STATE} AS receipt_state FROM task k
            LEFT JOIN todo t ON t.task=k.id AND t.eid=k.eid AND t.member=? AND t.kind='submission'
            {workload.LAST_CONTACT} WHERE k.eid=? ORDER BY k.id""", mid, eid):
            if t['created']:
                add('发起随访', t['title'], t['created'], '流程事件', occurred=t['created'], task=t['id'], todo=t['todo'])
            if t['submitted']:
                answer = answer_text(t)
                label = t['title'] + ('　' + answer if answer else '')
                add('随访提交', label, t['submitted'], '患者自述' if t['kind'] in ('survey', 'scale') else '流程事件',
                    occurred=t['submitted'], receipt_state=t['receipt_state'], task=t['id'], todo=t['todo'])
        for h in issues_for_timeline(c, eid, mid):
            add('患者转交', h['question'], h['created'], '患者自述', occurred=h['occurred'],
                todo=h['todo'], receipt_state=h['receipt_state'], summary=h['summary'])
        for r in extraction.listed(c, eid):
            category = 'AI 提取待核对' if r['method'].startswith('AI') else '原话匹配待核对'
            add('监测候选', r['quote'], r['created'], category,
                todo=r['todo'], author=r['method'], status=r['decision'] or category)
        for doc in course.documents(c, eid):
            if doc['kind'] not in ('随访记录', '报告', '随访阶段'):
                continue
            category = doc['category'] or ('原始资料' if doc['kind'] == '报告' else '旧记录待核对')
            add(doc['kind'], doc['headline'] if doc['file'] else doc['content'], doc['created'], category,
                occurred=doc['occurred'], author=doc['author'], version=doc['version'], basis=doc['basis'],
                document=doc['id'], source_document=doc['source_document'], superseded=doc['superseded'],
                todo=doc['todo'], file=doc['file'], status='未解析' if doc['file'] else category)
        for r in course.series(c, eid, all_versions=True):
            content = r['label'] + '　' + ((r['value'] + ' ' + r['unit']) if r['value'] is not None else '未测 · ' + r['missing'])
            add('监测记录', content, r['created'], r['category'], occurred=r['observed'], document=r['document'],
                version=r['version'], author=r['author'], basis=r['basis'], superseded=r['superseded'], todo=r['todo'])
        # 回执状态属于那次提交。后续安排只沿保存时的计划编号查状态。
        plans = {p['id']: p for p in rows(c, """SELECT p.*,u.actor,u.draft FROM followup_plan p
                 LEFT JOIN assist_use u ON u.plan=p.id AND u.action IS NULL
                 WHERE p.eid=? AND p.member=?""", eid, mid)}
        for a in rows(c, """SELECT a.* FROM todo_action a JOIN todo b
                      ON b.id=a.todo AND b.eid=a.eid WHERE a.eid=? AND b.member=? ORDER BY a.id""", eid, mid):
            meta = json.loads(a['meta'] or '{}')
            plan = plans.get(meta.get('plan'))
            date = meta.get('due') or meta.get('next_due')
            content = (date + '　' if date else '') + a['content']
            add(ACTION[a['kind']], content, a['created'], '流程事件',
                occurred=meta.get('contacted_at') or a['created'], status=plan and plan['state'],
                author=meta.get('doctor'), todo=a['todo'], visible_to_patient=a['visible_to_patient'])
        for plan in plans.values():
            if not plan['draft']:
                continue
            add('安排下次随访', plan['due'] + '　' + plan['content'], plan['created'], '流程事件',
                occurred=plan['created'], author=plan['actor'], draft=plan['draft'], status=plan['state'])
        if e['state'] != '在管':
            add('结案', e['state'], e['ended'], '流程事件', occurred=e['ended'], status=e['state'])
    return sorted(reversed(events), key=lambda x: (x['at'] or '', x['registered'] or ''), reverse=True)


def issues_for_timeline(c, eid, member):
    return rows(c, f"""SELECT h.*,t.id AS todo,{workload.STATE} AS receipt_state FROM handoff h
           JOIN todo t ON t.handoff=h.id AND t.eid=h.eid AND t.member=h.member AND t.kind='handoff'
           {workload.LAST_CONTACT}
           WHERE h.eid=? AND h.member=? ORDER BY h.id""", eid, member)
