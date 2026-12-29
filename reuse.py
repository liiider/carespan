"""改稿只留在原个案。只有明确另存、核对与审核后才创建独立通用版本。"""
import json
import re
import unicodedata

import drafts
import knowledge
from catalog import one, rows, scalar
from core import Fault, choice, confirmed_write, require, stamp

ACTIONS = {'reply': '常用回复', 'experience': '个人经验', 'update': '更新经验', 'preference': '工作偏好'}
DETAIL = re.compile(
    r'\d|[〇零一二三四五六七八九十]+[号年月日点楼层室床栋周岁]|(?:星期|周)[一二三四五六日天]|'
    r'[今明昨后前]天|下周|本周|上周|上午|下午|今晚|住址|地址|身份证|手机号|电话号|微信号|病历号|'
    r'楼|单元|病房|床位|文件名|照片名|回执号|档案号|https?://|[\\/＠@]|原话|您的|给您|您于|您在|'
    r'这位患者|本例|本次患者|我已|已预约|已收到您|实际测量|专属安排|您[的好本明今]|请于|您到|您来|您下|'
    r'明早|今早|明晚|这周|下星期|下个月|下月|月底|病区|诊室|门牌|街道|小区|号房|家属姓名|[小老][\u4e00-\u9fff]同学',
    re.I)
SPLIT = re.compile(r'[^。！？；!?\n]+[。！？；!?]?')
ALLOWED = ('title', 'body', 'applies', 'exceptions', 'limits', 'keywords', 'exclude', 'group',
           'patient_title', 'patient_body', 'patient_source')


def pieces(value):
    return [x.strip() for x in SPLIT.findall(value) if x.strip()]


def private_phrases(draft):
    facts = json.loads(draft['facts'])
    strings = []
    for r in [facts.get('本次待办', {}), *facts['近期病程'], *facts['未解决事项']]:
        strings.extend([r.get('患者转交原话'), r.get('患者确认摘要'), r.get('提交摘要')])
        strings.extend(x['选择'] for x in r.get('患者作答', []))
    for v in facts['随访记录']:
        strings.extend((v['原文'], v['核对依据']))
    for v in facts['监测序列']:
        strings.extend((v['未测原因'], v['依据']))
    if isinstance(facts['个人随访安排'], list):
        strings.extend(v['content'] for v in facts['个人随访安排'])
    # 不将原文片段、具体安排或原始反馈复制进另一条目的任一手填字段。
    strings.extend(v['医生回复'] for v in facts['对应反馈'])
    result = set()
    for raw in strings:
        if not raw:
            continue
        for phrase in re.split(r'[，。；？！\n,;!?]', str(raw)):
            phrase = knowledge.normalized(phrase)
            if len(phrase) >= 6:
                result.update(phrase[n:n+6] for n in range(len(phrase)-5))
    return result


def safe_phrase(c, value, phrases, identifiers):
    v = unicodedata.normalize('NFKC', value)
    generic = knowledge.normalized(v)
    if DETAIL.search(v) or any(generic[i:i+6] in phrases for i in range(len(generic)-5)):
        return False
    try:
        knowledge.guard_general(c, value, identifiers=identifiers)
    except Fault:
        return False
    return True


def resolve(s, d):
    s.medical()
    mode = choice(d.get('action'), ACTIONS, '另存方式')
    args = dict(id=d.get('draft'), eid=d.get('eid'), version=d.get('version'))
    row = drafts.read(s, args, active=True)
    require(row['version'] > 1, '请先修改本次草稿', 409)
    c = s.db
    current = drafts.current_edit(c, row)
    original = one(c, 'SELECT * FROM assist_edit WHERE draft=? AND version=1', row['id'])
    require(any(original[k] != current[k] for k in ('reply', 'plan')), '请先补充通用做法', 409)
    target = None
    if mode == 'update' or (mode == 'preference' and d.get('item')):
        target = knowledge.checked_item(s, {'id': d.get('item'), 'revision': d.get('revision')})
        require(target['active'] and target['head'] == target['active'], '请先核对条目最新版本', 409)
        old = knowledge.unpack(one(c, 'SELECT * FROM knowledge_version WHERE item=? AND version=?',
                                   target['id'], target['active']))
        require(old['kind'] == ('experience' if mode == 'update' else 'preference') and
                not old['expired'] and not old['origin'], '请选择有效的同类手工条目', 409)
        target['fields'] = old
    else:
        require(not d.get('item'), '请确认新建或修订')
    require(drafts.snapshot(s, row)['hash'] == row['current_hash'], drafts.STALE, 409)
    return row, current, original, mode, target


def preview(s, d):
    return candidate(s, *resolve(s, d))


def candidate(s, row, edit, original, mode, target):
    phrases = private_phrases(row)
    identifiers = knowledge.patient_identifiers(s.db)
    removed, safe = 0, []
    for k in ('reply', 'plan'):
        if edit[k] == original[k]:
            continue
        prior = {knowledge.normalized(x) for x in pieces(original[k])}
        for sentence in pieces(edit[k]):
            if knowledge.normalized(sentence) in prior:
                continue
            if safe_phrase(s.db, sentence, phrases, identifiers):
                safe.append(sentence)
            else:
                removed += 1
    return dict(body='\n'.join(dict.fromkeys(safe))[:6000], removed=removed,
                kind='experience' if mode == 'update' else mode, previous=target and target['fields'])


def save(s, d):
    return confirmed_write(s, 'reuse-save', d, lambda: approve(s, d))


def approve(s, d, context=None):
    require(d.get('reviewed') is True, '请确认已去除个案信息并审核通用内容')
    row, edit, _, mode, target = context or resolve(s, d)
    c = s.db
    require(not scalar(c, """SELECT 1 FROM reuse_event WHERE draft=? AND edit=? AND action=?
                     AND (? IS NULL OR item=?)""", row['id'], edit['version'], mode, d.get('item'), d.get('item')),
            '这次修订已另存，请到知识与经验中查阅', 409)
    fields = d.get('fields')
    require(isinstance(fields, dict), '请核对通用内容')
    kind = 'experience' if mode == 'update' else mode
    require(fields.get('kind') == kind, '另存类别不一致')
    version = {k: fields[k] for k in (*ALLOWED, 'when', 'unless', 'expires', 'program', 'approved') if k in fields}
    phrases = private_phrases(row)
    identifiers = knowledge.patient_identifiers(c)
    for key in ALLOWED:
        if key in fields:
            require(isinstance(fields[key], str) and safe_phrase(c, fields[key], phrases, identifiers),
                    '可能还含个案原话、号码、地点或个人安排，请改为不带个案信息的通用表述')
    version.update(kind=kind, review=True, source='医生改稿后独立复核')
    if target:
        version.update(id=target['id'], revision=target['revision'])
    saved = knowledge.save_version(s, version)
    if not target:
        # 本人刚刚从本稿独立批准的新增条目不倒灌原稿。旧依据仍全部有效，才保留继续办理的机会。
        now = drafts.snapshot(s, row)
        active = {(x['ref'], x['version']) for x in now['knowledge']}
        before = {(x['ref'], x['version']) for x in json.loads(row['basis'])['knowledge']}
        if not now['conflict'] and before <= active:
            c.execute('UPDATE assist_draft SET current_hash=? WHERE id=?', (now['hash'], row['id']))
    c.execute("""INSERT INTO reuse_event(draft,edit,action,item,version,created,actor) VALUES(?,?,?,?,?,?,?)""",
              (row['id'], edit['version'], mode, saved['id'], saved['version'], stamp(), knowledge.actor(c)))
    return saved
