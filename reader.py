"""仅医生可用的原文阅读。定位结果只给编号，必须回到变更受控的完整正文。"""
from dataclasses import dataclass, field
import json
import os
import re
import sqlite3
import time

from budgets import READ
from catalog import j, rows, terms
from concepts import expand, normalized
from core import DOCTOR, integer, require, text
import chapters
import files

COMPARE = re.compile(r'对比|比较|不同|区别|差别|差异|冲突|矛盾|是否一致|哪里不一致|异同|两份')
VERSION = re.compile(r'《([^《》]{1,255})》\s*(?:[vV]\s*(\d{1,8})|第\s*(\d{1,8})\s*版)')
SKIP = set(terms('请问 什么 怎么 如何 能否 一下 查询 我的 现在 我想 知道 显示 患者 介绍 有没有 这个 当前'
                 ' 这个 知识库 参考 原文 需要 是否 按照 核对 看看 根据 帮我 一份 哪些 什么 哪个 哪份 关于'
                 ' 医生 手册 资料库 请查 这份 那份 这条 笔记 指南 内容 查找 规定 例外 有什么'))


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
    if not words or not books:
        return []
    where = ' OR '.join('"' + w + '"' for w in words)
    pool = {(b['ref'], b['version']): b for b in books}
    # 先按文件折叠，避免长文的数百个命中挤掉后面的文件。
    hits = rows(c, """SELECT ref,version,min(score) AS first_rank,min(id) AS ordinal
                      FROM (SELECT ref,version,bm25(chunks) AS score,rowid AS id FROM chunks
                            WHERE chunks MATCH ? AND kind='literature' LIMIT -1)
                      GROUP BY ref,version ORDER BY first_rank,ordinal""", where)
    result = {}
    for row in hits:
        book = pool.get((row['ref'], int(row['version'])))
        if book:
            result.setdefault(book['ref'], book)
    for b in books:
        if any(w in normalized(b['title']) for w in words):
            result.setdefault(b['ref'], b)
    return list(result.values())


def locate(s, q, result, *, ref='', version=None, optional=False, restrict=()):
    pool = [b for b in authorized(s.db) if b['ref'] not in restrict]
    if ref:
        require(version is not None, '请选择当前文件版本。')
        picked = [a for a in pool if a['ref'] == text(ref, '文件编号', 60) and a['version'] == integer(version)]
        require(picked, '资料已停用或版本变化，请重新选择。', 409)
        return picked
    require(version is None, '请先选择文件。')
    named = match_names(pool, q)
    chosen = {}
    versions = [(normalized(t).replace(' ',''), int(a or b)) for t,a,b in VERSION.findall(q)]
    for name, group in named:
        if len(group) > 1:
            result.choices.extend([{k:b[k] for k in ('ref', 'title', 'filename', 'version', 'created')}
                                   for b in group[:10]])
            result.gap('有同名资料，请先选定文件。', '等待澄清')
        elif not group:
            if not optional:
                result.gap('未找到指定的《' + name + '》或该版本不可用。')
        elif any(t == name and v != group[0]['version'] for t,v in versions):
            result.gap('《' + name + '》指定版本当前不可用，请到文件详情核对历史版本。')
        else:
            chosen[group[0]['ref']] = group[0]
    if result.choices:
        return []
    if not named or (not result.gaps and COMPARE.search(q) and len(chosen) == 1 and len(named) == 1):
        if optional and not re.search('文献|专家共识|指南|共识|材料出处|知识库|章节|核对原文',q):
            pool = [b for b in pool if b['engine'] != '既有页区']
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



def read_sections(b, pages, q, trace, out, budget, words):
    title = b['title']
    base = {'资料': title, '版本': b['version']}
    def gap(note, reason='关联缺失'):
        out.gap(title+' · '+note,reason)
    # 目录和 grep 仅传递可核对的坐标，工具内扫描的正文不作为生成依据。
    parts = files.sections(pages)
    if len(parts) > budget.rounds[0]:
        gap('目录条目过多，请拆分文件后重试。','目录超限')
        return
    capacity = budget.rounds[0]-out.rounds[0]

    def outline():
        meta, used = [], 0
        for part in parts:
            item = [part['id'],part['page'],part['path'] or '正文',part['paragraph']]
            length = len(j(item))+1
            if used+length > capacity//2:
                break
            meta.append(item)
            used += length
        return meta,used
    meta, used = trace.run('outline',{**base,'轮次':1},outline,
                           lambda v: {'节数':len(parts),'目录项':len(v[0]),'字符数':v[1]})
    out.rounds[0] += used
    matches = trace.run('grep',{**base,'轮次':1,'查询':'标题、页区、同义表达与原问'},
                        lambda: chapters.primary(parts,q,words),
                        lambda v: {'命中页区': list(dict.fromkeys(x['page'] for x in v))[:24],
                                   '匹配小节数': len(v)})
    selected = []
    explicit = chapters.chapter_ids(q) or chapters.PAGE.search(q)
    for x in matches:
        size = len(j([x['id'],x['page']]))+1
        if out.rounds[0]+size>budget.rounds[0]:
            gap('定位预算不足，部分小节尚未核对。','目录超限')
            break
        selected.append(x)
        out.rounds[0] += size
    if not selected:
        if chapters.LOCATION.search(q) and not explicit and parts:
            selected = parts[:1]
        else:
            gap('未找到相符的完整章节或页区，请核对目录。')
            return
    read = []
    def fetch(item, reason=''):
        n = 3 if reason else 2
        length = len(item['body'])
        if len(out.refs) >= 160:
            gap('小节过多，无法在输入上限内全部核对。','小节超限')
            return False
        if out.rounds[n-1]+length > budget.rounds[n-1]:
            label_text = '关联补查' if reason else '正文'
            gap(f"{label_text}预算不足，页区 {item['page']} 的完整小节尚未读完。", label_text+'超限')
            return False
        place = str(item['page'])
        loc = reason or '正文'
        if chapters.chapter_ids(q) and not reason:
            loc = '目录' if sum(1 for x in parts if x['page']==item['page'] and
                                chapters.chapter_ids(x['path']))>1 else '章标题'
        args = {**base,'轮次':n,'页区':item['page'],'小节':item['id'],'范围':reason or '完整小节'}
        hit = trace.run('read_related' if reason else 'read',args,
                        lambda: reference(b,dict(item,location=loc)),
                        lambda x: {'位置': x['path'] or '第'+place+'页区','正文字符数':length})
        out.refs.append(hit)
        out.rounds[n-1] += length
        return True

    for item in selected:
        if fetch(item):
            read.append(item)
    if not read:
        return
    # 只要求目录和章名时不把未读内容作为结论；读规则时还要沿交叉引用找表、续页和限制。
    if not (chapters.LOCATION.search(q) and explicit and re.search('章.*标题|目录和|目录页',q)):
        chapters.related(parts,read,words,gap,fetch)


def load(s, question, out, trace, ref, version, budget, optional, restrict):
    books = trace.run('search_knowledge_base', {'范围':'本人当前可查文件','轮次':1},
                      lambda: locate(s,question,out,ref=ref,version=version,optional=optional,restrict=restrict),
                      lambda v: {'候选':[x['title']+' v'+str(x['version']) for x in v]})
    words = tokens(re.sub('《[^》]+》','',question))
    locations = []
    for b in books:
        title = b['title']
        info = {k:b[k] for k in ('ref','version','title','revision','state')}
        if out.rounds[0]+len(j(info)) > budget.rounds[0]:
            out.gap('目录超出阅读预算，有资料尚未核对。', '目录超限')
            break
        out.rounds[0] += len(j(info))
        out.located.append(info)
        if b['state'] not in ('可查阅','部分可读'):
            out.gap(title+' · '+b['state']+'。'+b['error'])
            continue
        if b['state']=='部分可读':
            out.gap(title+' 缺页或提取不确定，需核对页区 '+
                    '、'.join(map(str,json.loads(b['missing'])[:18]))+'。仅供定位。')
        pages = trace.run('get_knowledge_doc',{'doc_id':b['ref'],'版本':b['version'],'轮次':1},
                          lambda: files.version_pages(s.db,b['ref'],b['version']),
                          lambda v: {'页区数':len(v),'状态':b['state']})
        parts = [p for p in pages if p['body'].strip()]
        count = sum(len(p['body']) for p in parts)
        if not count:
            out.gap(title+' 没有可核对的正文。')
            continue
        if count > budget.rounds[1] or (len(books)>1 and count>3500) or (
                b['engine']=='既有页区' and chapters.chapter_ids(question)):
            locations.append((b,pages))
            continue
        if count + out.rounds[1] > budget.rounds[1]:
            out.gap(title+' 超出整篇阅读预算，尚未核对完整章节。','正文超限')
            continue
        if chapters.PAGE.search(question):
            for p in chapters.PAGE.findall(question):
                if int(p) not in {x['page'] for x in parts}:
                    out.gap(title+' 的页区 '+p+' 未提供。')
        sections = files.sections(parts)
        if len(out.refs) + len(sections) > 160:
            out.gap(title+' 小节过多，无法在输入上限内全部核对。','小节超限')
            continue
        if any(not any(chapters.heading_matches(p, {key}) for p in sections)
               for key in chapters.chapter_ids(question)):
            out.gap(title+' 未查到指定章节。')
        # 短文每节都读，仍需发现指向不存在的例外、表格或脚注。
        if b['engine'] != '既有页区':
            chapters.related(sections, sections, words, lambda note: out.gap(title+' · '+note), None)
        batch = trace.run('read',{'资料':title,'版本':b['version'],'范围':'全文','轮次':2},
                          lambda: [reference(b,p) for p in sections],
                          lambda val: {'页区':[x['place'] for x in val],'正文字符数':count})
        out.refs.extend(batch)
        out.rounds[1] += count
    for b,pages in locations:
        read_sections(b,pages,question,trace,out,budget,words)
    if COMPARE.search(question) and len({x['ref'] for x in out.refs})<2 and not optional and not out.choices:
        out.gap('材料不足两份，无法核对文件之间的差异。')
    if chapters.conflicting(out.refs):
        out.gap('来源存在冲突，请对照两处原文和适用条件，不可直接采用。','冲突待核对')
    if not books and not out.gaps:
        out.stop = '未命中'
    order = {b['ref']:n for n,b in enumerate(books)}
    out.refs.sort(key=lambda x:(order[x['ref']],int(x['place']),x['section'] or 0))
    if not out.gaps and out.rounds[2]:
        out.stop = '关联补查完成，无新增依据'


def read(s, question, *, trace=None, ref='', version=None, budget=READ, optional=False, restrict=()):
    s.medical()
    from lookup import Trace
    started = time.monotonic()
    trace = trace or Trace()
    start = len(trace.calls)
    out = Reading()
    if os.getenv('CARESPAN_DISABLE_READER')=='1':
        out.gap('章节阅读已停用，可从文件列表打开原件核对。','读取停用')
        return out
    try:
        load(s, question, out, trace, ref, version, budget, optional, restrict)
    except (sqlite3.OperationalError, UnicodeError, ValueError, RecursionError):
        out.refs.clear()
        out.gap('章节读取未完成，请打开原件人工核对。','读取失败')
    out.elapsed_ms = round((time.monotonic()-started)*1000)
    if out.elapsed_ms > budget.seconds*1000:
        out.refs.clear()
        out.gap('阅读已超时，请缩小范围或直接打开原件。','超时')
    out.calls = trace.calls[start:]
    return out

DOCUMENT = re.compile(r'文件|指南|笔记|手册|资料|原文|核对清单|文献|共识|书名|论文|课件|章节|知识库|\.md\b|\.txt\b|'
                      r'\.pdf\b|\.docx\b|\.pptx\b|第.{1,5}(章|页)|《|外院|别的医院|重复上传',re.I)


def for_doctor(s, question, *, trace=None, tools=(), budget=READ, exclude=(), optional=False):
    """三处共用。即使未选择模型工具，原问中的文件名也会由服务端优先处理。"""
    s.medical()
    pool = authorized(s.db)
    if not pool and optional:
        return Reading(stop='没有文件')
    title = match_names(pool, question)
    if (not title and re.search('方案|阶段|问卷|量表|几项待办|回执编号',question)
            and not re.search('指南|文献|课件|手册|笔记|知识库|文件|共识|收件|外院|别的医院',question)):
        return Reading(stop='只核对指定的业务记录')
    if not title and not DOCUMENT.search(question) and 'search_knowledge_base' not in tools:
        if not pool or not any(x['engine']!='既有页区' for x in pool):
            return Reading(stop='无需文件')
    if not title and re.search('有哪些(?:文件|文献|量表|资料|文章|指南|笔记)|列出目录|多少份|几篇|几份文件|文件目录',question):
        return Reading(stop='仅查目录')
    restrict = {r['origin_ref'] for r in rows(s.db,
                """SELECT v.origin_ref,v.item FROM knowledge_item k JOIN knowledge_version v
                   ON k.id=v.item AND k.active=v.version WHERE k.owner=? AND v.origin_ref IS NOT NULL""",
                DOCTOR) if str(r['item']) in exclude}
    requested = bool(title or re.search(r'按.*(?:文件|指南|笔记|手册)|读.*原文|^查阅', question))
    soft = not requested
    if soft and not title and not re.search('文献|共识|指南|知识库|核对原文|资料出处|章节', question):
        restrict.update(b['ref'] for b in pool if b['engine']=='既有页区')
    return read(s,question,trace=trace,budget=budget,optional=soft,restrict=restrict)


def excerpt(r):
    return {'类别': '原文参考', '来源': label(r), '正文': r['body']}
