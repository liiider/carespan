import json
import re
import secrets
import shutil
import subprocess
import knowledge

from care import decode_file, grade
from catalog import ROOT, j, index_text, one, rows, scalar
from core import choice, found, hydrate, integer, number, objects, require, stamp, text


def asset(s, ref, kind=None):
    s.medical()
    item = found(one(s.db, 'SELECT * FROM asset WHERE ref=?', text(ref, '资料编号', 60)), '资料')
    require(not kind or item['kind'] == kind, '资料类型不匹配')
    return hydrate(item, 'meta')


def listing(s, d):
    s.medical()
    q = text(d.get('q', ''), '搜索', 200, True).lower()
    items = rows(s.db, """SELECT a.*,EXISTS(SELECT 1 FROM article_draft d WHERE d.ref=a.ref) AS draft
                  FROM asset a WHERE instr(lower(a.title||a.category||a.summary),?)
                  OR EXISTS(SELECT 1 FROM page p WHERE p.ref=a.ref AND instr(lower(p.body),?))
                  OR EXISTS(SELECT 1 FROM edition e WHERE e.ref=a.ref AND e.ver=a.current AND instr(lower(e.content),?))
                  ORDER BY a.rowid""", q, q, q)
    return [hydrate(r, 'meta') for r in items]


def detail(s, d):
    a = asset(s, d.get('ref'))
    c = s.db
    ref = a['ref']
    if a['kind'] == 'literature':
        q = text(d.get('q', ''), '搜索', 200, True).lower()
        a['matches'] = [r['page'] for r in rows(c,
            'SELECT page FROM page WHERE ref=? AND instr(lower(body),?) ORDER BY page', ref, q)] if q else []
        if a['state'] == '已就绪':
            index = d.get('page') or (a['matches'] or [1])[0]
            a['page'] = found(one(c, 'SELECT * FROM page WHERE ref=? AND page=?', ref, integer(index)), '页区')
        a['uploaded'] = bool(scalar(c, 'SELECT 1 FROM uploaded_library WHERE ref=?', ref))
    else:
        a['versions'] = [hydrate(e, 'info') for e in rows(c, 'SELECT * FROM edition WHERE ref=? ORDER BY ver DESC', ref)]
        draft = scalar(c, 'SELECT body FROM article_draft WHERE ref=?', ref)
        a['draft'] = json.loads(draft) if draft else None
    return a


def get_original(s, d):
    a = asset(s, d.get('ref'), 'literature')
    require(a['filename'], '此文献没有可下载的原文件', 404)
    blob = scalar(s.db, 'SELECT content FROM uploaded_library WHERE ref=?', a['ref'])
    if blob is not None:
        return a['filename'], blob
    require(bool(re.fullmatch(r'L[0-9]{2}\.pdf', a['filename'])), '未找到该文件', 404)
    path = ROOT / 'files' / a['filename']
    require(path.is_file(), '请核对本机原件目录', 404)
    return a['title'] + '.pdf', path


def decode_pages(name, data):
    if name.lower().endswith('.txt'):
        try:
            return [data.decode('utf-8-sig').strip()]
        except UnicodeError:
            return []
    if not shutil.which('pdftotext') or not shutil.which('pdfinfo'):
        return []
    try:
        info = subprocess.run(['pdfinfo', '-'], input=data, capture_output=True, check=True, timeout=15)
        if not re.search(rb'Encrypted:\s+no\b', info.stdout) and b'copy:yes' not in info.stdout:
            return []
        result = subprocess.run(['pdftotext', '-layout', '-enc', 'UTF-8', '-', '-'],
                                input=data, capture_output=True, check=True, timeout=50)
        pieces = result.stdout.decode('utf-8').split('\f')
        return [p.strip() for p in (pieces[:-1] if pieces[-1] == '' else pieces)]
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return []


def parse_upload(c, ref, title, name, data):
    pages = decode_pages(name, data)
    chars = sum(map(len, pages))
    state = '已就绪' if chars else '解析失败'
    size = len(data) / 1024
    meta = {'size': f'{size / 1024:.1f} MB' if size >= 1024 else f'{size:.0f} KB',
            'chars': chars, 'count': len(pages) if chars else 0, 'empty': sum(not p for p in pages)}
    c.execute('UPDATE asset SET state=?,meta=? WHERE ref=?', (state, j(meta), ref))
    c.execute('DELETE FROM page WHERE ref=?', (ref,))
    c.execute("DELETE FROM chunks WHERE kind='literature' AND ref=?", (ref,))
    if chars:
        for i, part in enumerate(pages, 1):
            c.execute('INSERT INTO page VALUES(?,?,?)', (ref, i, part))
            index_text(c, 'literature', ref, 1, title, str(i), part)
    return {'ref': ref, 'state': state}


def upload(s, d):
    s.medical()
    name, ext, data = decode_file(d, ['.pdf', '.txt'])
    title = text(d.get('title') or name.rsplit('.', 1)[0], '标题', 240)
    ref = 'L' + secrets.token_hex(6)
    s.db.execute("INSERT INTO asset VALUES(?,'literature',?,'解析中',1,?,'',?,'{}',?)",
                 (ref, title, ext[1:].upper(), stamp()[:16], name))
    s.db.execute('INSERT INTO uploaded_library VALUES(?,?)', (ref, data))
    return parse_upload(s.db, ref, title, name, data)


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
        if action == 'delete':
            require(not scalar(c, 'SELECT 1 FROM knowledge_version WHERE origin_ref=?', ref),
                    '已有知识版本引用此原件，需保留原件供追溯。可停用对应条目。', 409)
            c.execute('DELETE FROM chunks WHERE ref=?', (ref,))
            c.execute('DELETE FROM asset WHERE ref=?', (ref,))
            return {'deleted': ref}
        require(action == 'retry', '操作无效')
        data = scalar(c, 'SELECT content FROM uploaded_library WHERE ref=?', ref)
        require(data, '此文献缺少可重新解析的文件。可上传授权的本地文件单独解析。')
        knowledge.invalidate(c, ref)
        return parse_upload(c, ref, a['title'], a['filename'], data)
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
