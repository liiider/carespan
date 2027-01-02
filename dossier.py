"""按专科配置编译单入组指标、核查、文稿和档案。"""
import csv
import hashlib
import io
import json
import zipfile
import math
import re
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

from catalog import j, one, rows
from core import DOCTOR, Scope, day, found, integer, require, stamp, text


def card(key, label, aliases='', kind='value', specimen='', unit='', low=None, high=None, rules=None, ref=''):
    return dict(id=None, metric_key=key, label=label, aliases=aliases.split(), quantity_kind=kind,
                specimen=specimen, canonical_unit=unit, ref_low=low, ref_high=high, ref_text=ref,
                unit_rules=rules or {}, display_mode='trend', specialty='', is_custom=False, overridden=False)


_packages = json.loads(Path(__file__).with_name('clinical_templates.json').read_text(encoding='utf-8'))
DEFAULT_METRICS = {m['metric_key']: dict(m, id=None, is_custom=False, overridden=False)
                   for package in _packages.values() for m in package}


def list_metrics(s):
    s.medical()
    result = DEFAULT_METRICS.copy()
    for m in rows(s.db, 'SELECT * FROM metric_template WHERE owner=? AND active=1 ORDER BY id', s.owner):
        key = m['metric_key']
        m.update(aliases=json.loads(m.pop('aliases_json')), unit_rules=json.loads(m.pop('unit_rules_json')),
                 overridden=key in DEFAULT_METRICS, is_custom=key not in DEFAULT_METRICS)
        base = DEFAULT_METRICS.get(key,{})
        m.update(mapping_note=base.get('mapping_note',''),loinc=base.get('loinc',''), ucum=base.get('ucum','') if m['canonical_unit']==base.get('canonical_unit') else '')
        m['specialty'] = m['specialty'] or base.get('specialty','')
        result[key] = m
    return list(result.values())


def save_metric(s, d):
    s.medical()
    key = text(d.get('metric_key'), '指标键', 80)
    require('#' not in key, '指标键不能含 #')
    old = next((x for x in list_metrics(s) if x['metric_key']==key), card(key,''))
    m = dict(old, **d)
    for k in ('label','specialty','quantity_kind','specimen','canonical_unit','ref_text','display_mode'):
        m[k] = text(m[k], k, 200, k not in ('label','quantity_kind','display_mode'))
    require(isinstance(m['aliases'],list) and all(isinstance(a,str) and a.strip() for a in m['aliases']), '别名格式错误')
    if ('ref_low' in d or 'ref_high' in d) and 'ref_text' not in d:
        m['ref_text']=''
    if old['canonical_unit'] != m['canonical_unit']:
        for k in ('ref_low','ref_high','ref_text','unit_rules'):
            if k not in d:
                m[k] = card(key,'')[k]
    def number(v):
        return type(v) in (int,float) and math.isfinite(v)
    require(isinstance(m['unit_rules'],dict) and all(k and number(v) and v>0 for k,v in m['unit_rules'].items()), '换算系数无效')
    lo, hi = m['ref_low'], m['ref_high']
    require(all(v is None or number(v) for v in (lo,hi)) and (None in (lo,hi) or lo<=hi), '参考区间无效')
    now = stamp()
    s.db.execute("""INSERT INTO metric_template(owner,metric_key,specialty,label,aliases_json,quantity_kind,
        specimen,canonical_unit,unit_rules_json,ref_low,ref_high,ref_text,display_mode,is_custom,created,updated)
        VALUES(:owner,:metric_key,:specialty,:label,:aliases_json,:quantity_kind,:specimen,:canonical_unit,
        :unit_rules_json,:ref_low,:ref_high,:ref_text,:display_mode,:custom,:now,:now)
        ON CONFLICT(owner,metric_key) DO UPDATE SET active=1,specialty=:specialty,label=:label,
        aliases_json=:aliases_json,quantity_kind=:quantity_kind,specimen=:specimen,canonical_unit=:canonical_unit,
        unit_rules_json=:unit_rules_json,ref_low=:ref_low,ref_high=:ref_high,ref_text=:ref_text,
        display_mode=:display_mode,updated=:now""", dict(m, owner=s.owner,metric_key=key,custom=key not in DEFAULT_METRICS,
        aliases_json=j(m['aliases']), unit_rules_json=j(m['unit_rules']),now=now))
    return next(x for x in list_metrics(s) if x['metric_key']==key)


def delete_metric(s, metric_id):
    s.medical()
    require(s.db.execute('UPDATE metric_template SET active=0,updated=? WHERE owner=? AND id=?',
                         (stamp(),s.owner,integer(metric_id))).rowcount, '未找到指标',404)
    return dict(ok=True)


def index(catalog):
    return catalog if isinstance(catalog,dict) else {m['metric_key']:m for m in catalog}


def norm(v):
    return ''.join(unicodedata.normalize('NFKC',v or '').split()).casefold()


def enrich_field(item, catalog, envelope=None):
    cards = index(catalog)
    label = item.get('field_label') or item.get('label') or item.get('title') or ''
    raw = (item.get('field_key') or item.get('canonical_key') or label).split('#')[0]
    key = next((k for name in (label,raw) if name for k,m in cards.items()
                if norm(name) in map(norm,[k,m['label'],*m['aliases']])),raw)
    unit = norm(item.get('unit'))
    specimen = item.get('specimen') or (envelope or {}).get('specimen') or ''
    if key in ('albumin','urine_albumin_conc','urine_albumin_24h') or '尿白蛋白' in label or '尿微量白蛋白' in label:
        if unit=='mg/24h' or (not unit and '24' in specimen):
            key='urine_albumin_24h'
        elif unit=='mg/l':
            key='urine_albumin_conc'
        elif unit=='mg/g':
            key='uacr'
    m = cards.get(key, {})
    target = m.get('canonical_unit', '')
    factor = 1 if unit and unit==norm(target) else next(
        (v for u,v in m.get('unit_rules',{}).items() if norm(u)==unit),None)
    value = item.get('doctor_value')
    if value is None:
        value = item.get('value',item.get('candidate_value'))
    raw_number = str(value).strip()
    if unit=='%':
        raw_number = raw_number.removesuffix('%')
    n = None
    if target and factor and re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?',raw_number):
        number = float(raw_number)*factor
        if math.isfinite(number):
            n = float(f'{number:.15g}')
    flag = item.get('source_flag',item.get('abnormal_flag',''))
    if not flag and n is not None:
        lo, hi = m.get('ref_low'), m.get('ref_high')
        if lo is not None or hi is not None:
            flag = 'L' if lo is not None and n<lo else 'H' if hi is not None and n>hi else 'N'
    return dict(item, canonical_key=key,normalized_value=n,normalized_unit=target if n is not None else '',
                abnormal_flag=flag,specimen=specimen)


def compile_series(items, envelopes, catalog):
    cards = index(catalog)
    grouped = defaultdict(list)
    if isinstance(envelopes,list):
        envelopes = {e['attachment']:e for e in envelopes}
    for item in items:
        env = envelopes.get(item.get('attachment_id') or item.get('attachment'),{})
        x = enrich_field(item,cards,env)
        key = x['canonical_key']
        m = cards.get(key,{})
        specimen = x['specimen'] or m.get('specimen','')
        if specimen=='空腹静脉血':
            specimen='静脉血'
        try:
            x['exam_date'] = date.fromisoformat(item.get('exam_date',env.get('exam_date'))).isoformat()
        except (ValueError,TypeError):
            x['exam_date'] = None
        grouped[key,m.get('quantity_kind','value'),specimen].append((x,env))
    result = []
    for (key,kind,specimen), group in grouped.items():
        m = cards.get(key,card(key,key))
        points = sorted((x for x,_ in group),key=lambda x:x['exam_date'] or '9999')
        methods = {norm(x.get('method')) for x in points} - {''}
        notes = ' '.join(j(e.get('notes',e.get('notes_json',[]))) for _,e in group)
        reason = ''
        if len(methods)>1 or re.search('不可直接|不可比|不能直接|方法学差异|方法学不同|不宜直接',notes+''.join(methods)):
            reason='方法学差异或报告脚注提示不可直接比对'
        elif any(x['normalized_value'] is None for x in points):
            reason='数值不明确或单位无法安全换算'
        elif not specimen or specimen in ('未知','不详','未注明') or (
                m['specimen'] and ('尿' in specimen) != ('尿' in m['specimen'])) or (
                key.startswith('urine_albumin_') and ('24' in specimen)!=(kind=='mass_24h')):
            reason='标本缺失或与指标口径冲突'
        elif any(not x['exam_date'] for x in points):
            reason='缺少检查日'
        elif len({x['exam_date'] for x in points})<len(points):
            reason='同日多条候选，需核对'
        converted = any(norm(x.get('unit'))!=norm(m['canonical_unit']) for x in points)
        note = reason or ('已按标准换算系数对齐，原值保留' if converted else '同口径直接可比')
        delta, direction = None, ''
        summary = reason+'，暂不合并计算趋势' if reason else '仅一次测量'
        if not reason and len(points)>1:
            delta = round(points[-1]['normalized_value']-points[-2]['normalized_value'],12)
            direction = '上升' if delta>0 else '下降' if delta<0 else '持平'
            summary = f"较上次{direction} {abs(delta):g} {m['canonical_unit']}"
        result.append(dict(series_id=f'{key}:{kind}:{specimen}',canonical_key=key,label=m['label'],
            quantity_kind=kind,specimen=specimen,canonical_unit=m['canonical_unit'],ref_low=m['ref_low'],
            ref_high=m['ref_high'],ref_text=m['ref_text'],comparable=not reason,comparability_note=note,
            trend_summary=summary,delta=delta,direction=direction,chart_ready=delta is not None,points=points))
    return result


PAGES = """ FROM kb_file f JOIN kb_version v ON v.ref=f.ref AND v.version=f.head
    JOIN kb_page p ON p.ref=f.ref AND p.version=f.head
    WHERE f.owner=? AND f.disabled=0 AND v.state IN ('可查阅','部分可读')"""


def literature_catalog(s):
    s.medical()
    return rows(s.db, """SELECT 'L:'||f.ref||'@v'||f.head||':p'||p.page AS ref,v.title,p.page,
        count(*) OVER (PARTITION BY f.ref) AS pages""" + PAGES + ' ORDER BY f.ref,p.page',s.owner)


def read_literature_page(s, ref):
    s.medical()
    return found(one(s.db,"SELECT ? AS ref,v.title,p.page,p.body"+PAGES+
                     " AND 'L:'||f.ref||'@v'||f.head||':p'||p.page=?",ref,s.owner,ref),'文献页')


def search_literature(s, term):
    s.medical()
    return rows(s.db, """SELECT 'L:'||f.ref||'@v'||f.head||':p'||p.page AS ref,v.title""" + PAGES +
                " AND instr(lower(v.title||' '||p.body),?)>0 ORDER BY f.ref,p.page LIMIT 24",s.owner,term)

_CONFIG = {p.stem: json.loads(p.read_text(encoding='utf8'))
           for p in sorted(Path(__file__).with_name('clinical').glob('*.json'))}
RULES = _CONFIG.pop('checks')
OUTPUTS = _CONFIG.pop('outputs')
SPECIALTIES = _CONFIG


def specialty_for(c):
    item = c.execute("SELECT value FROM meta WHERE key='doctor_specialty'").fetchone()
    return item[0] if item and item[0] in SPECIALTIES else ''


def facts(c, eid):
    return rows(c, """SELECT f.*,e.entity_key,e.kind,e.label FROM clinical_fact f
        LEFT JOIN clinical_entity e ON e.id=f.entity_id AND e.eid=f.eid
        WHERE f.eid=? AND (f.entity_id IS NULL OR e.active=1)
        AND NOT EXISTS(SELECT 1 FROM clinical_fact n WHERE n.previous=f.id AND n.eid=f.eid)
        ORDER BY f.clinical_date,f.id""", eid)


def compile_profile(c, eid, specialty, src):
    e = src.e
    birth = e.get('birth')
    age = None
    if birth and re.fullmatch(r'\d{4}-\d\d-\d\d',birth):
        today = date.today().isoformat()
        age = int(today[:4])-int(birth[:4])-(today[5:]<birth[5:])
    latest = defaultdict(dict)
    for f in src.facts:
        if f['source_ref'] and src.refs.get(f['source_ref'],{}).get('replaced_by'):
            continue
        latest[f['field_key']][f['entity_id']] = f
    baseline = []
    labels = SPECIALTIES.get(specialty,{}).get('matrix',{}).get('labels',{})
    for group, keys in SPECIALTIES.get(specialty,{}).get('profile',{}).items():
        for key in keys:
            for f in latest[key].values():
                baseline.append(dict(group=group,label=f['field_label'],value=f['value'],unit=f['unit'],
                                     source_ref=f['source_ref'],status=f['status']))
            if key not in src.catalog:
                continue
            points = [p for g in src.series if g['canonical_key']==key for p in g['points']
                      if p['exam_date'] and p['value']]
            if points:
                p = max(points,key=lambda p:p['exam_date'])
                baseline.append(dict(group=group,label=labels.get(key,src.catalog[key]['label']),value=p['value'],unit=p['unit'],
                                     source_ref=p['ref'],status=p['status']))
    dx = list(latest['diagnosis'].values())
    return dict(type='clinical_profile',name=e['name'],age=age,sex=e['sex'],stage=e['stage_title'],
                diagnosis=dx[-1]['value'] if dx else e['disease'],source_ref=dx[-1]['source_ref'] if dx else '',
                rows=baseline,risks=list(dict.fromkeys(x['title'] for x in src.checks)))


def compile_lesions(c, eid, items=None):
    config = SPECIALTIES.get(specialty_for(c),{}).get('lesion') or next(
        t['lesion'] for t in SPECIALTIES.values() if 'lesion' in t)
    groups = {}
    for f in (facts(c,eid) if items is None else items):
        if f['kind']!='lesion':
            continue
        dates = groups.setdefault((f['entity_key'],f['label']),{})
        key = (f['clinical_date'],f['source_ref'])
        row = dates.setdefault(key,dict(date=key[0],source_ref=key[1],change=''))
        if f['field_key'] in config['columns'] and f['field_key'] not in ('date','change','source_ref'):
            row[f['field_key']] = f['value']
    result = []
    for (code,label), dates in sorted(groups.items()):
        previous = None
        for row in dates.values():
            changes = []
            if previous and row['date'] and previous['date'] and row['date']>previous['date']:
                for k in ('diameter','solid'):
                    try:
                        before, after = float(previous[k]),float(row[k])
                    except (KeyError,ValueError):
                        continue
                    if k=='solid' and before==0 and after>0:
                        changes.append('出现实性成分')
                    if after!=before:
                        changes.append(('总径' if k=='diameter' else '实性径')+f' {after-before:+g} mm')
                if previous.get('density') and row.get('density') and previous['density']!=row['density']:
                    changes.append(previous['density']+' → '+row['density'])
            row['change']=' · '.join(changes)
            previous=row
        result.append(dict(config,type='clinical_matrix',entity_key=code,label=label,rows=list(dates.values())))
    return result


def compile_medications(c,eid,items=None):
    latest = {}
    events = []
    for f in (facts(c,eid) if items is None else items):
        if f['kind']!='medication':
            continue
        if f['field_key'] in RULES['followup']:
            events.append(f)
        else:
            latest[f['entity_id'],f['field_key']]=f
    return sorted([*latest.values(),*events],key=lambda x:(x['clinical_date'] or '',x['id']))


def compile_joint_matrix(series, meds, config=None):
    if config is None:
        config = next(t['matrix'] for t in SPECIALTIES.values() if 'matrix' in t)
    if not config:
        return None
    dates = set()
    matrix = []
    for key in config['keys']:
        for g in series:
            if g['canonical_key']!=key:
                continue
            cells = defaultdict(list)
            for p in g['points']:
                if p['exam_date']:
                    cells[p['exam_date']].append(dict(value=p['value'],unit=p['unit'],status=p['status'],source_ref=p['ref']))
            dates.update(cells)
            matrix.append(dict(key=key,label=config.get('labels',{}).get(key,g['label']),cells=cells))
    events = defaultdict(list)
    for f in meds:
        if f['field_key'] in RULES['followup'] and f['clinical_date']:
            events[f['clinical_date']].append(dict(value=f['label']+' · '+f['value'],source_ref=f['source_ref']))
    if events:
        dates.update(events)
        matrix.append(dict(key='events',label=config['events'],cells=events))
    return dict(type='clinical_matrix',title=config['title'],dates=sorted(dates),rows=matrix) if dates else None


def compile_checks(c,eid,src=None):
    """核对只读证据。缺失项须有明确的复查要求，同一字段只比较同一手术的不同文书。"""
    items = src.facts if src else facts(c,eid)
    meds = src.medications if src else compile_medications(c,eid,items)
    template = SPECIALTIES.get(specialty_for(c),{})
    evidence = defaultdict(dict)
    latest = {}
    readiness = []

    def add(f,title,body,pending=True,ref='',key='',category=''):
        source = ref or f.get('source_ref')
        readiness.append(dict(type='checklist',entity_key=f['entity_key'],field_key=key or f['field_key'],
                              category=category or f.get('category',''),title=title,text=body,refs=[source] if source else [],pending=pending))

    def result_after(f,metric):
        if not src or not f['clinical_date']:
            return None
        return max((p for g in src.series if g['canonical_key']==metric for p in g['points']
                    if (p['exam_date'] or '')>f['clinical_date'] and p['normalized_value'] is not None),
                   key=lambda p:p['exam_date'],default=None)

    for f in items:
        key, ref, value = f['field_key'],f['source_ref'],f['value'].strip()
        latest[f['entity_id'],key] = f
        if (f['kind']=='surgery' and key in RULES['surgery'] and ref
                and value not in RULES['uncertain'] and f['status']!='留空待补填'):
            evidence[f['entity_key'],key][ref] = value
        if key in RULES['events']:
            add(f,RULES['events'][key],(f['clinical_date'] or '')+' '+value)

    for f in latest.values():
        key, value = f['field_key'],f['value'].strip()
        if f['category'] not in RULES['readiness'] and not (f['kind']=='medication' and key==RULES['medication']):
            continue
        pending = value in RULES['uncertain'] or any(word in value for word in RULES['pending'])
        rule = RULES['decision_reports'].get(key,{})
        match = None
        if src and f['kind']=='decision':
            if 'metric' in rule:
                match = result_after(f,rule['metric'])
            elif 'document' in rule:
                match = next((o for o in src.originals if rule['document'] in o['name'].upper()
                              and (o['exam_date'] or '')>(f['clinical_date'] or '')),None)
        add(f,f['field_label'],'已收到 · '+match['status'] if match else value,
            pending and not match,match['ref'] if match else '')

    if template.get('preparation'):
        for entity in rows(c,'SELECT * FROM clinical_entity WHERE eid=? AND active=1',eid):
            for key in json.loads(entity['meta_json']).get('required',[]):
                if key in template['preparation'] and (entity['id'],key) not in latest:
                    anchor = next((f for f in items if f['entity_id']==entity['id']),entity)
                    add(anchor,template['preparation'][key],'未收到',key=key)

    if src:
        for f in meds:
            for metric in RULES['followup'].get(f['field_key'],[]):
                match = result_after(f,metric)
                title = f['label']+' · 调药后复查'+src.catalog[metric]['label']
                add(f,title,'已收到 · '+match['status'] if match else '未收到',not match,
                    match['ref'] if match else '',metric,'med_followup')

    conflicts = []
    for (entity,key), values in evidence.items():
        aliases = RULES['aliases'].get(key,{})
        distinct = {}
        for ref,value in values.items():
            distinct.setdefault(aliases.get(value,value),ref)
        if len(distinct)>1:
            conflicts.append(dict(type='conflict',entity_key=entity,field_key=key,
                title=RULES['surgery'][key]+'不一致',text=' / '.join(values[k] for k in distinct.values()),
                refs=list(distinct.values()),evidence=values))
    return dict(checks=conflicts+[x for x in readiness if x['pending']],readiness=readiness)


def _cohort_reason(rule, src):
    source = rule['source']
    if source in ('fact','event'):
        matches = [f for f in src.facts if f['field_key']==rule['field']
                   and f['status'] not in ('留空待补填','机读待核对')]
        if source == 'event':
            matches = [f for f in matches if f['category']=='event' and
                       day(1-rule['days']) <= (f['clinical_date'] or '') <= day()]
        else:
            matches = list({f['entity_id']: f for f in matches}.values())
        for f in reversed(matches):
            value = f['value'].strip()
            if (value not in RULES['uncertain'] and re.search(rule.get('pattern','.'),value,re.I)
                    and not (rule.get('exclude') and re.search(rule['exclude'],value,re.I))):
                return f['clinical_date']+' · '+RULES['events'][rule['field']] if source=='event' else value
    elif source == 'lesions':
        tracked = [m for m in src.lesions if len({r['date'] for r in m['rows'] if r['date']})>=rule['min_dates']]
        if tracked:
            return '、'.join(m['entity_key'] for m in tracked)+' · 多次影像'
    elif source == 'checks':
        pending = [x for x in src.checks if not rule.get('category') or x.get('category')==rule['category']]
        if pending:
            return pending[0]['title']+(f" 等 {len(pending)} 项" if len(pending)>1 else '')
    elif source == 'abnormal':
        for key in rule['metrics']:
            for g in src.series:
                if g['canonical_key']!=key:
                    continue
                dated = [p for p in g['points'] if p['exam_date']]
                if dated and dated[-1]['abnormal_flag'] in rule['flags']:
                    p = dated[-1]
                    label = SPECIALTIES[src.specialty].get('matrix',{}).get('labels',{}).get(key,g['label'])
                    return f"{label} {p['value']} {p['unit']} · {p['status']}"


def cohort_tags(c, eid, specialty):
    """按当前库的在管入组求值，复用简报核查和指标口径，不读取附件正文。"""
    from briefing import Sources
    rules = SPECIALTIES.get(specialty,{}).get('cohort_filters',[])
    if not rules or specialty != specialty_for(c):
        return []
    src = Sources(Scope(c,DOCTOR),eid,cohort=True)
    return [dict(key=r['key'],reason=reason,eid=src.e['id']) for r in rules
            if (reason := _cohort_reason(r,src))]


def compile_guidance(s, src):
    """仅将结构化键映射到患者版白名单。计划只取日期，禁止拼入病历原文。"""
    s.medical()
    config = OUTPUTS['patient_guidance']
    template = SPECIALTIES.get(src.specialty,{}).get('guidance',{})
    keys = [x['field_key'] for x in src.readiness if x['pending']]
    keys.extend(x['canonical_key'] for x in src.measurements if x['status']=='留空待补填')
    labels = template.get('items',{})
    plan = next((p for p in src.plans if p['due']>=day()),None)
    content, items = [], []
    for part in config['sections']:
        key = part['key']
        if key=='stage':
            content.append(template.get('stages',{}).get(src.profile['stage'],part['fallback']))
        elif key=='items':
            checklist = list(dict.fromkeys(labels[k] for k in keys if k in labels)) or [part['fallback']]
            items.extend(checklist)
            content.extend('□ '+item for item in checklist)
        elif key=='medications' and src.medications:
            items.append(part['text'])
            content.append('□ '+part['text'])
        elif key=='plan':
            content.append(part['text'])
    return dict(title=config['title'],due=plan['due'] if plan else '',
                content='\n'.join(content),items=items,allow_upload=False)


def _line(*parts, refs=()):
    return dict(text=' · '.join(str(x) for x in parts if x is not None and x!=''),
                refs=list(dict.fromkeys(r for r in refs if r)))


def _case_sections(src):
    p = src.profile
    case = 'C:'+str(src.e['id'])
    return {
        'profile': [_line(p['name'],p['sex'],str(p['age'])+' 岁' if p['age'] is not None else '',
                          src.e['member_code'],'入组 #'+str(src.e['id']),refs=[case]),
                    _line(p['diagnosis'],p['stage'],refs=[p['source_ref'] or case])],
        'course': [_line(x['label'],x['value'],x['unit'],x['status'],refs=[x['source_ref']]) for x in p['rows']],
        'medications': [_line(x['clinical_date'],x['label'] if x['label']!=x['value'] else '',
                              x['field_label'],x['value'],x['unit'],
                              x['status'],refs=[x['source_ref']]) for x in src.medications],
        'checks': [_line(x['title'],x['text'],refs=x['refs']) for x in src.checks] +
                  [_line(x['title'],x['status'],refs=[x['ref']]) for x in src.measurements
                   if x['status']=='留空待补填'],
        'decisions': [_line('既往决定',x['title'],x['reason'],x['basis'],refs=[x['ref']]) for x in src.decisions] +
                     [_line('计划',x['due'],x['content'],refs=[x['ref']]) for x in src.plans] +
                     [_line('待提交',x['due'],x['title'],refs=[x['ref']]) for x in src.tasks if not x['submitted']]
    }


def _evolution(src):
    lines = []
    for m in src.lesions:
        for row in m['rows']:
            values = []
            for k,label in m['columns'].items():
                if k not in ('source_ref','date') and row.get(k):
                    name,_,unit = label.partition(' ')
                    values.append(' '.join(filter(None,[name,str(row[k]),unit])))
            lines.append(_line(m['entity_key'],m['label'],row['date'],*values,refs=[row['source_ref']]))
    matrix = src.joint_matrix
    if matrix:
        for when in matrix['dates']:
            cells = [(r['label'],x) for r in matrix['rows'] for x in r['cells'].get(when,[])]
            lines.append(_line(when,*[' '.join(filter(None,[label,x['value'] or '待补填',x.get('unit'),
                               x.get('status')])) for label,x in cells],refs=[x['source_ref'] for _,x in cells]))
    return lines


def compile_mdt(s, src):
    s.medical()
    config = OUTPUTS['mdt_sheet']
    sections = _case_sections(src)
    sections['evolution'] = _evolution(src)
    sections['series'] = []
    for group in src.series:
        # 变化量和引用保留同一比较口径。无检查日的值不作为最近一次。
        points = group['points']
        dated = [x for x in points if x['exam_date']]
        recent = dated[-2:] if group['comparable'] else points
        values = [' '.join(filter(None,[x['exam_date'] or '检查日待核',x['value'],x['unit'],x['status']]))
                  for x in recent]
        sections['series'].append(_line(group['label'],group['specimen'],group['trend_summary'],
                                        *values,refs=[x['ref'] for x in recent]))
    sections['checks'].extend(_line('原件',x['exam_date'],x['name'],refs=[x['ref']]) for x in src.originals)
    if not sections['course']:
        sections['course'] = [_line(x['occurred'],x['title'],refs=[x['ref']]) for x in src.docs
                              if not x['replaced_by'] and not x['file']]
    options = []
    for spec in config['options']:
        evidence = next((line for key in spec['sources'] for line in sections[key] if line['refs']),
                        sections['profile'][-1])
        options.append(dict(option=spec['option'],title=spec['title'],basis=evidence['refs'],
                            evidence=evidence['text'],risks=spec['risks'],pending=spec['pending']))
    blocks = []
    for definition in config['sections']:
        key = definition['key']
        lines = sections.get(key,[])
        block = dict(type=key,title=definition['title'],items=lines,text='',
                     refs=list(dict.fromkeys(r for line in lines for r in line['refs'])))
        if key=='decision_options':
            block.update(options=options,refs=list(dict.fromkeys(r for o in options for r in o['basis'])))
        blocks.append(block)
    cited = dict.fromkeys(r for block in blocks for r in block['refs'])
    return dict(output='mdt_sheet',title=config['title'],patient_name=src.profile['name'],
                eid=src.e['id'],blocks=blocks,final_decision='',
                citations=[dict(ref=r,title=src.refs[r]['title'],status=src.refs[r]['status']) for r in cited])


def _filename(name):
    clean = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|\u202a-\u202e\u2066-\u2069]', '_',
                   unicodedata.normalize('NFKC',name or '')).strip(' .')
    clean = re.sub(r'\.{2,}', '_', clean)
    return clean.encode()[:220].decode('utf-8','ignore').rstrip(' .') or '未命名'


def _csv(header, records):
    buf = io.StringIO(newline='')
    writer = csv.writer(buf)
    writer.writerow(header)
    def cell(value):
        # 保留负数，防止原件标题等外部文本被表格程序当作公式执行。
        if isinstance(value,str) and re.match(r'\s*[=+@-]',value) and not re.fullmatch(r'[+-]?\d+(\.\d+)?',value):
            return "'"+value
        return value
    for record in records:
        writer.writerow([cell(x) for x in record])
    return buf.getvalue().encode('utf-8-sig')


def case_export(s, src):
    s.medical()
    eid = src.e['id']
    sections = _case_sections(src)
    overview = ['# '+src.profile['name']+' · 随访档案',src.e['title']+' · v'+str(src.e['ver'])]
    for section in OUTPUTS['mdt_sheet']['sections']:
        if section['key'] in sections:
            overview.extend(['','## '+section['title']])
            overview.extend(['- '+line['text']+' '+' '.join('['+r+']' for r in line['refs'])
                             for line in sections[section['key']]] or ['暂无记录'])
    audit = dict(eid=eid,documents=src.docs,originals=[],measurements=src.measurements,
                 facts=src.facts,decisions=src.decisions,plans=src.plans)
    records = []
    for g in src.series:
        bounds = '–'.join(str(g[k]) if g[k] is not None else '' for k in ('ref_low','ref_high'))
        for x in g['points']:
            ref_range = x.get('reference_raw') or g['ref_text'] or (bounds if bounds!='–' else '')
            records.append([x['exam_date'],g['label'],x['value'],x['unit'],x['normalized_value'],
                            x['normalized_unit'],x['abnormal_flag'],ref_range,x['status'],x['ref']])
    for x in src.measurements:
        if x['status']=='留空待补填' and x['canonical_key'] in src.catalog:
            records.append([x['exam_date'],x['title'],'',x['unit'],'','','',x.get('reference_raw'),x['status'],x['ref']])
    records.sort(key=lambda r:r[0] or '9999')
    header = '检查日 项目 原始值 单位 规范值 规范单位 异常标记 参考范围 核实状态 来源'.split()
    out = io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('病例概览.md','\n'.join(overview)+'\n')
        archive.writestr('历次指标.csv',_csv(header,records))
        if src.lesions:
            columns = src.lesions[0]['columns']
            archive.writestr('病灶演变.csv',_csv(['病灶编号','部位',*columns.values()],
                ([m['entity_key'],m['label'],*(r.get(k) for k in columns)]
                 for m in src.lesions for r in m['rows'])))
        archive.writestr('originals/',b'')
        originals = {x['id']:x for x in src.originals}
        for a in s.db.execute('SELECT id,name,mime,body,created FROM attachment WHERE eid=? ORDER BY id',(eid,)):
            path = f"originals/{a['id']}_"+_filename(a['name'])
            archive.writestr(path,a['body'])
            meta = originals.get(a['id']) or dict(id=a['id'],name=a['name'],mime=a['mime'],received_at=a['created'],
                                                   sha=hashlib.sha256(a['body']).hexdigest(),status='原件记载')
            audit['originals'].append(dict(meta,path=path))
        archive.writestr('来源清单.json',json.dumps(audit,ensure_ascii=False,indent=2))
    return _filename(src.profile['name'])+'_随访档案.zip',out.getvalue()
