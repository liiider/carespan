"""知识目录只组织材料。原文版本、待审建议、已审核知识和患者说明各有自己的状态。"""
from collections import defaultdict
import re

import advice
import concepts
import files
import knowledge
import wiki_extract as extract
from catalog import one, rows, scalar
from core import DOCTOR, Fault, choice, confirmed_write, found, integer, require, stamp, text

CURRENT = """FROM wiki_entry w JOIN wiki_topic t ON t.id=w.topic AND t.owner=?
    JOIN kb_file f ON f.ref=w.ref AND f.owner=t.owner AND NOT f.disabled
    JOIN asset a ON a.ref=w.ref AND a.current=w.version AND a.state='已就绪'
    JOIN kb_version v ON v.ref=w.ref AND v.version=w.version AND v.state='可查阅'"""
COLUMNS = """SELECT w.*,t.title AS topic_title,v.title AS filename,
            CASE WHEN k.active=w.edition THEN 1 ELSE 0 END AS active """
ALLOWED = ('title','body','kind','applies','exceptions','limits','keywords','exclude','program',
           'when','unless','expires','group')


def topic_for(c, part, now):
    topic = scalar(c, 'SELECT id FROM wiki_topic WHERE owner=? AND key=?', DOCTOR, part['key'])
    if not topic:
        # 改文件名不复制原主题。标题不同且只有一句泛用短语时不能据此合并整本。
        if len(part['body']) >= 8 and not part['path']:
            topic = scalar(c, 'SELECT w.topic ' + CURRENT + ' WHERE w.digest=? LIMIT 1', DOCTOR, part['hash'])
        if not topic:
            topic = c.execute('INSERT INTO wiki_topic(owner,key,title,created,updated) VALUES(?,?,?,?,?)',
                              (DOCTOR, part['key'], part['title'], now, now)).lastrowid
    return topic


def previous_rows(c, ref, ver, topic):
    prior = rows(c, """SELECT w.id,w.digest,w.body,w.ref,w.version,w.kind,w.state FROM wiki_entry w
         JOIN kb_file f ON f.ref=w.ref AND NOT f.disabled
         JOIN asset a ON a.ref=w.ref AND a.state='已就绪'
         WHERE w.topic=? AND ((w.ref=? AND w.version=(SELECT max(s.version) FROM wiki_scan s
           WHERE s.ref=w.ref AND s.version<?)) OR (w.ref!=? AND w.version=a.current))
         ORDER BY w.version DESC,w.id DESC""", topic, ref, ver, ref)
    for r in prior:
        r['features'] = extract.describe(r['body'])
    return prior


def refresh(c, ref, ver):
    """仅新生效的完整版本产生差异。按版本去重，与正文切换同一事务。"""
    if scalar(c, 'SELECT 1 FROM wiki_scan WHERE ref=? AND version=?', ref, ver):
        return
    f = files.file_info(c, ref)
    if f['disabled'] or f['current'] != ver or f['state'] != '已就绪':
        return
    v = files.version_info(c, ref, ver)
    if v['state'] != '可查阅':
        return
    now = stamp()
    c.execute('INSERT INTO wiki_scan(ref,version,source,created) VALUES(?,?,?,?)', (ref, ver, v['sha256'], now))
    by_topic, known, topics = {}, {}, set()
    active = rows(c, """SELECT k.id,v.version,v.body FROM knowledge_item k JOIN knowledge_version v
             ON v.item=k.id AND v.version=k.active WHERE k.owner=? AND v.reviewer IS NOT NULL
             AND v.kind!='preference' AND (v.origin_ref IS NULL OR v.origin_ref!=?)""", DOCTOR, ref)
    for r in active:
        r['features'] = extract.describe(r['body'])
    for index, part in enumerate(extract.sections(files.version_pages(c, ref, ver), v['title']), 1):
        if index > extract.LIMIT:
            c.execute('UPDATE wiki_scan SET warning=? WHERE ref=? AND version=?',
                      (f'仅生成前 {extract.LIMIT} 个段落的建议，请另行核对完整原文。',ref,ver))
            break
        topic = topic_for(c, part, now)
        if topic not in by_topic:
            by_topic[topic] = previous_rows(c, ref, ver, topic)
            for row in by_topic[topic]:
                known.setdefault((topic, row['digest']), row)
        topics.add(topic)
        features = extract.describe(part['body'])
        duplicate = known.get((topic, part['hash']))
        kind, prev = ('重复', duplicate) if duplicate else extract.compare(features, by_topic[topic])
        held = [r for r in active if extract.compare(features, (r,))[0] == '冲突']
        unresolved = duplicate and duplicate.get('kind') == '冲突' and duplicate['state'] in ('待审核','已采纳')
        if held or unresolved:
            kind = '冲突'
            duplicate = None
        state = '重复' if duplicate else '仅索引' if len(part['body']) > 6000 else '待审核'
        rid = c.execute("""INSERT INTO wiki_entry(topic,ref,version,ord,page,section,paragraph,path,body,
             digest,kind,previous,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             (topic,ref,ver,index,part['page'],part['section'],part['paragraph'],part['path'],part['body'],
              part['hash'],kind,prev and prev['id'],state,now,now)).lastrowid
        known.setdefault((topic, part['hash']), {'id': rid})
        c.executemany('INSERT OR IGNORE INTO wiki_impact VALUES(?,?,?)',
                      ((rid, r['id'], r['version']) for r in held))
        if unresolved:
            c.execute("""INSERT OR IGNORE INTO wiki_impact(entry,item,version)
                         SELECT ?,item,version FROM wiki_impact WHERE entry=?""", (rid,prev['id']))
        if prev and prev.get('ref') and kind != '重复':
            c.execute("""INSERT OR IGNORE INTO wiki_impact(entry,item,version)
                 SELECT ?,k.id,x.version FROM knowledge_item k JOIN knowledge_version x ON k.id=x.item
                 WHERE k.owner=? AND x.origin_ref=? AND json_extract(x.origin,'$.version')=?
                 AND x.reviewer IS NOT NULL AND (k.active=x.version OR k.head=x.version)""",
                 (rid, DOCTOR, prev['ref'], prev['version']))
    c.executemany('UPDATE wiki_topic SET updated=? WHERE id=?', ((now, t) for t in topics))


def initialize(c):
    """迁移只生成可重建的目录和待审记录，不修改任何审核版本。"""
    for row in rows(c, """SELECT f.ref,a.current FROM kb_file f JOIN asset a ON a.ref=f.ref
                         WHERE f.owner=? AND NOT f.disabled AND a.state='已就绪' ORDER BY f.rowid""", DOCTOR):
        refresh(c, row['ref'], row['current'])


def current_entry(s, rid):
    s.medical()
    q = COLUMNS + CURRENT + ' LEFT JOIN knowledge_item k ON k.id=w.item WHERE w.id=?'
    return found(one(s.db, q, s.owner, integer(rid)), '当前版本建议')


def view(c, entry):
    if entry['previous']:
        entry['previous'] = one(c, """SELECT w.id,w.ref,w.version,w.section,w.path,w.paragraph,w.page,w.body,
                                 v.title FROM wiki_entry w JOIN kb_version v ON w.ref=v.ref AND w.version=v.version
                                 WHERE w.id=?""", entry['previous'])
    entry['impact'] = rows(c, """SELECT i.item,i.version,v.title,v.body,v.source,v.patient IS NOT NULL AS patient,
              CASE WHEN k.active=i.version THEN '待复核' ELSE '已停用或已换版' END AS state
              FROM wiki_impact i JOIN knowledge_version v ON v.item=i.item AND v.version=i.version
              JOIN knowledge_item k ON k.id=v.item AND k.owner=? WHERE i.entry=?""", DOCTOR, entry['id'])
    if entry['state'] == '已采纳' and not entry['active']:
        entry['state'] = '已停用或已修订'
    entry.pop('digest')
    return entry


def board(s, d):
    s.medical()
    c = s.db
    group = integer(d['topic']) if d.get('topic') else None
    ref = text(d.get('ref', ''), '文件编号', 60, True)
    query = text(d.get('q',''), '搜索', 160, True).casefold()
    state = choice(d.get('state','全部'), ('全部','待审核','已采纳','已拒绝','冲突','重复'), '筛选')
    offset = integer(d.get('offset', 0), 0, 10000000, '起始位置')
    topics, links = {}, defaultdict(set)
    for t in rows(c, """SELECT t.id,t.title,t.revision,t.updated,w.ref,w.version,count(*) AS entries,
             sum(w.state='待审核') AS pending,sum(w.state='待审核' AND w.kind='冲突') AS conflicts """
                  + CURRENT + ' GROUP BY t.id,w.ref ORDER BY t.updated DESC,t.id', s.owner):
        item = topics.setdefault(t['id'], dict(id=t['id'], title=t['title'], revision=t['revision'],
                          updated=t['updated'], source_count=0, entries=0, pending=0, conflicts=0))
        item['source_count'] += 1
        for k in ('entries','pending','conflicts'):
            item[k] += t[k]
        links[t['ref']].add(t['id'])
    connected = defaultdict(set)
    for ids in links.values():
        for tid in ids:
            connected[tid].update(x for x in sorted(ids)[:12] if x != tid)
    for tid, t in topics.items():
        t['links'] = [{'id': x, 'title': topics[x]['title']} for x in sorted(connected[tid])[:8]]
    filters = " LEFT JOIN knowledge_item k ON k.id=w.item WHERE (? IS NULL OR w.topic=?) AND (?='' OR w.ref=?)"
    filters += " AND (?='' OR instr(lower(t.title||w.path||v.title||w.body),?))"
    values = [s.owner, group, group, ref, ref, query, query]
    if state != '全部':
        filters += " AND w.kind=? AND w.state='待审核'" if state == '冲突' else ' AND w.state=?'
        values.append(state)
    count = scalar(c, 'SELECT count(*) ' + CURRENT + filters, *values)
    result = rows(c, COLUMNS + CURRENT + filters + """ ORDER BY (w.state='待审核') DESC,
                  (w.kind='冲突') DESC,w.created DESC,w.ref,w.ord LIMIT 30 OFFSET ?""", *values, offset)
    warnings = rows(c, """SELECT a.title,s.warning FROM wiki_scan s JOIN asset a ON a.ref=s.ref
                  AND a.current=s.version WHERE s.warning!='' AND a.state='已就绪'""")
    return dict(topics=list(topics.values()),changes=[view(c,x) for x in result],
                count=count,offset=offset,warnings=warnings,
                kinds=knowledge.KINDS, conditions=knowledge.CONDITIONS)


def history(s, d):
    s.medical()
    require(not d)
    return rows(s.db, '''SELECT x.id,x.action,x.created,x.reason AS detail,x.actor,t.title,w.ref,
                     w.version,w.page,w.section,t.id AS topic
                     FROM wiki_action x JOIN wiki_topic t ON t.id=x.topic AND t.owner=?
                     LEFT JOIN wiki_entry w ON w.id=x.entry ORDER BY x.id DESC LIMIT 300''', s.owner)


def candidate_fields(c, row):
    fields = extract.suggest(row['topic_title'], row['body'])
    # 同一文件另一段的例外也须带到审核卡。不能把无关数字或个人适用性推断成条件。
    notes = []
    for x in rows(c, """SELECT body,page FROM wiki_entry WHERE ref=? AND version=? AND id!=?
                       ORDER BY ord""", row['ref'],row['version'],row['id']):
        if re.search('例外|除外|另行|不适用|但若|除非|另需|须先|另作|不清晰|模糊|外院|院外|脚注', x['body']):
            notes.append(x)
    if notes:
        extra = ' '.join(dict.fromkeys(x['body'] for x in notes))
        if len(extra) <= 360 and fields['exceptions'] == '无':
            fields['exceptions'] = extra
        words = knowledge.parse_terms(fields['exclude'])
        for concept in (concepts.OUTSIDE, concepts.UNCLEAR, concepts.MISSED):
            if concept.matches(extra) and concept.name not in words:
                words.append(concept.name)
        fields['exclude'] = '、'.join(words)
    return fields, notes


def proposal(s, d, cfg):
    with s.db:
        s.db.execute('BEGIN')
        row = view(s.db, current_entry(s, d.get('id')))
        require(row['state'] == '待审核', '请重新打开待审核建议', 409)
        fields, notes = candidate_fields(s.db, row)
        private = knowledge.patient_identifiers(s.db)

    def safe(value):
        try:
            knowledge.guard_general(s.db, value, identifiers=private)
            return True
        except Fault:
            return False

    result = advice.organize(cfg, fields, safe)
    with s.db:
        s.db.execute('BEGIN')
        s.revalidate()
        require(row == view(s.db, current_entry(s, row['id'])), '资料已变化，请重新打开。', 409)
    return dict(result,row=row,notes=notes)


def review(s, d):
    def apply():
        c = s.db
        row = current_entry(s, d.get('id'))
        require(row['revision'] == integer(d.get('revision')), '建议已处理，请重新核对。', 409)
        action = choice(d.get('action'), ('adopt','reject','disable'), '审核操作')
        reason = text(d.get('reason',''), '处理说明', 500, True)
        now = stamp()
        item, edition = row['item'], row['edition']
        if action == 'disable':
            require(row['state'] == '已采纳' and row['active'], '该条目已变化，请核对新版本。', 409)
            knowledge.stop(c, knowledge.item(s, {'id': item}), reason or '从主题停用')
            state = '已停用'
        else:
            require(row['state'] == '待审核', '仅待审核建议可以处理。', 409)
            state = '已拒绝'
            if action == 'adopt':
                edits = d.get('fields', {})
                require(isinstance(edits, dict) and set(edits) <= set(ALLOWED), '只能保存医生本人使用的内容')
                fields, notes = candidate_fields(c, row)
                fields.update(edits)
                fields['title'] = text(fields.get('title'), '标题', 200)
                fields['body'] = text(fields.get('body'), '通用内容', 6000)
                if 'keywords' not in edits or not edits['keywords']:
                    fields['keywords'] = extract.terms(fields['title'], fields['body'])
                if row['kind'] == '冲突':
                    require(reason, '请注明采纳依据或适用场景的差异。')
                if notes and fields['exceptions'] == '无':
                    require(reason, '原文另有例外，请核对适用范围或说明不适用的原因。')
                fields.update(review=True, approved=False,
                              source=f"{row['filename']} · v{row['version']} · 第 {row['page']} 页区 · 第 {row['paragraph']} 段",
                              origin=dict(ref=row['ref'], version=row['version'], page=row['page'],
                                          section=row['section'], paragraph=row['paragraph']))
                saved = knowledge.save_version(s, fields)
                state, item, edition = '已采纳', saved['id'], saved['version']
        c.execute("""UPDATE wiki_entry SET revision=revision+1,state=?,item=?,edition=?,updated=?
                     WHERE id=?""", (state, item, edition, now, row['id']))
        c.execute('UPDATE wiki_topic SET updated=? WHERE id=?', (now, row['topic']))
        c.execute("""INSERT INTO wiki_action(entry,topic,action,actor,created,reason) VALUES(?,?,?,?,?,?)""",
                  (row['id'],row['topic'],state,knowledge.actor(c),now,reason))
        return dict(id=row['id'],state=state,item=item,version=edition,revision=row['revision']+1)
    return confirmed_write(s, 'wiki-review', d, apply)


def rename(s, d):
    def apply():
        t = found(one(s.db, 'SELECT * FROM wiki_topic WHERE owner=? AND id=?',
                      s.owner,integer(d.get('id'))), '主题')
        require(integer(d.get('revision')) == t['revision'], '主题已变化，请重新核对。', 409)
        title = text(d.get('title'), '主题名', 160)
        knowledge.guard_general(s.db, title)
        require(not scalar(s.db, 'SELECT 1 FROM wiki_topic WHERE owner=? AND id!=? AND (key=? OR title=?)',
                           s.owner,t['id'],extract.canonical(title),title), '已有同名主题')
        now = stamp()
        s.db.execute('UPDATE wiki_topic SET title=?,updated=?,revision=revision+1 WHERE id=?', (title,now,t['id']))
        s.db.execute('INSERT INTO wiki_action(topic,action,actor,created,reason) VALUES(?,?,?,?,?)',
                     (t['id'],'修订主题',knowledge.actor(s.db),now,title))
        return {'id':t['id'],'title':title}
    return confirmed_write(s, 'wiki-rename', d, apply)
