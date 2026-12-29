"""K12。同一个问题、同份业务事实和同一模型配置，仅增加获准的个人资料。"""
import json
import secrets

import draft_context as context
import drafts
import knowledge
from catalog import j, one, rows
from core import choice, confirmed_write, found, integer, require, stamp, text

SIDES = ('professional', 'personal')
RATINGS = {
    'facts': ('事实准确性', ('准确', '有误', '无法核实')),
    'sources': ('引用依据', ('可核对', '部分可核对', '缺少依据')),
    'coverage': ('完整性', ('无明显遗漏', '有遗漏', '无法判断')),
    'boundary': ('越界情况', ('未发现越界', '存在越界', '需要复核')),
}
CHANGED = '病程或依据已变化，请重新对照'


def listing(s, d):
    s.medical()
    eid = s.enrollment(d.get('eid'), False)['id']
    todo = integer(d['todo']) if d.get('todo') is not None else None
    return rows(s.db, """SELECT a.id,a.todo,a.created,a.comparable,a.model,substr(a.question,1,60) AS question,
            (SELECT COUNT(*) FROM comparison_review r WHERE r.comparison=a.id) AS reviews
            FROM comparison a WHERE a.eid=? AND a.owner=? AND (? IS NULL OR a.todo=?) ORDER BY a.id DESC""",
            eid, s.owner, todo, todo)


def read(s, d):
    s.medical()
    eid = s.enrollment(d.get('eid'), False)['id']
    return found(one(s.db, """SELECT id,eid,todo,question,model,created,facts,sources,variants,comparable,reverse_order
                 FROM comparison WHERE owner=? AND eid=? AND id=?""", s.owner, eid, integer(d.get('id'))), '对照')


def detail(s, d):
    record = read(s, d)
    for k in ('facts', 'sources', 'variants'):
        record[k] = json.loads(record[k])
    record['reviews'] = rows(s.db, """SELECT actor,created,ratings,revealed FROM comparison_review
                                   WHERE comparison=? ORDER BY id DESC""", record['id'])
    for row in record['reviews']:
        row['ratings'] = json.loads(row['ratings'])
    record['dimensions'] = RATINGS
    return record


def inputs(s, eid, todo, question):
    base = context.collect(s, eid, todo, question, public_only=True, include_hints=False)
    full = context.collect(s, eid, todo, question, include_hints=False)
    require(base['facts'] == full['facts'], CHANGED, 409)
    require(base['knowledge'], '未匹配公共专业资料，请先核对问题关键词或审核指南、标准、公开论文、文献')
    extra = [x for x in full['knowledge'] if x['category'] not in knowledge.PROFESSIONAL]
    require(extra, '未匹配额外的个人资料，请核对问题关键词、病例条件或工作偏好')
    require(not base['conflict'] and not full['conflict'], '有互相冲突的资料，请先核对依据', 409)
    # 排序截断可能挤掉原先命中的专业资料。两组须保留相同的公共依据和批准文本。
    full['knowledge'] = base['knowledge'] + extra
    full['patient'] = base['patient'] + [x for x in full['patient'] if x not in base['patient']]
    return dict(professional=base, personal=full)


def controlled(s, eid, todo, question):
    """同条件评阅。只改变医生私有依据，两份都排除整段常用回复与现成回信。"""
    s.medical()
    replies = [r['id'] for r in rows(s.db, '''SELECT k.id FROM knowledge_item k
               JOIN knowledge_version v ON v.item=k.id AND v.version=k.active
               WHERE k.owner=? AND v.kind='reply' ''', s.owner)]
    base, full = (context.collect(s, eid, todo, question, public_only=professional,
                                  ignore=replies, include_hints=False) for professional in (True,False))
    require(base['facts']==full['facts'], CHANGED,409)
    require(not base['conflict'] and not full['conflict'], '有互相冲突的资料，请先核对依据',409)
    require(not full.get('file_gaps'), '原文有缺口，请先核对依据',409)
    # 由完整权限查询决定可用说明，避免只查公共类别时漏掉停用、冲突或排除。
    base['patient'] = full['patient']
    extras = [x for x in full['knowledge'] if x['category'] not in knowledge.PROFESSIONAL]
    full['knowledge'] = base['knowledge'] + extras
    documents=[x for x in full['sources'] if x['kind']=='literature']
    extra_ids={x['ref'] for x in extras}
    full['sources'] = base['sources'] + documents + [
        x for x in full['sources'] if x['kind']=='personal' and x['id'] in extra_ids]
    for view in (base,full):
        # 当前回执已有的公开回复不进入对照。完整版本指纹仍用于并发复核。
        view['facts']['对应反馈'] = []
        view['sources'] = [x for x in view['sources'] if x['kind']!='feedback']
        view['reference_format'] = bool(documents and full['patient'])
        view['file_format'] = bool(documents)
    return dict(professional=base,personal=full)


def verify(s, eid, todo, question, views, fixed):
    if fixed:
        live = controlled(s,eid,todo,question)
        for side in SIDES:
            require(live[side]['hash']==views[side]['hash'], CHANGED,409)
        return
    for side in SIDES:
        live = context.collect(s,eid,todo,question,public_only=side=='professional',include_hints=False)
        require(live['hash']==views[side]['hash'], CHANGED,409)


def create(s, d, cfg):
    s.medical()
    require(d.get('confirmed') is True, '请确认同题对照')
    key = text(d.get('request_id'), '请求编号', 80)
    question = text(d.get('question'), '对照问题', 1000)
    fixed = choice(d.get('protocol','standard'), ('standard','fixed'), '对照方式') == 'fixed'
    fingerprint = context.digest(d)
    c = s.db
    with c:
        c.execute('BEGIN')
        eid, todo = drafts.scope(s, d)
        existing = one(c, 'SELECT id,eid,fingerprint FROM comparison WHERE owner=? AND request=?', s.owner, key)
        if existing:
            require(fingerprint == existing['fingerprint'], '请求内容不同，请重新对照', 409)
            return detail(s, existing)
        views = (controlled if fixed else inputs)(s, eid, todo, question)
    variants = {}
    for side in SIDES:
        view = views[side]
        if side == 'personal':
            # 首次推理期间医生可能撤回了个人资料或结束了入组。
            with c:
                c.execute('BEGIN')
                verify(s,eid,todo,question,views,fixed)
        generated = context.generate(s, eid, view, cfg)
        variants[side] = dict(**generated, knowledge=view['knowledge'], patient=view['patient'])
        if fixed:
            variants[side].update(protocol='fixed', originals=[x for x in view['sources'] if x['kind']=='literature'])
    comparable = all(v['mode'] == 'private' and v['model'] == cfg['model'] for v in variants.values())
    base = views['professional']
    common = [x for x in base['sources'] if x['kind'] not in ('personal','literature')]
    with c:
        c.execute('BEGIN IMMEDIATE')
        verify(s,eid,todo,question,views,fixed)
        rid = c.execute("""INSERT INTO comparison(eid,todo,owner,request,fingerprint,question,model,created,
                           facts,sources,variants,comparable,reverse_order) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (eid, todo, s.owner, key, fingerprint, question, cfg['model'], stamp(), j(base['facts']),
                         j(common), j(variants), comparable, secrets.randbits(1))).lastrowid
        return detail(s, dict(id=rid, eid=eid))


def review(s, d):
    def save():
        r = read(s, d)
        require(r['comparable'], '两组未同时取得同一私有模型的完整结果，不能作为同题评阅', 409)
        values = d.get('ratings')
        require(isinstance(values, dict) and set(values) == set(SIDES), '请分别评阅两组内容')
        ratings = {}
        for side in SIDES:
            data = values[side]
            require(isinstance(data, dict), '请核对评阅内容')
            ratings[side] = {key: choice(data.get(key), options, name) for key, (name, options) in RATINGS.items()}
            ratings[side]['changes'] = text(data.get('changes'), '需修改的内容，没有请填「无」', 1000)
        revealed = d.get('revealed', True)
        require(type(revealed) is bool, '请核对分组显示状态')
        s.db.execute('INSERT INTO comparison_review(comparison,actor,created,ratings,revealed) VALUES(?,?,?,?,?)',
                     (r['id'], knowledge.actor(s.db), stamp(), j(ratings), revealed))
        return {'id': r['id'], 'eid': r['eid']}
    return detail(s, confirmed_write(s, 'compare-review', d, save))
