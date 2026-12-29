import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATHS_FILE = HERE / '.carespan.local.json'
PATHS = json.loads(PATHS_FILE.read_text(encoding='utf-8')) if PATHS_FILE.is_file() else {}
PRIVATE = (HERE / PATHS.get('data', '.carespan')).resolve()
ROOT = PRIVATE / PATHS.get('catalog', 'catalog')
CATALOG = ROOT / 'reference.sqlite3'
RUNTIME = PRIVATE / PATHS.get('runtime', 'workspaces')


def j(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    path.chmod(0o600)


def checksum(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def connect(path):
    c = sqlite3.connect(path, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c


def rows(c, sql, *args):
    return [dict(r) for r in c.execute(sql, args)]


def one(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    return dict(row) if row else None


def scalar(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    return row[0] if row is not None else None


def terms(s):
    clean = unicodedata.normalize('NFKC', s).lower()
    for word in re.findall(r'[\u3400-\u9fff]+|[a-z0-9]+', clean):
        if word.isascii() or len(word) == 1:
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def index_parts(body):
    """定位用的 FTS 投影。回答时仍从完整源文档取原文。"""
    for start in range(0, len(body), 380):
        part = body[start:start + 440].strip()
        if part:
            yield part


def index_tokens(title, part):
    return ' '.join(terms(title + ' ' + part))


def index_text(c, kind, ref, ver, title, place, body):
    c.execute('DELETE FROM chunks WHERE kind=? AND ref=? AND version=? AND place=?', (kind, ref, ver, place))
    c.executemany('INSERT INTO chunks VALUES(?,?,?,?,?,?,?)',
                  ((index_tokens(title, part), kind, ref, ver, title, place, part) for part in index_parts(body)))


def search(c, question, kinds, limit=4, scope=''):
    stop = set(terms('请问 什么 如何 能否 一下 查询 我的 现在 我想 知道 显示 患者 介绍 有没有 这个 当前'))
    tokens = [t for t in dict.fromkeys(terms(question)) if t not in stop][:48]
    if not tokens or not kinds:
        return []
    where = ' OR '.join('"' + a + '"' for a in tokens)
    flt = ','.join('?' for k in kinds)
    q = f'''SELECT kind,ref,version,title,place,body,bm25(chunks) AS rank FROM chunks
            WHERE chunks MATCH ? AND kind IN ({flt}) AND (?='' OR ref=?)
            ORDER BY rank,rowid LIMIT ?'''
    hits = rows(c, q, where, *kinds, scope, scope, limit * 6)
    result = []
    seen = set()
    for r in hits:
        key = r['kind'], r['ref'], r['place']
        if key in seen:
            continue
        seen.add(key)
        r.pop('rank')
        result.append(r)
        if len(result) == limit:
            break
    return result


def parse_scale(s):
    qs = []
    for key, label, choices in s['questions'][1:]:
        kind, *options = choices.splitlines()
        if kind != '单选':
            raise ValueError('未识别的题型 ' + kind)
        opts = []
        for item in options:
            label_text, num = item.rsplit('=', 1)
            opts.append({'label': label_text.strip(), 'score': float(num)})
        qs.append({'key': key, 'label': label, 'options': opts})
    rule = s['scoring'][0]
    bounds = []
    for label, lo, hi, end in re.findall(r'^(.+?) \[([\d.]+),\s*([\d.]+)([)\]])$', rule, re.M):
        if label != '值域':
            bounds.append([label, float(lo), float(hi), end == ']'])
    flagged = re.search(r'题 (q\d+) >= ([0-9.]+) → (.+)', rule)
    alerts = [] if not flagged else [[flagged[1], float(flagged[2]), flagged[3]]]
    if not bounds or rule.splitlines()[1].replace(' ', '') != '+'.join(x['key'] for x in qs):
        raise ValueError(s['ref'] + ' 计分规则需要复核')
    return {'questions': qs, 'rule': rule, 'bounds': bounds, 'alerts': alerts, 'dimension': rule.splitlines()[0]}


def import_terms(c, prog, version, stages, current):
    for i, stage in enumerate(stages, 1):
        c.execute('INSERT INTO stage VALUES(?,?,?,?,?,?)',
                  (prog, version, i, stage['title'], stage['body'], j(stage['sections'])))
        if current:
            index_text(c, 'stage', prog, version, stage['title'], str(i), stage['body'])


def pdf_facts(ref, path, output):
    info = {'sha256': checksum(path), 'bytes': path.stat().st_size, 'pdf_pages': None, 'recover': '未检测'}
    if path.open('rb').read(5) != b'%PDF-':
        raise ValueError('原件格式不符 ' + ref)
    if not shutil.which('pdfinfo'):
        return info
    meta = subprocess.run(['pdfinfo', str(path)], capture_output=True, timeout=60, check=True).stdout.decode('utf-8', 'replace')
    def field(k):
        match = re.search(r'^' + k + r':\s*(.*)$', meta, re.M)
        return match[1].strip() if match else ''
    info['pdf_pages'] = int(field('Pages'))
    if field('Encrypted') != 'no' and 'copy:yes' not in field('Encrypted'):
        info['recover'] = 'PDF 未开放复制，仅保留文件与已有页区'
        return info
    if not shutil.which('pdftotext'):
        return info
    raw = subprocess.run(['pdftotext', '-layout', '-enc', 'UTF-8', str(path), '-'],
                         capture_output=True, timeout=160, check=True).stdout.decode('utf-8')
    pages = raw.split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    info.update(recover='本机文本层，未纳入索引', extracted_pages=len(pages),
                pages_with_text=sum(bool(x.strip()) for x in pages))
    output.mkdir(mode=0o700, exist_ok=True)
    dump(output / (ref + '.json'), {'pdf': ref, 'method': 'pdftotext -layout', 'pages': [
        {'page': i, 'body': x.strip()} for i, x in enumerate(pages, 1)]})
    return info


def setup(c):
    c.executescript("""
    CREATE TABLE program(ref TEXT PRIMARY KEY, code TEXT UNIQUE, title TEXT, disease TEXT, description TEXT,
                         current INTEGER, archived INTEGER DEFAULT 0, active_base INTEGER, total_base INTEGER);
    CREATE TABLE version(ref TEXT REFERENCES program(ref) ON DELETE CASCADE, ver INTEGER, label TEXT,
                         title TEXT, disease TEXT, description TEXT, PRIMARY KEY(ref,ver));
    CREATE TABLE stage(ref TEXT, ver INTEGER, position INTEGER, title TEXT, body TEXT, sections TEXT,
                       PRIMARY KEY(ref,ver,position), FOREIGN KEY(ref,ver) REFERENCES version ON DELETE CASCADE);
    CREATE TABLE metric(ref TEXT REFERENCES program(ref) ON DELETE CASCADE, key TEXT, label TEXT, type TEXT,
        unit TEXT, options TEXT, min TEXT, max TEXT, position INTEGER, enabled INTEGER, PRIMARY KEY(ref,key));
    CREATE TABLE asset(ref TEXT PRIMARY KEY, kind TEXT, title TEXT, state TEXT, current INTEGER, category TEXT,
                       summary TEXT, changed TEXT, meta TEXT, filename TEXT);
    CREATE TABLE edition(ref TEXT REFERENCES asset ON DELETE CASCADE, ver INTEGER, title TEXT, state TEXT,
                         published TEXT, content TEXT, info TEXT, PRIMARY KEY(ref,ver));
    CREATE TABLE page(ref TEXT REFERENCES asset ON DELETE CASCADE, page INTEGER, body TEXT, PRIMARY KEY(ref,page));
    CREATE VIRTUAL TABLE chunks USING fts5(tokens,kind UNINDEXED,ref UNINDEXED,version UNINDEXED,
        title UNINDEXED,place UNINDEXED,body UNINDEXED,tokenize="unicode61");
    CREATE TABLE source(file TEXT PRIMARY KEY,sha256 TEXT,bytes INTEGER,captured TEXT);
    """)


def add_metrics(c, ref, entries):
    c.executemany('INSERT INTO metric VALUES(?,?,?,?,?,?,?,?,?,?)',
                  [(ref, x['key'], x['label'], x['type'], x.get('unit', ''), x.get('options', ''),
                    x.get('min', ''), x.get('max', ''), int(x['position']), int(x['enabled'])) for x in entries])


def load_programs(c, root):
    total = {x['code']: x for x in read(root / 'controls/totals.json')['totals']}
    programs = read(root / 'controls/programs.json')['records']
    for index, desc in enumerate(programs, 1):
        p = read(root / 'programs' / ('P%02d.json' % index))
        ref = p['ref']
        if any(p[k] != v for k, v in desc.items()):
            raise ValueError('目录不一致 ' + ref)
        cur = int(p['version'][1:])
        original = total[p['code']]
        c.execute('INSERT INTO program VALUES(?,?,?,?,?,?,0,?,?)',
                  (ref, p['code'], p['title'], p['disease'], p['description'], cur, original['active'], original['total']))
        for v in p['revisions']:
            ver = int(re.search(r'v(\d+)', v['label'])[1])
            c.execute('INSERT INTO version VALUES(?,?,?,?,?,?)',
                      (ref, ver, v['label'], p['title'] if ver == cur else None,
                       p['disease'] if ver == cur else None, p['description'] if ver == cur else None))
            import_terms(c, ref, ver, v['stages'], ver == cur)
        add_metrics(c, ref, [m for m in p['metrics'] if m['key'] or m['label']])


def load_library(c, root):
    stats = []
    for path in sorted((root / 'literature').glob('*.json')):
        d = read(path)
        ref, title = d['ref'], d['title']
        lines = d['meta'].splitlines()
        state = lines[0]
        meta = {'size': lines[2], 'chars': None, 'count': 0, 'empty': 0}
        name = ''
        if state == '已就绪':
            name = ref + '.pdf'
            meta.update(chars=int(lines[3].split()[0]), count=int(lines[4].split()[0]))
            if [x['page'] for x in d['pages']] != list(range(1, meta['count'] + 1)):
                raise ValueError(ref + ' 页码缺失或重复')
            meta.update(pdf_facts(ref, root / 'files' / name, root / 'pdf-text'))
            meta.update(empty=sum(not x['body'].strip() for x in d['pages']),
                        shown=sum(len(x['body']) for x in d['pages']))
        elif state == '解析失败':
            meta['recover'] = '未提供原文件，未重试解析'
        else:
            raise ValueError('未知文献状态')
        c.execute("INSERT INTO asset VALUES(?, 'literature',?,?,1,'PDF','',?,?,?)",
                  (ref, title, state, lines[-1].removeprefix('上传 '), j(meta), name))
        for page in d['pages']:
            c.execute('INSERT INTO page VALUES(?,?,?)', (ref, page['page'], page['body']))
            if state == '已就绪':
                index_text(c, 'literature', ref, 1, title, str(page['page']), page['body'])
        stats.append(dict(ref=ref, title=title, state=state, **meta))
    for path in sorted((root / 'scales').glob('*.json')):
        s = read(path)
        ref = s['ref']
        info = parse_scale(s)
        code = s['meta'].splitlines()[1]
        published = s['history'][1][2]
        c.execute("INSERT INTO asset VALUES(?,'scale',?,'启用',1,?,?,?,?, '')",
                  (ref, s['title'], code, info['dimension'], published, j({'count': len(info['questions'])})))
        c.execute("INSERT INTO edition VALUES(?,1,?,'启用',?,?,?)",
                  (ref, s['title'], published, info['rule'], j(info)))
        index_text(c, 'scale', ref, 1, s['title'], '1', info['rule'])
    for path in sorted((root / 'articles').glob('*.json')):
        a = read(path)
        ref = a['ref']
        state, cat, _, changed = a['meta'].splitlines()
        published = a['history'][-1].split(' · ')[-1]
        summary = '\n'.join(a['lines'])
        c.execute("INSERT INTO asset VALUES(?,'article',?,?,1,?,?,?,?,'')",
                  (ref, a['title'], state, cat, summary, changed.removeprefix('更新 '), j({'history': a['history']})))
        c.execute('INSERT INTO edition VALUES(?,1,?,?,?,?,?)',
                  (ref, a['title'], state, published, a['body'], j({'blocks': a['blocks'], 'summary': summary, 'category': cat})))
        if state == '已发布':
            index_text(c, 'article', ref, 1, a['title'], '1', a['body'])
    return stats


def build(root=ROOT):
    os.umask(0o077)
    target = root / 'reference.sqlite3'
    temp = root / ('catalog.%s.tmp' % os.getpid())
    if temp.exists():
        raise ValueError('已存在未完成的构建')
    c = connect(temp)
    try:
        setup(c)
        with c:
            load_programs(c, root)
            docs = load_library(c, root)
            for folder in ['programs', 'controls', 'scales', 'literature', 'articles', 'files']:
                for p in sorted((root / folder).iterdir()):
                    if p.suffix.lower() not in ('.pdf', '.json'):
                        continue
                    obj = read(p) if p.suffix == '.json' else {}
                    c.execute('INSERT INTO source VALUES(?,?,?,?)', (str(p.relative_to(root)), checksum(p),
                              p.stat().st_size, obj.get('captured_utc', obj.get('observed_utc'))))
        counts = {key: scalar(c, 'SELECT COUNT(*) FROM ' + key) for key in
                  ('program', 'version', 'stage', 'metric', 'asset', 'edition', 'page', 'chunks')}
        counts['current_stages'] = scalar(c, 'SELECT COUNT(*) FROM stage s JOIN program p ON p.ref=s.ref AND p.current=s.ver')
        if [counts[k] for k in ('program', 'version', 'stage', 'metric', 'asset', 'edition', 'page', 'current_stages')] != [9, 11, 81, 153, 13, 4, 586, 67]:
            raise ValueError(counts)
        if rows(c, 'PRAGMA foreign_key_check') or scalar(c, 'PRAGMA integrity_check') != 'ok':
            raise ValueError('SQLite 结构验证失败')
        dump(root / 'audit.json', {'counts': counts, 'documents': docs, 'source': rows(c, 'SELECT * FROM source ORDER BY file')})
        with (root / '文献核对.csv').open('w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(['编号','名称','导入状态','标称字数','页面字符','导入页区','空页区','PDF页数','文件字节','本机说明','SHA256'])
            for d in docs:
                w.writerow([d.get(k, '') for k in ('ref','title','state','chars','shown','count','empty','pdf_pages','bytes','recover','sha256')])
        print(counts)
    finally:
        c.close()
    os.replace(temp, target)
    target.chmod(0o600)


if __name__ == '__main__':
    build()
