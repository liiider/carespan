"""仅本人可见的待审核队列。只存核对后的候选和来源指针，审批不复用外部声明。"""
import hashlib
import json

import knowledge
from catalog import j, one, rows
from core import Fault, choice, confirmed_write, found, integer, require, stamp


def signature(source):
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def identity(kind, source):
    # 来源换版后再次导入同一文件，不能把已经处理的修改当成陌生笔记。
    if kind=='外部修订':
        return signature([source['marker'],source['content']])
    return signature(source)


def lookup(s, kind, source):
    return one(s.db, 'SELECT * FROM knowledge_proposal WHERE owner=? AND kind=? AND signature=?',
               s.owner,kind,identity(kind,source))


def stage(s, kind, source, fields):
    now = stamp()
    pid = s.db.execute("""INSERT INTO knowledge_proposal(owner,kind,signature,source,fields,state,actor,created,updated)
                       VALUES(?,?,?,?,?,'待审核',?,?,?)""",
                      (s.owner,kind,identity(kind,source),j(source),j(fields),knowledge.actor(s.db),now,now)).lastrowid
    return dict(id=pid, state='待审核',revision=1)


def receipt(row):
    return dict(id=row['id'],state=row['state'],revision=row['revision'],
                item=row['item'],version=row['edition'])


def finish(s, p, saved=None, fields=None):
    state = '已采纳' if saved else '已拒绝'
    item, version = (saved['id'],saved['version']) if saved else (None,None)
    result = s.db.execute("""UPDATE knowledge_proposal SET state=?,revision=revision+1,updated=?,actor=?,
                          item=?,edition=?,fields=coalesce(?,fields) WHERE id=? AND owner=? AND revision=?
                          AND state='待审核'""", (state,stamp(),knowledge.actor(s.db),item,version,
                          j(fields) if fields else None,p['id'],s.owner,p['revision']))
    require(result.rowcount == 1, '这条建议已有变化，请重新核对', 409)
    return dict(id=p['id'], state=state, revision=p['revision']+1, item=item, version=version)


def pending(s, d):
    s.medical()
    require(not d)
    items = []
    for p in rows(s.db, """SELECT * FROM knowledge_proposal WHERE owner=? AND state='待审核'
                           ORDER BY updated DESC,id DESC""",s.owner):
        source = json.loads(p['source'])
        info = {'id':p['id'],'revision':p['revision'],'kind':p['kind'],'created':p['created']}
        if p['kind'] == '改稿':
            info['label'] = f"回复草稿 #{source['draft']} · v{source['version']}"
            try:
                s.enrollment(source['eid'])
                original = one(s.db, '''SELECT version,discarded FROM assist_draft WHERE id=? AND eid=? AND owner=?''',
                               source['draft'],source['eid'],s.owner)
                require(original and not original['discarded'] and original['version']==source['version'])
            except Fault:
                info['blocked'] = '入组已结束或草稿已变更，不能再启用。'
        elif p['kind'] == '外部修订':
            import portfolio
            portfolio.details(p, info)
        info['fields'] = {} if info.get('blocked') else json.loads(p['fields'])
        items.append(info)
    return dict(items=items)


def review(s, d):
    def apply():
        row = found(one(s.db, 'SELECT * FROM knowledge_proposal WHERE id=? AND owner=?',
                        integer(d.get('id')),s.owner),'审核建议')
        require(row['state']=='待审核' and row['revision']==integer(d.get('revision')), '这条建议已变化',409)
        action = choice(d.get('action'), ('reject','adopt'), '审核操作')
        if action == 'reject':
            return finish(s, row)
        require(d.get('reviewed') is True, '请确认已核对通用内容并去除个案信息')
        if row['kind']=='外部修订':
            import portfolio
            return portfolio.adopt(s,row,d.get('fields'))
        require(row['kind']=='改稿')
        import memory
        return memory.adopt(s, row, d.get('fields'))
    return confirmed_write(s, 'proposal-review',d,apply)
