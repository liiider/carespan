"""医生知识文件。asset/page 是当前版投影，kb_version/kb_page 保留每份原文和使用时的版本。"""
import hashlib
import json
from pathlib import Path
import re
import secrets
import unicodedata
import zlib

from catalog import ROOT, checksum, index_text, j, one, rows, scalar
from core import DOCTOR, choice, confirmed_write, found, integer, require, stamp, text
import knowledge

TYPES = ('.md', '.txt', '.pdf', '.docx', '.pptx')
MAX_PAGES = 800
MAX_CHARS = 3_000_000
STATUS = {'可查阅': '已就绪', '失败': '解析失败'}
META = 'ref,version,title,filename,sha256,author,created,engine,state,error,missing,supplements,size'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def history(c, ref, version, action, detail=''):
    c.execute('INSERT INTO kb_change(ref,version,actor,action,created,detail) VALUES(?,?,?,?,?,?)',
              (ref, version, knowledge.actor(c), action, stamp(), detail))


def import_legacy(c):
    """仅建立既有页区及原件的版本关系。原编号、审批、旧检索和旧稿保持不变。"""
    for a in rows(c, """SELECT a.* FROM asset a LEFT JOIN kb_file f ON f.ref=a.ref
                        WHERE a.kind='literature' AND f.ref IS NULL"""):
        ref, ver = a['ref'], a['current'] or 1
        meta = json.loads(a['meta'] or '{}')
        raw = scalar(c, 'SELECT content FROM uploaded_library WHERE ref=?', ref)
        length = len(raw) if raw is not None else meta.get('bytes', 0)
        hash_value = sha(raw) if raw is not None else meta.get('sha256', '')
        pages = dict(c.execute('SELECT page,length(trim(body)) FROM page WHERE ref=?', (ref,)))
        count = max(meta.get('count') or 0, max(pages, default=0))
        missing = [n for n in range(1, count+1) if not pages.get(n)]
        valid = a['state'] == '已就绪' and any(pages.values())
        status = ('部分可读' if missing else '可查阅') if valid else '失败'
        c.execute('INSERT INTO kb_file(ref,owner,head) VALUES(?,?,?)', (ref, DOCTOR, ver))
        c.execute("""INSERT INTO kb_version(ref,version,title,filename,sha256,author,created,engine,
                     state,missing,error,size) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (ref, ver, a['title'], a['filename'] or '', hash_value or '', '历史导入', a['changed'] or '',
                   '既有页区', status, j(missing), '' if valid else '旧版未取得正文，请核对原件。', length or 0))
        c.execute('INSERT INTO kb_page SELECT ref,?,page,body FROM page WHERE ref=?', (ver, ref))
        # 不以当前日期冒充历史导入日期
        c.execute('INSERT INTO kb_change(ref,version,actor,action,created) VALUES(?,?,?,?,?)',
                  (ref, ver, '历史导入', '关联旧版', a['changed'] or ''))


def file_info(c, ref):
    return found(one(c, """SELECT f.*,a.current,a.state,a.title,a.filename FROM kb_file f
        JOIN asset a ON a.ref=f.ref WHERE f.ref=? AND f.owner=?""", text(ref, '文件编号', 60), DOCTOR), '文件')


def version_info(c, ref, ver):
    return found(one(c, f'SELECT {META} FROM kb_version WHERE ref=? AND version=?', ref, integer(ver)), '文件版本')


def original(c, v):
    key = v['ref'], v['version']
    blob = scalar(c, 'SELECT original FROM kb_version WHERE ref=? AND version=?', *key)
    if blob is None:
        blob = scalar(c, 'SELECT content FROM uploaded_library WHERE ref=?', v['ref'])
        if blob is None:
            require(re.fullmatch(r'L[0-9]{2}\.pdf', v['filename']), '未提供原文件', 404)
            path = ROOT / 'files' / v['filename']
            require(path.is_file() and not path.is_symlink(), '请核对本机原件目录', 404)
            require(not v['sha256'] or checksum(path) == v['sha256'], '原件校验失败，请核对历史版本', 409)
            return v['title'] + '.pdf', path
    require(blob is not None and v['sha256'] == sha(blob), '原件校验失败', 409)
    return v['filename'], blob


def get_original(s, d):
    s.medical()
    f = file_info(s.db, d.get('ref'))
    return original(s.db, version_info(s.db, f['ref'], d.get('version', f['current'] or f['head'])))


def version_pages(c, ref, ver):
    return rows(c, 'SELECT page,body FROM kb_page WHERE ref=? AND version=? ORDER BY page', ref, ver)


HEADING = re.compile(r'^\s*(?:(#{1,6})[ \t]+(.{1,180})|(第[零〇一二三四五六七八九十百两0-9]{1,7}[章节部分篇].{0,130}))\s*$')


def sections(pages):
    """按完整标题段分组，不把表、脚注切成固定长度。页区与段落号独立保留。"""
    result = []
    path = []
    for page in pages:
        blocks, content, fence = [], [], None
        start, offset, position = 1, 0, 0

        def flush():
            body = '\n'.join(content).strip()
            if body:
                result.append(dict(id=len(result)+1, page=page['page'], path=' / '.join(x[1] for x in path),
                                   paragraph=start, offset=offset, body=body))
            content.clear()

        for original_line in page['body'].splitlines(keepends=True):
            line = original_line.rstrip('\r\n')
            if line.lstrip().startswith(('~~~', chr(96)*3)):
                mark = line.lstrip()[:3]
                fence = None if mark == fence else fence or mark
            h = HEADING.match(line) if not fence else None
            if h:
                flush()
                level = len(h[1]) if h[1] else (2 if '节' in h[3] else 1)
                path = [x for x in path if x[0] < level] + [(level, (h[2] or h[3]).strip())]
                start = len(blocks)+1
                offset = position
            if line.strip() and (not content or not content[-1].strip()):
                blocks.append(line)
            content.append(line)
            position += len(original_line.encode('utf-16-le')) // 2
        flush()
    return result


def describe(s, a, d):
    s.medical()
    c, ref = s.db, a['ref']
    f = file_info(c, ref)
    ver = integer(d.get('version', f['current'] or f['head']))
    v = version_info(c, ref, ver)
    values = version_pages(c, ref, ver)
    outline = [{k: x[k] for k in ('page', 'path', 'id', 'paragraph', 'offset')} for x in sections(values)]
    q = text(d.get('q', ''), '搜索', 200, True).casefold()
    matches = [p['page'] for p in values if q and q in p['body'].casefold()]
    versions = rows(c, f'SELECT {META} FROM kb_version WHERE ref=? ORDER BY version DESC', ref)
    for r in versions:
        r['missing'] = json.loads(r['missing'])
        r['job'] = one(c, """SELECT queued,started,finished,error FROM kb_job
                              WHERE ref=? AND version=?""", ref, r['version'])
    deps = rows(c, """SELECT v.item,v.version,v.title,v.origin,k.active=v.version AS active
            FROM knowledge_version v JOIN knowledge_item k ON v.item=k.id
            WHERE v.origin_ref=? AND k.owner=? ORDER BY v.item,v.version DESC""", ref, DOCTOR)
    for dep in deps:
        dep['origin_version'] = json.loads(dep.pop('origin'))['version']
    if v['engine'] != '既有页区' or ver != f['current']:
        a['meta'] = metadata(v, values)
    else:
        show_legacy_size(a, v['size'])
    a.update(version=ver, versions=versions, title=v['title'], filename=v['filename'],
             category=Path(v['filename']).suffix[1:].upper() or a['category'],
             head=f['head'], revision=f['revision'], disabled=bool(f['disabled']),
             matches=matches, engine=v['engine'], sha256=v['sha256'], supplements=v['supplements'],
             error=v['error'], missing=json.loads(v['missing']), parse_state=v['state'],
             outline=outline, dependencies=deps, uploaded=bool(v['filename']) and
             (v['engine'] != '既有页区' or bool(scalar(c, 'SELECT 1 FROM uploaded_library WHERE ref=?', ref))))
    if values:
        index = integer(d.get('page') or (matches or [values[0]['page']])[0])
        a['page'] = found(next((p for p in values if p['page'] == index), None), '页区')
    return a


def show_legacy_size(asset, size):
    # 旧版把不足半 KB 的原件标为 0 KB。只纠正展示，保留当时的元数据。
    if size and size < 1024:
        asset['meta']['size'] = f'{size} B'


def metadata(v, pages):
    size = v['size'] / 1024
    return dict(size=f'{size / 1024:.1f} MB' if size >= 1024 else f'{size:.0f} KB' if size >= 1 else f"{v['size']} B",
                chars=sum(len(x['body']) for x in pages), count=len(pages), empty=len(json.loads(v['missing'])))


def project(c, f, v):
    """只在完整解析以后原子切换当前投影。失败、部分可读不顶替已有可用版。"""
    ref, ver = v['ref'], v['version']
    if f['head'] != ver:
        return
    old = version_info(c, ref, f['current']) if f['current'] else None
    if old and old['version'] != ver and old['state'] in ('可查阅', '部分可读') and v['state'] != '可查阅':
        return
    if old and old['version'] != ver:
        knowledge.invalidate(c, ref)
    pages = version_pages(c, ref, ver)
    state = '已停用' if f['disabled'] else STATUS.get(v['state'], v['state'])
    c.execute('UPDATE asset SET title=?,state=?,current=?,filename=?,category=?,changed=?,meta=? WHERE ref=?',
              (v['title'], state, ver, v['filename'], Path(v['filename']).suffix[1:].upper(), stamp()[:16],
               j(metadata(v, pages)), ref))
    c.execute('DELETE FROM page WHERE ref=?', (ref,))
    c.execute('INSERT INTO page SELECT ref,page,body FROM kb_page WHERE ref=? AND version=?', (ref, ver))
    c.execute("DELETE FROM chunks WHERE ref=? AND kind='literature'", (ref,))
    if state in ('已就绪', '部分可读'):
        for p in pages:
            index_text(c, 'literature', ref, ver, v['title'], str(p['page']), p['body'])
    c.execute('UPDATE kb_file SET revision=revision+1 WHERE ref=?', (ref,))
    if state == '已就绪':
        import wiki
        wiki.refresh(c, ref, ver)


def finish(c, ref, ver, pages, engine, *, error='', structure=None, uncertain=()):
    """主服务校验解析结果。解析失败也保存原件与原因，不承认空正文。"""
    f = file_info(c, ref)
    v = version_info(c, ref, ver)
    require(isinstance(pages, list) and len(pages) <= MAX_PAGES and
            all(isinstance(x, str) and '\0' not in x for x in pages)
            and sum(map(len, pages)) <= MAX_CHARS, '解析结果超出限制，请分册导入。')
    empty = {n for n, value in enumerate(pages, 1) if not value.strip()}
    missing = sorted(empty | set(uncertain))
    if not pages or len(empty) == len(pages):
        state = '失败'
        error = error or '未取得可用正文。请检查扫描件、空白页或人工补录。'
    elif missing or error:
        state = '部分可读'
        error = error or '存在空白页或无法可靠提取的内容，请核实原件。'
    else:
        state = '可查阅'
    if v['state'] in ('部分可读', '可查阅'):
        # 主动重解析不改写当时的引用。结果变化时另建派生版。
        current = [p['body'] for p in version_pages(c, ref, ver)]
        if state == '失败' or (state != '可查阅' and v['state'] == '可查阅'):
            history(c, ref, ver, '重新解析未采用', error)
            return dict(ref=ref, version=ver, state=f['state'], error=error)
        if current == pages and state == v['state'] and missing == json.loads(v['missing']):
            if f['current'] == ver:
                knowledge.invalidate(c, ref)
                c.execute('UPDATE kb_file SET revision=revision+1 WHERE ref=?', (ref,))
            history(c, ref, ver, '重新解析一致')
            return dict(ref=ref, version=ver, state=f['state'])
        require(f['head'] == ver, '已有更新，请重新核对', 409)
        name, raw = original(c, v)
        require(isinstance(raw, bytes), '请使用独立的上传文件')
        ver = append(c, ref, v['title'], name, raw, f['head'])
        f = file_info(c, ref)
    encoded = zlib.compress(j(structure).encode()) if structure else None
    c.execute("""UPDATE kb_version SET engine=?,state=?,error=?,missing=?,structure=?
                 WHERE ref=? AND version=?""", (engine, state, error, j(missing), encoded, ref, ver))
    c.execute('DELETE FROM kb_page WHERE ref=? AND version=?', (ref, ver))
    if state != '失败':
        c.executemany('INSERT INTO kb_page VALUES(?,?,?,?)',
                      ((ref, ver, i, value) for i, value in enumerate(pages, 1)))
    project(c, f, version_info(c, ref, ver))
    history(c, ref, ver, state, error)
    return dict(ref=ref, version=ver, state=STATUS.get(state, state))


def append(c, ref, title, name, data, head, supplements=None):
    ver = head+1
    if not head:
        c.execute("INSERT INTO asset VALUES(?,'literature',?,'排队中',0,?,'',?,'{}',?)",
                  (ref, title, Path(name).suffix[1:].upper(), stamp()[:16], name))
        c.execute('INSERT INTO kb_file(ref,owner,head) VALUES(?,?,?)', (ref, DOCTOR, ver))
    else:
        updated = c.execute('UPDATE kb_file SET head=?,revision=revision+1 WHERE ref=? AND head=?',
                            (ver, ref, head))
        require(updated.rowcount == 1, '文件已更新，请重新核对', 409)
    c.execute("""INSERT INTO kb_version(ref,version,title,filename,sha256,original,author,created,
                 state,supplements,size) VALUES(?,?,?,?,?,?,?,?,'排队中',?,?)""",
              (ref, ver, title, name, sha(data), data, knowledge.actor(c), stamp(), supplements, len(data)))
    history(c, ref, ver, '人工补录' if supplements else ('上传新版' if head else '导入'))
    return ver


def dispatch(c, ref, ver, name, raw, manual=False):
    ext = Path(name).suffix.lower()
    if ext in ('.md', '.txt'):
        engine = '人工补录' if manual else '本地 UTF-8'
        try:
            body = raw.decode('utf-8-sig')
        except UnicodeError:
            body = ''
        if '\0' in body or not body.strip():
            return finish(c, ref, ver, [], engine, error='未取得有效 UTF-8 正文，请检查编码或人工补录。')
        if len(body) > MAX_CHARS or body.count('\f') >= MAX_PAGES:
            return finish(c, ref, ver, [], engine, error='文本过长，请分册导入。')
        return finish(c, ref, ver, body.split('\f'), engine)
    c.execute('INSERT OR REPLACE INTO kb_job(ref,version,token,queued) VALUES(?,?,?,?)',
              (ref, ver, secrets.token_hex(16), stamp()))
    return dict(ref=ref, version=ver, state='排队中')


def import_file(s, d, name, raw):
    s.medical()
    c = s.db
    title = text(d.get('title') or Path(name).stem, '标题', 240)
    require(not re.search(r'[\x00-\x1f]', title), '标题不能包含控制字符')
    existing = one(c, """SELECT v.ref,v.version,v.state FROM kb_version v JOIN kb_file f ON v.ref=f.ref
                         WHERE f.owner=? AND v.sha256=? ORDER BY v.version DESC LIMIT 1""", DOCTOR, sha(raw))
    if existing:
        existing['state'] = STATUS.get(existing['state'], existing['state'])
        return dict(existing, duplicate=True)
    norm = lambda x: unicodedata.normalize('NFKC', x).strip().casefold()
    collisions = [r for r in rows(c, """SELECT f.ref,f.head,v.title,v.filename FROM kb_file f
                     JOIN kb_version v ON v.ref=f.ref AND v.version=f.head WHERE f.owner=?""", DOCTOR)
                  if norm(r['title']) == norm(title) or norm(r['filename']) == norm(name)]
    if d.get('replace'):
        f = file_info(c, d['replace'])
        head = integer(d.get('head'))
        require(head == f['head'] and not f['disabled'], '版本已更改或停用，请重新核对。', 409)
        ref = f['ref']
    elif collisions and d.get('separate') is not True:
        return {'collision': collisions}
    else:
        ref, head = 'L' + secrets.token_hex(8), 0
    ver = append(c, ref, title, name, raw, head)
    return dispatch(c, ref, ver, name, raw)


def supplement(s, d):
    def save():
        f = file_info(s.db, d.get('ref'))
        head = integer(d.get('head'))
        require(head == f['head'] and not f['disabled'], '资料已更新，请重开核对。', 409)
        v = version_info(s.db, f['ref'], head)
        require(v['state'] in ('失败', '部分可读'), '只可补录失败或部分可读的原件')
        data = text(d.get('body'), '完整补录正文', 200000).encode()
        name = '人工补录.md'
        ver = append(s.db, f['ref'], v['title'], name, data, head, head)
        return dispatch(s.db, f['ref'], ver, name, data, manual=True)
    return confirmed_write(s, 'file-supplement', d, save)


def change(s, d):
    s.medical()
    f = file_info(s.db, d.get('ref'))
    ref, c = f['ref'], s.db
    action = choice(d.get('action'), ('retry', 'disable', 'enable', 'delete'), '操作')
    require(integer(d.get('head', f['head'])) == f['head'] and
            integer(d.get('revision', f['revision'])) == f['revision'], '文件已更新，请重开核对。', 409)
    if action == 'delete':
        used = (scalar(c, 'SELECT 1 FROM knowledge_version WHERE origin_ref=?', ref) or
                scalar(c, 'SELECT 1 FROM wiki_action a JOIN wiki_entry w ON w.id=a.entry WHERE w.ref=?',ref) or
                scalar(c, 'SELECT 1 FROM wiki_entry w JOIN wiki_entry p ON p.id=w.previous WHERE p.ref=? AND w.ref!=p.ref',ref) or
                scalar(c, 'SELECT 1 FROM message WHERE instr(context,?)', ref) or
                scalar(c, 'SELECT 1 FROM assist_draft WHERE instr(sources,?) OR instr(basis,?)', ref, ref) or
                scalar(c, 'SELECT 1 FROM comparison WHERE instr(sources,?) OR instr(variants,?)', ref, ref))
        require(not used and f['head'] == 1, '已有版本或引用，请停用并保留历史原件。', 409)
        history(c, ref, f['head'], '删除未引用文件')
        c.execute('DELETE FROM chunks WHERE ref=?', (ref,))
        c.execute('DELETE FROM asset WHERE ref=?', (ref,))
        return {'deleted': ref}
    if action == 'retry':
        v = version_info(c, ref, f['head'])
        name, raw = original(c, v)
        require(isinstance(raw, bytes), '请重新上传获准文件')
        job = one(c, 'SELECT * FROM kb_job WHERE ref=? AND version=?', ref, v['version'])
        if job and not job['finished']:
            return dict(ref=ref, version=v['version'], state='解析中' if job['started'] else '排队中')
        history(c, ref, v['version'], '请求重试')
        if v['state'] == '失败':
            c.execute("UPDATE kb_version SET state='排队中',error='' WHERE ref=? AND version=?", (ref, v['version']))
        return dispatch(c, ref, v['version'], name, raw, bool(v['supplements']))
    disabled = action == 'disable'
    require(bool(f['disabled']) != disabled and f['current'], '文件状态已更新', 409)
    c.execute('UPDATE kb_file SET disabled=?,revision=revision+1 WHERE ref=?', (disabled, ref))
    c.execute('UPDATE wiki_entry SET revision=revision+1 WHERE ref=? AND version=?', (ref, f['current']))
    if disabled:
        knowledge.invalidate(c, ref)
        c.execute("UPDATE asset SET state='已停用' WHERE ref=?", (ref,))
        c.execute('DELETE FROM chunks WHERE ref=?', (ref,))
    else:
        current = version_info(c, ref, f['current'])
        project(c, dict(f, disabled=False, head=f['current']), current)
    history(c, ref, f['current'], '停用' if disabled else '恢复查阅')
    return dict(ref=ref, version=f['current'], disabled=disabled)
