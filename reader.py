"""仅医生可用的原文阅读。定位结果只给编号，必须回到变更受控的完整正文。"""
from dataclasses import dataclass, field
import json
import os
import re
import time

from budgets import READ
from catalog import j, rows, terms
from concepts import expand, normalized
from core import DOCTOR, integer, require, text
import files

COMPARE = re.compile(r'对比|比较|不同|区别|差别|差异|冲突|矛盾|一致|异同|分别|两份')
SKIP = set(terms('请问 什么 怎么 如何 能否 一下 查询 我的 现在 我想 知道 显示 患者 介绍 有没有 这个 当前'
                 ' 这个 知识库 参考 原文 需要 是否 按照 核对 看看 根据 帮我 一份 哪些 什么 哪个 哪份 关于'
                 ' 医生 手册 资料库 请查 这份 那份 这条 笔记 指南 内容 查找 规定 例外 有什么'))
ALERT = re.compile(r'例外|除外|除非|不适用|不得|不能|禁止|但[是凡，、 ]?|仍须|另需|另行|应先|注意|须先|限制|'
                   r'若|如果|仅限|未核|禁忌|脚注|注[:：]|外院|院外|特殊|须经|\[\^', re.I)


@dataclass
class Reading:
    refs: list = field(default_factory=list)
    choices: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    rounds: list = field(default_factory=lambda: [0, 0, 0])
    stop: str = '已核对原文'
    located: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    elapsed_ms: int = 0

    def gap(self, message, reason='依据不足'):
        if message and message not in self.gaps:
            self.gaps.append(message)
        self.stop = reason

    def signature(self):
        return self.located, self.refs, self.choices, self.gaps, self.stop

    def report(self):
        return dict(rounds=self.rounds, calls=self.calls, stop=self.stop, elapsed_ms=self.elapsed_ms,
                    located=self.located)


def authorized(c):
    return rows(c, """SELECT f.ref,f.revision,v.version,v.title,v.filename,v.state,v.missing,v.engine,
                     v.error,v.created FROM kb_file f JOIN asset a ON a.ref=f.ref JOIN kb_version v
                     ON v.ref=f.ref AND v.version=coalesce(nullif(a.current,0),f.head)
                     WHERE f.owner=? AND f.disabled=0 ORDER BY length(v.title) DESC,v.ref""", DOCTOR)


def names(a):
    return [normalized(x).replace(' ', '') for x in (a['filename'], a['title']) if x]


def match_names(books, q):
    """书名号内严格按标题或文件名核对，不把相似附录当成要求的原件。"""
    q = normalized(q).replace(' ', '')
    quoted = re.findall('《([^《》]{1,255})》', q)
    if quoted:
        return [(v, [b for b in books if v in names(b)]) for v in dict.fromkeys(quoted)]
    hits = {v for b in books for v in names(b) if len(v) >= 2 and v in q}
    keys = sorted((v for v in hits if not any(v != z and v in z for z in hits)), key=q.index)
    return [(v, [b for b in books if v in names(b)]) for v in keys]


def tokens(query):
    return [x for x in dict.fromkeys(terms(expand(query))) if len(x) > 1 and x not in SKIP][:56]


def candidates(c, books, query):
    """FTS5 只定位路径，按文件去重。当前版本还要在读取前检查。"""
    words = tokens(query)
    if not words:
        words = [w for w in ('笔记', '指南', '手册') if w in query]
    if not words:
        return []
    where = ' OR '.join('"' + w + '"' for w in words)
    pool = {(b['ref'], b['version']): b for b in books}
    hits = rows(c, """SELECT ref,version,place,bm25(chunks) AS score FROM chunks
                      WHERE chunks MATCH ? AND kind='literature' ORDER BY score,rowid LIMIT 512""", where)
    result = {}
    for row in hits:
        book = pool.get((row['ref'], int(row['version'])))
        if book:
            result.setdefault(book['ref'], book)
    for b in books:
        if any(w in normalized(b['title']) for w in words):
            result.setdefault(b['ref'], b)
    return list(result.values())


def locate(s, q, result, *, ref='', version=None, optional=False):
    pool = authorized(s.db)
    if ref:
        require(version is not None, '请选择当前文件版本。')
        picked = [a for a in pool if a['ref'] == text(ref, '文件编号', 60) and a['version'] == integer(version)]
        require(picked, '资料已停用或版本变化，请重新选择。', 409)
        return picked
    require(version is None, '请先选择文件。')
    named = match_names(pool, q)
    chosen = {}
    for name, group in named:
        if len(group) > 1:
            result.choices.extend([{k:b[k] for k in ('ref', 'title', 'filename', 'version', 'created')}
                                   for b in group[:10]])
            result.gap('有同名资料，请先选定文件。', '等待澄清')
        elif not group:
            if not optional:
                result.gap('未找到指定的《' + name + '》或该版本不可用。')
        else:
            chosen[group[0]['ref']] = group[0]
    if result.choices:
        return []
    if not named or (COMPARE.search(q) and len(chosen) == 1 and len(named) == 1):
        for b in candidates(s.db, pool, q):
            chosen.setdefault(b['ref'], b)
    if len(chosen) > 6:
        result.gap('候选文件较多，部分文件未读。请指明文件名或缩小范围。', '候选超限')
    if not chosen and not result.gaps and not optional:
        result.gap('没有找到相符的可读资料。请核对文件名、换个问法或补充原文。', '未命中')
    return list(chosen.values())[:6]


def reference(book, part):
    return dict(kind='literature', ref=book['ref'], version=book['version'], revision=book['revision'],
                title=book['title'], filename=book['filename'], place=str(part['page']),
                body=part['body'], location=part.get('location', ''), path=part.get('path', ''),
                section=part.get('id'), paragraph=part.get('paragraph', 1))


def label(r):
    place = '幻灯片' if r['filename'].lower().endswith('.pptx') else '页区'
    pos = f"{place} {r['place']}" if not r['filename'].lower().endswith('.docx') else '正文'
    if r.get('path'):
        pos += ' · ' + r['path']
    if r.get('paragraph'):
        pos += ' · 第 ' + str(r['paragraph']) + ' 段'
    return f"{r['title']} v{r['version']} · " + pos


def read(s, question, *, trace=None, ref='', version=None, budget=READ, optional=False):
    s.medical()
    from lookup import Trace
    started = time.monotonic()
    trace = trace or Trace()
    start = len(trace.calls)
    out = Reading()
    if os.getenv('CARESPAN_DISABLE_READER') == '1':
        out.gap('章节阅读已停用，可从文件列表打开原件核对。', '读取停用')
        return out
    books = trace.run('search_knowledge_base', {'范围': '本人当前可查文件', '轮次': 1},
                      lambda: locate(s, question, out, ref=ref, version=version, optional=optional),
                      lambda v: {'候选': [x['title']+' v'+str(x['version']) for x in v]})
    for b in books:
        title = b['title']
        info = {k:b[k] for k in ('ref', 'version', 'title', 'revision', 'state')}
        if out.rounds[0] + len(j(info)) > budget.rounds[0]:
            out.gap('目录超出阅读预算，有资料尚未核对。', '目录超限')
            break
        out.rounds[0] += len(j(info))
        out.located.append(info)
        if b['state'] not in ('可查阅', '部分可读'):
            out.gap(title + ' · ' + b['state'] + '。' + b['error'])
            continue
        if b['state'] == '部分可读':
            out.gap(title + ' 缺页或提取不确定，需核对页区 ' +
                    '、'.join(map(str, json.loads(b['missing'])[:18])) + '。仅供定位。')
        pages = trace.run('get_knowledge_doc', {'doc_id': b['ref'], '版本': b['version'], '轮次': 1},
                          lambda: files.version_pages(s.db, b['ref'], b['version']),
                          lambda v: {'页区数': len(v), '状态': b['state']})
        parts = [p for p in pages if p['body'].strip()]
        count = sum(len(p['body']) for p in parts)
        if not count:
            out.gap(title + ' 没有可核对的正文。')
            continue
        if count + out.rounds[1] > budget.rounds[1]:
            out.gap(title + ' 超出整篇阅读预算，尚未核对完整章节。', '正文超限')
            continue
        batch = trace.run('read', {'资料': title, '版本': b['version'], '范围': '全文', '轮次': 2},
                          lambda: [reference(b, p) for p in parts],
                          lambda val: {'页区': [x['place'] for x in val], '正文字符数': count})
        out.refs.extend(batch)
        out.rounds[1] += count
    if COMPARE.search(question) and len({x['ref'] for x in out.refs}) < 2 and not optional and not out.choices:
        out.gap('材料不足两份，无法核对文件之间的差异。')
    if not books and not out.gaps:
        out.stop = '未命中'
    out.elapsed_ms = round((time.monotonic()-started)*1000)
    out.calls = trace.calls[start:]
    return out
