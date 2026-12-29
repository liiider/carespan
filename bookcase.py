"""知识库首页。查阅只接收问题和可选的当前文件标识。永远不带患者上下文。"""
from io import BytesIO
import json
from pathlib import Path
import re
import time
import zipfile

from budgets import READ, timed
from catalog import j, rows
from core import DOCTOR, Fault, require, text
import files
import grounding
import reader


@timed(READ)
def ask(s, d, cfg):
    s.medical()
    require(set(d) <= {'question', 'ref', 'version'}, '只支持提问和选择文件。')
    q = text(d.get('question'), '问题', 1600)
    args = dict(ref=d.get('ref', ''), version=d.get('version'))
    started = time.monotonic()
    with s.db:
        s.db.execute('BEGIN')
        s.revalidate()
        reading = reader.read(s, q, **args)
    records = [] if reading.gaps else [reader.excerpt(r) for r in reading.refs]
    highlights, metrics, reason = grounding.focus(q, records, cfg)
    with s.db:
        s.db.execute('BEGIN')
        s.revalidate()
        try:
            current = reader.read(s, q, **args)
        except Fault:
            raise Fault('文件状态发生变化，请重新查证。', 409)
        require(current.signature() == reading.signature(), '文件或版本已更新，请重新提问。', 409)
    require(time.monotonic()-started < READ.seconds, '本次阅读已超时，请缩小范围。', 504)
    if reading.gaps:
        summary = '依据尚不完整，请先核对以下缺口。'
    elif len({r['ref'] for r in reading.refs}) > 1:
        summary = '待核对的差异 · 各份资料的要求分列如下，请分别核实适用情形和例外。'
    else:
        summary = '已列出原文，请核对适用条件与例外。'
    return dict(mode='助手整理' if highlights else '原文检索', reason=reason, summary=summary, focus=highlights,
                sources=[dict(r, label=reader.label(r)) for r in reading.refs], gaps=reading.gaps,
                choices=reading.choices, trace=reading.report(), metrics=metrics)


def history(s, d):
    s.medical()
    require(not d)
    return rows(s.db, """SELECT ch.*,v.title FROM kb_change ch
                         LEFT JOIN kb_version v ON v.ref=ch.ref AND v.version=ch.version
                         LEFT JOIN kb_file f ON ch.ref=f.ref
                         WHERE f.owner=? OR (f.owner IS NULL AND ch.action='删除未引用文件')
                         ORDER BY ch.id DESC LIMIT 300""", DOCTOR)


def plain_title(value):
    return re.sub(r'[\[\]\n\r<>`\\!]', ' ', value)


def export(s, d):
    s.medical()
    require(set(d) <= {'originals', 'confirmed'}, '不支持的导出范围。')
    originals = d.get('originals') == '1'
    require(not originals or d.get('confirmed') == '1', '请确认允许导出原件。')
    stream = BytesIO()
    index = ['# 我的知识库', '', '[个人偏好](PROFILE.md) · [更新记录](CHANGELOG.md)', '', '## 当前文件', '']
    manifest = {'format': 1, 'files': []}
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        size = 0
        for b in reader.authorized(s.db):
            ref, ver = b['ref'], b['version']
            require(re.fullmatch(r'[A-Za-z0-9_-]{1,60}', ref), '请核对文件编号。')
            v = files.version_info(s.db, ref, ver)
            name = f'{ref}-v{ver}'
            path = 'sources/' + name + '.md'
            title = plain_title(v['title'])
            entry = {k:v[k] for k in ('ref', 'version', 'title', 'sha256', 'state', 'engine')}
            entry.update(path=path, missing=json.loads(v['missing']))
            index.append(f"- [{title} · v{ver}]({path})　{v['state']}")
            body = [f'# {title}', '', f"文件 {ref} · v{ver} · {v['state']}", '', v['error']]
            for p in files.version_pages(s.db, ref, ver):
                body += ['', '## 页区 ' + str(p['page']), '', p['body']]
            if originals and b['filename']:
                ext = Path(b['filename']).suffix.lower()
                require(ext in files.TYPES, '请核对原件格式。')
                size += v['size']
                require(size <= 128 << 20, '原件总量过大，请先导出 Markdown。')
                _, raw = files.original(s.db, v)
                entry['original'] = 'originals/' + name + ext
                if isinstance(raw, Path):
                    z.write(raw, entry['original'])
                else:
                    z.writestr(entry['original'], raw)
                body[3] += f" · [原件](../{entry['original']})"
            value = '\n'.join(body).encode()
            size += len(value)
            require(size <= 192 << 20, '知识库超过本机单次导出容量。')
            entry['markdown_sha256'] = files.sha(value)
            z.writestr(path, value)
            manifest['files'].append(entry)
        z.writestr('PROFILE.md', '# 个人偏好\n')
        z.writestr('CHANGELOG.md', '# 更新记录\n\n' + '\n'.join(
            f"- {x['created']}　{x['ref']} v{x['version']} · {x['action']}" for x in history(s, {})))
        z.writestr('INDEX.md', '\n'.join(index)+'\n')
        z.writestr('sources.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    return stream.getvalue()
