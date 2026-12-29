import json
import re
import secrets
import files
import knowledge

from care import decode_file, grade
from catalog import j, index_text, one, rows, scalar
from core import choice, found, hydrate, integer, number, objects, require, stamp, text


def asset(s, ref, kind=None):
    s.medical()
    item = found(one(s.db, 'SELECT * FROM asset WHERE ref=?', text(ref, '资料编号', 60)), '资料')
    require(not kind or item['kind'] == kind, '资料类型不匹配')
    return hydrate(item, 'meta')


def listing(s, d):
    s.medical()
    q = text(d.get('q', ''), '搜索', 200, True).lower()
    items = rows(s.db, """SELECT a.*,f.head,f.disabled,f.revision,
                  (SELECT size FROM kb_version WHERE ref=a.ref AND version=a.current AND engine='既有页区') AS legacy_size,
                  v.state AS parse_state,v.error AS parse_error,
                  v.filename AS latest_filename,v.title AS latest_title,EXISTS(SELECT 1 FROM article_draft d WHERE d.ref=a.ref) AS draft
                  FROM asset a LEFT JOIN kb_file f ON f.ref=a.ref
                  LEFT JOIN kb_version v ON v.ref=f.ref AND v.version=f.head
                  WHERE instr(lower(a.title||a.category||a.summary||coalesce(v.filename,'')),?)
                  OR EXISTS(SELECT 1 FROM page p WHERE p.ref=a.ref AND instr(lower(p.body),?))
                  OR EXISTS(SELECT 1 FROM edition e WHERE e.ref=a.ref AND e.ver=a.current AND instr(lower(e.content),?))
                  ORDER BY a.rowid""", q, q, q)
    for row in items:
        size = row.pop('legacy_size')
        hydrate(row, 'meta')
        files.show_legacy_size(row, size)
    return items


def detail(s, d):
    a = asset(s, d.get('ref'))
    c = s.db
    ref = a['ref']
    if a['kind'] == 'literature':
        return files.describe(s, a, d)
    else:
        a['versions'] = [hydrate(e, 'info') for e in rows(c, 'SELECT * FROM edition WHERE ref=? ORDER BY ver DESC', ref)]
        draft = scalar(c, 'SELECT body FROM article_draft WHERE ref=?', ref)
        a['draft'] = json.loads(draft) if draft else None
    return a


get_original = files.get_original
supplement = files.supplement


def upload(s, d):
    s.medical()
    name, _, data = decode_file(d, files.TYPES)
    return files.import_file(s, d, name, data)


def scale_data(d):
    questions, keys = [], set()
    for i, q in enumerate(objects(d.get('questions'), '题目'), 1):
        key = 'q' + str(i)
        keys.add(key)
        opts = [{'label': text(v.get('label'), '选项', 220), 'score': number(v.get('score'), '分值')}
                for v in objects(q.get('options'), '选项')]
        require(len(opts) >= 2 and len(opts) == len(set(x['label'] for x in opts)), '每题至少两个不同选项')
        questions.append({'key': key, 'label': text(q.get('label'), '题目', 700), 'options': opts})
    bounds, alerts = [], []
    for b in objects(d.get('bounds', []), '分级', True):
        require(isinstance(b.get('include', False), bool), '分级上界选项无效')
        lo, hi = number(b.get('lo')), number(b.get('hi'))
        require(lo < hi or (lo == hi and b.get('include')), '请检查分级区间')
        bounds.append([text(b.get('label'), '分级名称', 100), lo, hi, bool(b.get('include'))])
    for key in objects(d.get('alerts', []), '提醒', True):
        choice(key.get('key'), keys, '提醒的题号')
        alerts.append([key['key'], number(key.get('score')), text(key.get('message'), '提醒内容', 500)])
    dim = text(d.get('dimension', '总分'), '计分维度', 100)
    rule = [dim, ' + '.join(q['key'] for q in questions)]
    for name, lo, hi, incl in bounds:
        rule.append(f'{name} [{lo:g}, {hi:g}' + (']' if incl else ')'))
    for key, score, msg in alerts:
        rule.append(f'题 {key} >= {score:g} → {msg}')
    return {'dimension': dim, 'questions': questions, 'bounds': bounds, 'alerts': alerts, 'rule': '\n'.join(rule)}

def save_asset(s, d):
    s.medical()
    c = s.db
    kind = choice(d.get('kind'), ('scale', 'article'), '类型')
    title = text(d.get('title'), '标题', 220)
    category = text(d.get('category'), '量表代码或文章分类', 100)
    ref = text(d.get('ref', ''), '资料编号', 60, True)
    creating = not ref
    cur = 0
    if ref:
        current = asset(s, ref, kind)
        cur = current['current']
        require(cur == integer(d.get('current'), 0), '已有更新，请重新打开', 409)
    else:
        ref = ('A' if kind == 'article' else 'S') + secrets.token_hex(6)
    now = stamp()[:16]
    if kind == 'scale':
        require(not scalar(c, "SELECT 1 FROM asset WHERE kind='scale' AND lower(category)=lower(?) AND ref<>?",
                           category, ref), '量表代码已存在')
        info = scale_data(d)
        summary = info['dimension']
        state = '启用'
        meta = {'count': len(info['questions'])}
        body = info['rule']
    else:
        require(isinstance(d.get('publish', False), bool), '请明确保存草稿或发布')
        summary = text(d.get('summary', ''), '摘要', 2000, True)
        body = text(d.get('body'), '正文', 200000)
        info = {'summary': summary, 'category': category}
        if cur:
            previous = one(c, 'SELECT content,info FROM edition WHERE ref=? AND ver=?', ref, cur)
            if previous['content'].strip() == body:
                info = {**json.loads(previous['info']), **info}
        meta = {}
        state = '已发布'
    if creating:
        c.execute("INSERT INTO asset VALUES(?,?,?,'草稿',0,?,?,?,'{}','')", (ref, kind, title, category, summary, now))
    if kind == 'article' and not d.get('publish', False):
        draft = {'title': title, 'body': body, 'category': category, 'summary': summary, 'saved': now}
        c.execute('INSERT OR REPLACE INTO article_draft VALUES(?,?)', (ref, j(draft)))
        if not cur:
            c.execute('UPDATE asset SET title=?,summary=?,category=?,changed=? WHERE ref=?', (title, summary, category, now, ref))
        return {'ref': ref, 'state': '草稿'}
    c.execute('DELETE FROM article_draft WHERE ref=?', (ref,))
    if cur and kind == 'article':
        knowledge.invalidate(c, ref)
    c.execute('UPDATE asset SET title=?,state=?,current=?,category=?,summary=?,changed=?,meta=? WHERE ref=?',
              (title, state, cur+1, category, summary, now, j(meta), ref))
    c.execute('INSERT INTO edition VALUES(?,?,?,?,?,?,?)', (ref, cur+1, title, state, now, body, j(info)))
    c.execute('DELETE FROM chunks WHERE ref=?', (ref,))
    index_text(c, kind, ref, cur+1, title, '1', body)
    return {'ref': ref, 'state': state, 'current': cur+1}


def set_state(s, d):
    a = asset(s, d.get('ref'))
    action = d.get('action')
    ref, c = a['ref'], s.db
    if a['kind'] == 'literature':
        return files.change(s, d)
    state_map = {'article': {'archive': '已归档', 'restore': '已发布'}, 'scale': {'disable': '停用', 'enable': '启用'}}
    choice(action, state_map[a['kind']], '操作')
    require(a['current'], '操作不可用')
    state = state_map[a['kind']][action]
    if state == '已归档':
        knowledge.invalidate(c, ref)
    c.execute('UPDATE asset SET state=? WHERE ref=?', (state, ref))
    c.execute('DELETE FROM chunks WHERE ref=?', (ref,))
    if state in ('启用', '已发布'):
        body = scalar(c, 'SELECT content FROM edition WHERE ref=? AND ver=?', ref, a['current'])
        index_text(c, a['kind'], ref, a['current'], a['title'], '1', body)
    return {'ref': ref, 'state': state}


def trial(s, d):
    a = asset(s, d.get('ref'), 'scale')
    info = scalar(s.db, 'SELECT info FROM edition WHERE ref=? AND ver=?', a['ref'], a['current'])
    return grade(json.loads(info), d.get('answers'), True)[1]
