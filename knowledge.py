"""一位医生一个工作库。仅当前审核版本进入检索，患者另行取独立的批准文本。"""
import hashlib
import json
import re
import unicodedata

import concepts
import course
from catalog import index_text, j, one, rows, scalar, search
from core import (DOCTOR, DOCTOR_DEFAULTS, choice, confirmed_write, date_string, day, found, hydrate,
                  integer, require, stamp, text)

KINDS = {
    'guideline': '公共指南', 'standard': '标准', 'research': '公开论文', 'literature': '专业文献',
    'paper': '个人论文', 'slides': '课件', 'note': '个人笔记', 'experience': '临床经验',
    'article': '患教说明', 'reply': '常见问题与回复', 'preference': '工作偏好', 'rule': '专科随访规则',
}
PROFESSIONAL = ('guideline', 'standard', 'research', 'literature')
CONDITIONS = {'all': '不限', 'report': '有报告原件', 'no_report': '尚无报告原件',
              'reading': '有监测数据', 'missing': '监测有缺项', 'plan': '已有随访安排', 'no_plan': '暂无随访安排'}
ACTIVE = """SELECT k.id,k.owner,k.head,k.active,k.revision,k.updated,v.* FROM knowledge_item k
            JOIN knowledge_version v ON v.item=k.id AND v.version=k.active WHERE k.owner=?"""
# 患者路径不读医生标题、正文、原文链接或说明字段。条件仅用于服务端的适用判定。
PERMITTED = """SELECT k.id,v.item,v.version,v.kind,NULL AS origin,v.patient,
        json_object('keywords',json_extract(v.scope,'$.keywords'),'exclude',json_extract(v.scope,'$.exclude'),
                    'group',json_extract(v.scope,'$.group'),'expires',json_extract(v.scope,'$.expires'),'program',json_extract(v.scope,'$.program'),
                    'when',json_extract(v.scope,'$.when'),'unless',json_extract(v.scope,'$.unless')) AS scope
        FROM knowledge_item k JOIN knowledge_version v ON v.item=k.id AND v.version=k.active
        WHERE k.owner=? AND v.reviewer IS NOT NULL AND v.patient IS NOT NULL AND v.kind!='preference'
        AND (coalesce(json_extract(v.scope,'$.program'),'')='' OR json_extract(v.scope,'$.program')=?)
        AND (coalesce(json_extract(v.scope,'$.expires'),'')='' OR json_extract(v.scope,'$.expires')>=?)"""
PRIVATE = re.compile(r'(?:1[3-9](?:[\s-]*\d){9}|\d{17}[\dXx]|[\w.+-]+@[\w.-]+\.\w+|\bCS-[A-Z0-9]{6}\b|'
                     r'(?:病历号|院内号|住院号|MRN)\s*[：:]?\s*[A-Z0-9_-]+|'
                     r'\.(?:pdf|png|jpg|jpeg|heic)(?:\W|$)|/(?:t|invite)/[\w-]+)', re.I)


CREDENTIAL = re.compile(r'(?:\bsk-[\w-]{12,}|(?:api[_-]?key|secret[_-]?key|password|access[_-]?token|'
                        r'私钥|登录密码|接口密钥|授权令牌)\s*["\x27]?\s*[:=]\s*\S+|'
                        r'\bBearer\s+[\w./+-]{6,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)',re.I)


def actor(c):
    return scalar(c, "SELECT value FROM meta WHERE key='doctor_name'") or DOCTOR_DEFAULTS['doctor_name']


def normalized(value):
    return re.sub(r'[\s，。？！、,?!·《》“”"「」]+', '', unicodedata.normalize('NFKC', value).lower())


def patient_identifiers(c):
    return {normalized(field) for person in rows(c, 'SELECT name,phone,mrn,code FROM member')
            for field in person.values() if field and len(field) > 1 and normalized(field)}


def guard_general(c, *fields, identifiers=None):
    """挡住已知个案标识，不能替代医生逐字审阅。"""
    value = unicodedata.normalize('NFKC', '\n'.join(fields))
    message = '仍含可能识别个案的信息，请去除姓名、号码、原件名和个人链接后再保存'
    require(not PRIVATE.search(value), message)
    require(not CREDENTIAL.search(value), '内容可能含登录或接口凭证，请移除后再操作。')
    compact = normalized(value)
    known = patient_identifiers(c) if identifiers is None else identifiers
    require(not any(token in compact for token in known), message)


def read_origin(c, data):
    if not data:
        return None
    require(isinstance(data, dict), '请核对原资料')
    ref = text(data.get('ref'), '资料编号', 60)
    a = found(one(c, 'SELECT * FROM asset WHERE ref=?', ref), '资料')
    ver = integer(data.get('version'))
    require(a['current'] == ver and a['state'] in ('已发布', '已就绪'), '资料已变化，请重新选择当前版本', 409)
    page = integer(data.get('page', 1))
    if a['kind'] == 'literature':
        body = scalar(c, 'SELECT body FROM page WHERE ref=? AND page=?', ref, page)
    else:
        require(a['kind'] == 'article' and page == 1, '请选择已发布的文章或已就绪的文献')
        body = scalar(c, 'SELECT content FROM edition WHERE ref=? AND ver=?', ref, ver)
    require(body and body.strip(), '该页没有可核对的正文')
    checksum = hashlib.sha256(body.encode()).hexdigest()
    require(data.get('checksum', checksum) == checksum, '原文已变化，请重新核对', 409)
    pointer = dict(ref=ref, title=a['title'], kind=a['kind'], version=ver, page=page, excerpt=body[:6000],
                   checksum=checksum, chars=len(body))
    if data.get('section') is not None:
        section = integer(data['section'])
        position = integer(data.get('paragraph'))
        row = found(one(c, """SELECT path,body FROM wiki_entry WHERE ref=? AND version=? AND page=?
                           AND section=? AND paragraph=?""", ref,ver,page,section,position), '原文段落')
        pointer.update(section=section,paragraph=position,path=row['path'],excerpt=row['body'][:6000],
                       chars=len(row['body']))
    return pointer


def unpack(v):
    hydrate(v, 'scope', 'origin', 'patient')
    v.update(v.pop('scope'))
    v['approved'] = bool(v['patient'])
    v['expired'] = bool(v['expires'] and v['expires'] < day())
    return v


def item(s, d):
    s.medical()
    return found(one(s.db, 'SELECT * FROM knowledge_item WHERE id=? AND owner=?',
                     integer(d.get('id')), s.owner), '条目')


# 冲突处理中，患者端不取有关批准正文。医生能看到同一项的暂停原因。
HOLDS = """SELECT i.item,i.version FROM wiki_impact i JOIN wiki_entry w ON w.id=i.entry
          JOIN kb_file f ON f.ref=w.ref AND f.disabled=0
          JOIN asset a ON a.ref=w.ref AND a.current=w.version AND a.state='已就绪'
          WHERE w.kind='冲突' AND w.state IN ('待审核','已采纳','仅索引')"""


def has_review(c):
    return scalar(c, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='wiki_impact'")


def held_versions(c):
    return {tuple(x) for x in c.execute(HOLDS)} if has_review(c) else set()


def detail(s, d):
    k = item(s, d)
    k['held'] = (k['id'], k['active']) in held_versions(s.db)
    k['versions'] = [unpack(v) for v in rows(s.db, """SELECT * FROM knowledge_version
                       WHERE item=? ORDER BY version DESC""", k['id'])]
    k['actions'] = rows(s.db, 'SELECT * FROM knowledge_action WHERE item=? ORDER BY id DESC', k['id'])
    k['usage'] = rows(s.db, """SELECT r.version,count(DISTINCT r.draft) AS drafts,
        count(DISTINCT u.draft) AS applied,
        count(DISTINCT CASE WHEN v.reply!=b.reply AND u.part='reply' THEN u.draft END) AS revised
        FROM draft_reference r LEFT JOIN assist_use u ON u.draft=r.draft
        LEFT JOIN assist_edit v ON v.draft=u.draft AND v.version=u.version
        LEFT JOIN assist_edit b ON b.draft=r.draft AND b.version=1 WHERE r.item=? GROUP BY r.version""", k['id'])
    k['origins'] = rows(s.db, """SELECT e.version,e.draft,e.edit,a.eid FROM reuse_event e
                    JOIN assist_draft a ON a.id=e.draft AND a.owner=? WHERE e.item=?""", s.owner, k['id'])
    return k


def listing(s, d):
    s.medical()
    q = text(d.get('q', ''), '搜索词', 200, True).lower()
    items = []
    held = held_versions(s.db)
    for r in rows(s.db, """SELECT k.id,k.active,k.revision,k.head,k.updated,v.title,v.kind,v.scope,v.body,
          a.patient IS NOT NULL AS approved,a.scope AS current_scope,a.title AS current_title,
          v.reviewer IS NULL AS draft,v.origin_ref IS NOT NULL AS linked
          FROM knowledge_item k JOIN knowledge_version v ON v.item=k.id AND v.version=k.head
          LEFT JOIN knowledge_version a ON a.item=k.id AND a.version=k.active
          WHERE k.owner=? AND instr(lower(v.title||v.body||v.source||v.scope||coalesce(a.title,'')||
          coalesce(a.body,'')||coalesce(a.patient,'')),?) ORDER BY k.updated DESC,k.id DESC""", s.owner, q):
        r.update(json.loads(r.pop('scope')))
        active_scope = json.loads(r.pop('current_scope') or '{}')
        r['expired'] = bool(active_scope.get('expires') and active_scope['expires'] < day())
        r['held'] = (r['id'], r['active']) in held
        r['preview'] = r.pop('body')[:120]
        items.append(r)
    return dict(items=items, kinds=KINDS, conditions=CONDITIONS)


def parse_terms(value):
    return list(dict.fromkeys(t.strip() for t in re.split(r'[\n,，、;；|]+', value) if normalized(t)))


def validate(c, d):
    review = d.get('review')
    approved = d.get('approved', False)
    require(isinstance(review, bool) and isinstance(approved, bool), '请核对审核与使用范围')
    kind = choice(d.get('kind'), KINDS, '类别')
    title = text(d.get('title'), '标题', 200)
    body = text(d.get('body'), '医生要点', 6000)
    source = text(d.get('source', ''), '出处或出版信息', 400, not review)
    origin = read_origin(c, d.get('origin'))
    scope = {}
    for k, label, maximum in [('applies', '适用范围', 400), ('exceptions', '例外情况', 400),
                              ('limits', '使用限制', 400), ('keywords', '问题关键词', 300),
                              ('exclude', '例外关键词', 300), ('group', '互斥主题', 80), ('program', '限定方案', 60)]:
        scope[k] = text(d.get(k, ''), label, maximum, not review or k not in ('applies', 'exceptions', 'limits'))
    if scope['program']:
        require(scalar(c, 'SELECT 1 FROM program WHERE ref=? AND archived=0', scope['program']), '方案不存在或已归档')
    scope['when'] = choice(d.get('when', 'all'), CONDITIONS, '适用条件')
    scope['unless'] = choice(d.get('unless', 'all'), CONDITIONS, '排除条件')
    require(scope['when'] == 'all' or scope['when'] != scope['unless'], '适用条件不能同时为排除条件')
    scope['expires'] = date_string(d['expires']) if d.get('expires') else ''
    require(not review or not scope['expires'] or scope['expires'] >= day(), '有效期已过，请修改后审核')
    words = parse_terms(scope['keywords'])
    require(not review or kind == 'preference' or words, '请填写能识别同类问题的关键词')
    require(all(len(normalized(x)) >= 2 for x in words), '问题关键词至少两个字')
    if review and scope['exceptions'] not in ('无', '暂无', '无特殊例外'):
        require(parse_terms(scope['exclude']) or scope['unless'] != 'all', '请为例外补充排除条件或例外关键词')
    patient = None
    if approved:
        require(kind != 'preference', '工作偏好仅供医生使用')
        patient = {k: text(d.get('patient_' + k), label, size) for k, label, size in
                   [('title', '患者看到的标题', 100), ('body', '患者可读说明', 1500), ('source', '患者可见出处', 120)]}
    guard_general(c, title, body, source, *(scope[x] for x in ('applies', 'exceptions', 'limits', 'keywords', 'exclude', 'group')),
                  *(patient or {}).values(), (origin or {}).get('excerpt', ''))
    return review, kind, title, body, source, scope, origin, patient


def checked_item(s, d):
    k = item(s, d)
    require(k['revision'] == integer(d.get('revision')), '已有更新，请重新打开核对', 409)
    return k


def remove_index(c, kid):
    c.execute("DELETE FROM chunks WHERE kind='personal' AND ref=?", (str(kid),))


def save_version(s, d):
    s.medical()
    c = s.db
    now, name = stamp(), actor(c)
    if d.get('id') is not None:
        k = checked_item(s, d)
    else:
        k = dict(id=c.execute('INSERT INTO knowledge_item(owner,created,updated) VALUES(?,?,?)',
                              (s.owner, now, now)).lastrowid, revision=0, head=0, active=None)
    review, kind, title, body, source, scope, origin, patient = validate(c, d)
    kid, version = k['id'], k['head'] + 1
    c.execute("""INSERT INTO knowledge_version(item,version,kind,title,body,scope,source,origin_ref,origin,patient,
                 author,created,reviewer,reviewed) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (kid, version, kind, title, body, j(scope), source, origin and origin['ref'], origin and j(origin),
               patient and j(patient), name, now, name if review else None, now if review else None))
    active = version if review else k['active']
    c.execute('UPDATE knowledge_item SET head=?,active=?,revision=revision+1,updated=? WHERE id=?',
              (version, active, now, kid))
    c.execute('INSERT INTO knowledge_action(item,version,action,actor,created) VALUES(?,?,?,?,?)',
              (kid, version, '审核启用' if review else '保存草稿', name, now))
    if review:
        remove_index(c, kid)
        index_text(c, 'personal', str(kid), version, title, '1', scope['keywords'] + '\n' + body)
    return dict(id=kid, version=version, active=active, revision=k['revision'] + 1)


def save(s, d):
    return confirmed_write(s, 'knowledge-save', d, lambda: save_version(s, d))


def stop(c, k, reason):
    now = stamp()
    c.execute('UPDATE knowledge_item SET active=NULL,revision=revision+1,updated=? WHERE id=?', (now, k['id']))
    c.execute('INSERT INTO knowledge_action(item,version,action,actor,created,reason) VALUES(?,?,?,?,?,?)',
              (k['id'], k['active'], '停用', actor(c), now, reason))
    remove_index(c, k['id'])
    return {'id': k['id'], 'revision': k['revision'] + 1}


def disable(s, d):
    def execute():
        k = checked_item(s, d)
        require(k['active'], '当前没有启用版本', 409)
        return stop(s.db, k, text(d.get('reason'), '停用原因', 300))
    return confirmed_write(s, 'knowledge-disable', d, execute)


def invalidate(c, ref):
    for k in rows(c, ACTIVE + ' AND v.origin_ref=?', DOCTOR, ref):
        stop(c, k, '原资料已更新、归档或重新解析，需重新核对')


def facts(c, e):
    if not e:
        return set()
    eid = e['id']
    report = scalar(c, """SELECT 1 FROM document d JOIN attachment a ON a.id=d.file AND a.eid=d.eid
                         WHERE d.eid=? AND d.kind='报告' LIMIT 1""", eid)
    plan = scalar(c, "SELECT 1 FROM followup_plan WHERE eid=? AND member=? AND state='待发起'", eid, e['member'])
    result = {'report' if report else 'no_report', 'plan' if plan else 'no_plan'}
    for r in rows(c, """SELECT DISTINCT r.value IS NULL AS missing FROM reading r WHERE r.eid=?
                      AND r.category!='AI 提取待核对' AND NOT EXISTS(SELECT 1 FROM reading n
                      WHERE n.previous=r.id AND n.eid=r.eid)""", eid):
        result.add('missing' if r['missing'] else 'reading')
    if 'reading' not in result and course.note_values(c, eid, timed_only=True):
        result.add('reading')
    return result


def match_reason(v, e, checks, q):
    if v['expired']:
        return '已过有效期'
    # 归档只阻止新入组，现有在管关系仍使用原方案。停用知识有独立的操作。
    if v['program'] and (not e or e['program'] != v['program']):
        return '限定方案不符'
    if v['when'] != 'all' and v['when'] not in checks:
        return '不满足“' + CONDITIONS[v['when']] + '”'
    if v['unless'] in checks:
        return '符合排除条件“' + CONDITIONS[v['unless']] + '”'
    if any(concepts.excluded(normalized(word), q) for word in parse_terms(v['exclude'])):
        return '命中例外关键词'
    return ''


def citation(v, patient):
    if patient:
        p = v['patient']
        return dict(kind='personal', title=p['title'], version=v['version'], source=p['source'], body=p['body'])
    return dict(kind='personal', ref=str(v['item']), version=v['version'], title=v['title'], body=v['body'],
                source=v['source'], category=v['kind'], applies=v['applies'], exceptions=v['exceptions'],
                limits=v['limits'], origin={k: val for k, val in (v['origin'] or {}).items() if k != 'excerpt'})


def select(s, e, question, *, audience=None, public_only=False, drafting=False, ignore=(), circumstances=''):
    """条件先于排序。未授权内容不返回标题或排除原因。排序不是授权依据。"""
    if not s.doctor and s.bound_member is None:
        return dict(refs=[], skipped=[], conflict=False)
    if e:
        e = s.enrollment(e['id'])
    else:
        s.medical()
    patient = not s.doctor or audience == 'patient'
    sql = PERMITTED if patient else ACTIVE + ' AND v.reviewer IS NOT NULL'
    blocked = set()
    if has_review(s.db):
        if patient:
            sql += ' AND (v.item,v.version) NOT IN (' + HOLDS + ')'
        else:
            blocked = held_versions(s.db)
    items = rows(s.db, sql, DOCTOR, e['program'] if e else None, day()) if patient else rows(s.db, sql, DOCTOR)
    if not items:
        return dict(refs=[], skipped=[], conflict=False)
    checks = facts(s.db, e)
    q = normalized(question)
    results, skipped, groups = [], [], {}
    excluded = False
    # 患者不使用医生正文做排序，避免内部内容影响匹配。
    hits = [] if patient else search(s.db, question, ['personal'], limit=30)
    ranks = {hit['ref']: n for n, hit in enumerate(hits)}
    for raw in items:
        v = unpack(raw)
        if v['id'] in ignore or (public_only and v['kind'] not in PROFESSIONAL):
            continue
        words = parse_terms(v['keywords'])
        score = sum(len(normalized(x)) for x in words if normalized(x) in q)
        if not score and not (not words and v['kind'] == 'preference' and
                              (drafting or re.search('起草|草拟|回复|偏好|工作习惯', question))):
            continue
        reason = match_reason(v, e, checks, q + normalized(circumstances))
        if reason:
            if not patient:
                skipped.append(dict(title=v['title'], version=v['version'], ref=str(v['id']), reason=reason))
            elif reason=='命中例外关键词' or reason.startswith('符合排除条件'):
                excluded = True
            continue
        ref = citation(v, patient)
        if (v['id'], v['version']) in blocked:
            ref['conflict'] = True
        group = normalized(v['group'])
        if not group and v['kind'] in ('rule', 'reply'):
            group = v['kind'] + '|' + '|'.join(sorted(map(normalized, words)))
        if group:
            groups.setdefault(group, []).append(ref)
        rank = ranks.get(str(v['id']), 100)
        results.append((ref, score, rank, v['id']))
    conflict = any(r[0].get('conflict') for r in results)
    for siblings in groups.values():
        if len({normalized(r['body']) for r in siblings}) > 1:
            conflict = True
            for r in siblings:
                r['conflict'] = True
    if conflict and patient:
        return dict(refs=[], skipped=[], conflict=True)
    if excluded and not s.doctor and not results:
        # 仅供受限咨询服务决定停查。不得暴露排除原因，也不改查其他病程栏目。
        return dict(refs=[], skipped=[], conflict=False, excluded=True)
    results.sort(key=lambda x: (not x[0].get('conflict'), x[0].get('category') != 'preference', -x[1], x[2], -x[3]))
    return dict(refs=[r[0] for r in results[:8]], skipped=skipped[:6], conflict=conflict)


def preview(s, d):
    s.medical()
    e = s.enrollment(d['eid']) if d.get('eid') else None
    return select(s, e, text(d.get('question'), '试问内容', 2000),
                  audience=choice(d.get('audience'), ('doctor', 'patient'), '取材范围'), drafting=True)


def excerpt(ref):
    origin = ref.get('origin')
    source = ref['title'] + f" v{ref['version']} · " + ref['source']
    if origin:
        source += f" · {origin['title']} v{origin['version']}"
        if origin['kind'] == 'literature':
            source += f" 第 {origin['page']} 页区"
    out = {'来源': source, '正文': ref['body']}
    if ref.get('category'):
        out.update(类别=KINDS[ref['category']], 适用=ref['applies'], 例外=ref['exceptions'], 限制=ref['limits'])
    if ref.get('conflict'):
        out['有冲突'] = '同一主题存在不同说明，请并列差异，交医生核对'
    return out
