"""起草、修订与放弃不改变公开内容。医生在独立事务中确认回复或安排。"""
import json

import draft_context as context
import inbox
import knowledge
from budgets import DRAFT, timed
from catalog import j, one, rows, scalar
from core import (choice, confirmed_write, date_string, day, found, integer, require, stamp, text)

STALE = '病程、安排或适用资料已变化，请重新起草并核对'
CHANGED = '这份草稿已有更新，请重新打开核对'


def scope(s, d):
    s.medical()
    eid = s.enrollment(d.get('eid'))['id']
    todo = integer(d['todo']) if d.get('todo') is not None else None
    if todo is not None:
        found(one(s.db, """SELECT b.id FROM todo b JOIN enrollment e ON e.id=b.eid AND e.member=b.member
                          WHERE b.eid=? AND b.id=?""", eid, todo), '待办')
    return eid, todo


def brief(s, d):
    eid, todo = scope(s, d)
    view = context.collect(s, eid, todo)
    return {k: view[k] for k in ('knowledge', 'skipped', 'conflict', 'sources', 'reading', 'file_gaps') if k in view}


def listing(s, d):
    s.medical()
    eid = s.enrollment(d.get('eid'), False)['id']
    todo = integer(d['todo']) if d.get('todo') is not None else None
    return rows(s.db, """SELECT a.id,a.todo,a.eid,a.created,a.summary,a.version,a.discarded,a.mode,
                 (SELECT count(*) FROM assist_use u WHERE u.draft=a.id) AS used FROM assist_draft a
                 WHERE a.eid=? AND a.owner=? AND (? IS NULL OR a.todo=?) ORDER BY a.id DESC""",
                eid, s.owner, todo, todo)


def read(s, d, active=False):
    s.medical()
    e = s.enrollment(d.get('eid'), active)
    r = found(one(s.db, """SELECT * FROM assist_draft WHERE id=? AND owner=? AND eid=?""",
                  integer(d.get('id')), s.owner, e['id']), '草稿')
    if active:
        require(not r['discarded'], '草稿已放弃', 409)
        require(integer(d.get('version')) == r['version'], CHANGED, 409)
    return r


def snapshot(s, r):
    return context.collect(s, r['eid'], r['todo'], r['question'])


def detail(s, d):
    r = read(s, d)
    c = s.db
    result = {k: r[k] for k in ('id', 'eid', 'todo', 'version', 'created', 'mode', 'model',
                                 'question', 'summary', 'discarded')}
    for key in ('metrics', 'facts', 'sources'):
        result[key] = json.loads(r[key])
    result.update(json.loads(r['basis']))
    result['versions'] = rows(c, 'SELECT * FROM assist_edit WHERE draft=? ORDER BY version DESC', r['id'])
    result['uses'] = rows(c, 'SELECT * FROM assist_use WHERE draft=? ORDER BY created', r['id'])
    result['reused'] = rows(c, 'SELECT * FROM reuse_event WHERE draft=? ORDER BY id', r['id'])
    result.update({k: result['versions'][0][k] for k in ('reply', 'plan', 'due')})
    ended = s.enrollment(r['eid'], False)['state'] != '在管'
    result['stale'] = bool(ended or r['discarded'] or snapshot(s, r)['hash'] != r['current_hash'])
    return result


@timed(DRAFT)
def create(s, d, cfg):
    """由服务按请求编号串行化。推理期间不持有事务。"""
    s.medical()
    require(d.get('confirmed') is True, '请确认起草')
    key = text(d.get('request_id'), '请求编号', 80)
    question = text(d.get('question', ''), '起草要求', 1000, True)
    fingerprint = context.digest(d)
    c = s.db
    with c:
        c.execute('BEGIN')
        eid, todo = scope(s, d)
        existing = one(c, 'SELECT id,eid,request_hash FROM assist_draft WHERE owner=? AND request=?', s.owner, key)
        if existing:
            require(fingerprint == existing['request_hash'], '请求内容不同，请重新起草', 409)
            return detail(s, existing)
        view = context.collect(s, eid, todo, question)
    result = context.generate(s, eid, view, cfg)
    with c:
        c.execute('BEGIN IMMEDIATE')
        require(context.collect(s, eid, todo, question)['hash'] == view['hash'], STALE, 409)
        now = stamp()
        basis = {k: view[k] for k in ('knowledge', 'skipped', 'conflict', 'reading', 'file_gaps') if k in view}
        rid = c.execute("""INSERT INTO assist_draft(owner,eid,todo,request,request_hash,created,question,mode,
                     model,metrics,summary,facts,sources,basis,initial_hash,current_hash)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (s.owner, eid, todo, key, fingerprint, now, question, result['mode'], result['model'],
                      j(result['metrics']), result['summary'], j(view['facts']), j(view['sources']), j(basis),
                      view['hash'], view['hash'])).lastrowid
        c.execute('INSERT INTO assist_edit VALUES(?,1,?,?,?,?,?)',
                  (rid, '按记录整理' if result['mode'] == 'records' else 'AI 草稿', result['reply'], result['plan'], '', now))
        c.executemany('INSERT INTO draft_reference VALUES(?,?,?)',
                      [(rid, x['ref'], x['version']) for x in view['knowledge']])
        return detail(s, {'id': rid, 'eid': eid})


def verify(s, d):
    r = read(s, d, True)
    require(r['current_hash'] == snapshot(s, r)['hash'], STALE, 409)
    return r


def current_edit(c, r):
    return one(c, 'SELECT * FROM assist_edit WHERE draft=? AND version=?', r['id'], r['version'])


def edit(s, d):
    def execute():
        r = verify(s, d)
        c, rid = s.db, r['id']
        old = current_edit(c, r)
        changed = dict(reply=text(d.get('reply', old['reply']), '患者回复', 4000),
                       plan=text(d.get('plan', old['plan']), '随访内容', 1000))
        due = d.get('due', old['due'])
        changed['due'] = date_string(due) if due else ''
        for used in rows(c, 'SELECT part FROM assist_use WHERE draft=?', rid):
            keys = ('reply',) if used['part'] == 'reply' else ('plan', 'due')
            require(all(changed[k] == old[k] for k in keys), '已确认内容不能在草稿中改写', 409)
        modified = any(changed[k] != old[k] for k in changed)
        if modified:
            c.execute('INSERT INTO assist_edit VALUES(?,?,?,?,?,?,?)',
                      (rid, r['version'] + 1, knowledge.actor(c), changed['reply'], changed['plan'], changed['due'], stamp()))
            c.execute('UPDATE assist_draft SET version=version+1 WHERE id=?', (rid,))
        return {'id': rid, 'version': r['version'] + int(modified)}
    confirm = confirmed_write(s, 'draft-edit', d, execute)
    return detail(s, dict(id=confirm['id'], eid=d['eid']))


def discard(s, d):
    def execute():
        r = read(s, d, True)
        s.db.execute('UPDATE assist_draft SET discarded=? WHERE id=?', (stamp(), r['id']))
        return {'id': r['id'], 'discarded': True}
    return confirmed_write(s, 'draft-discard', d, execute)


def apply(s, d):
    def execute():
        r = verify(s, d)
        c, rid, eid, todo, now = s.db, r['id'], r['eid'], r['todo'], stamp()
        e = s.enrollment(eid)
        part = choice(d.get('part'), ('reply', 'plan'), '确认内容')
        require(not scalar(c, 'SELECT 1 FROM assist_use WHERE draft=? AND part=?', rid, part), '已确认过这部分内容', 409)
        current = current_edit(c, r)
        require(type(d.get('visible_to_patient')) is bool, '请明确是否向患者公开')
        visible = part == 'plan' or d['visible_to_patient']
        action = plan = None
        if part == 'reply':
            require(todo, '没有关联回执，不能公开回复。可复制后手动与患者联系。', 409)
        else:
            require(d['visible_to_patient'], '请确认安排对患者可见')
            require(current['due'] and current['due'] >= day(), '请确认随访日期')
            require(not scalar(c, """SELECT 1 FROM followup_plan WHERE eid=? AND state='待发起'
                       AND due=? AND content=?""", eid, current['due'], current['plan']), '已有相同安排', 409)
        if todo:
            args = dict(id=todo, kind='public_reply' if part == 'reply' else 'schedule_next',
                        content=current[part], visible_to_patient=visible, due=current['due'])
            saved = inbox.act(s, args, draft=(rid, current['version']))
            action = saved['actions'][0]['id']
            plan = saved['actions'][0]['meta'].get('plan')
        else:
            plan = c.execute("""INSERT INTO followup_plan(eid,member,due,content,state,created,updated)
                VALUES(?,?,?,?,'待发起',?,?)""", (eid, e['member'], current['due'], current['plan'], now, now)).lastrowid
            inbox.sync_plan(c, eid)
        c.execute('INSERT INTO assist_use VALUES(?,?,?,?,?,?,?,?)',
                  (rid, current['version'], part, action, plan, visible, now, knowledge.actor(c)))
        # 回复不改变适用条件，可继续确认安排。先保存安排可能改变知识适用性或个人日期。
        # 这种情况下未发布的回复须重新取材。
        if part == 'reply' or scalar(c, 'SELECT count(*) FROM assist_use WHERE draft=?', rid) == 2:
            c.execute('UPDATE assist_draft SET current_hash=? WHERE id=?', (snapshot(s, r)['hash'], rid))
        return dict(id=rid, version=current['version'], part=part, action=action, plan=plan, visible=visible)
    return confirmed_write(s, 'draft-apply', d, execute)
