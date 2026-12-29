"""知识库首页。查阅只接收问题和可选的当前文件标识。永远不带患者上下文。"""
import time

from budgets import READ, timed
from catalog import j, rows
from core import DOCTOR, Fault, require, text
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


def export(s, d):
    import notebook
    return notebook.export(s, d)
