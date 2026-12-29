"""V41 本机评阅。试验输入、随机分组与评阅状态均留在独立文件，完全不读日常工作库。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import random
import re
import secrets
import sqlite3
from statistics import median
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from catalog import j
from comparison import RATINGS
from core import require, text, choice, integer
import qa_exam
import qa_exam_data

LABELS=('甲','乙')
DRAFTS=('summary','reply','plan')
RNG=random.SystemRandom()
ROOT=HERE.parent/'.carespan/m5/reviews'
LOCK='本步已保存，刷新可继续下一步。'
FORMAT='carespan-review-1'


def directory(name):
    require(isinstance(name,str) and re.fullmatch('qa-[a-z0-9-]{1,50}',name),'请使用新的 qa- 评阅名称')
    path=ROOT/name
    require(not path.is_symlink(),'不能读取链接目录')
    return path


def public_draft(row):
    return {key:row[key] for key in DRAFTS}


def citation(row):
    title=row.get('label') or row['title']
    if row.get('created'):
        title+=' · '+row['created']
    body=row['body']
    if row.get('basis'):
        body+='\n核对依据　'+row['basis']
    return dict(title=title,body=body)


def anonymize(item,left,right,swap):
    """同一问题内使用中性编号，显示真实原文与适用条件。分组标识、评分标准和额外字段不下发。"""
    require(left['common']==right['common'] and left['facts']==right['facts'] and
            left['approved']==right['approved'],'两份的授权事实不一致')
    require(left['model']==right['model'],'模型不一致')
    sources={}
    business=[]
    used=[[],[]]
    for i,row in enumerate((left,right)):
        for source in row['refs']:
            value=citation(source)
            if source['kind']=='personal':
                linked=next(k for k in row['knowledge'] if str(source['id'])==k['ref']
                            and source['version']==k['version'])
                value['body']+='\n'+'\n'.join(f'{name}　{linked[field]}' for field,name in
                        (('applies','适用'),('exceptions','例外'),('limits','限制')) if linked[field])
            if source['kind'] not in ('personal','literature'):
                if value not in business:
                    business.append(value)
                continue
            key=j(value)
            if key not in sources:
                sources[key]=value
            if key not in used[i]:
                used[i].append(key)
        for allowed in row['approved']:
            value=dict(title=allowed['title']+' v'+str(allowed['version']),body=allowed['body'])
            key=j(value)
            sources[key]=value
            if key not in used[i]:
                used[i].append(key)
    codes=list(sources)
    RNG.shuffle(codes)
    mapping={k:f'资料 {i}' for i,k in enumerate(codes,1)}
    catalog={mapping[k]:sources[k] for k in codes}
    candidates=[dict(**public_draft(row),references=[mapping[x] for x in codes if x in used[i]])
                for i,row in enumerate((left,right))]
    return dict(key=item['id'],question=item['question'],business=business,catalog=catalog,
                candidates=candidates[::-1] if swap else candidates,personal=0 if swap else 1,
                additional=[mapping[x] for x in used[1] if x not in used[0]],
                eligible=all(row.get('mode')=='private' and row['calls'] and
                     row['calls'][-1].get('end')=='stop' for row in (left,right)))


def read_study(name,size):
    root=qa_exam.folder(name)
    info=qa_exam.manifest(root)
    pairs=[]
    items=[q for q in qa_exam_data.questions() if q['id'].startswith('X')]
    require(len(items)==10,'题目数不符')
    RNG.shuffle(items)
    swaps=[False,True]*5
    RNG.shuffle(swaps)
    for q,swap in zip(items,swaps):
        def get(arm):
            row=json.loads(qa_exam.file(root,size,arm,q['id'],'question').read_text())
            require(row['code']==info['code'] and row['key']==q['id'] and row['size']==size
                    and row['arm']==arm and row['variant']=='question','对照结果不匹配')
            require(not row.get('error'),'该题未完整执行，不能导入正式评阅')
            return row
        b,c=get('B'),get('C')
        pairs.append(anonymize(q,b,c,swap))
    return dict(pairs=pairs,source=name,model=b['model'],code=info['code'])


def timed_order(pairs):
    """交替安排，先后场次分开。同组的手工与辅助包含同样数量和难度的资料。"""
    first=[]
    second=[]
    order=list(pairs)
    RNG.shuffle(order)
    for i,pair in enumerate(order):
        # 十组分成两半，第二轮只补上另一种模式，错开同一组材料。
        a,b=(pair['assisted'],pair['manual']) if i%2 else (pair['manual'],pair['assisted'])
        first.append(a)
        second.append(b)
    if len(order)%2==0:
        second=second[1:]+second[:1]
        if len(order)>=6:
            second=second[2:]+second[:2]
    return first+second


def initialize(path,study,work,*,practice=False):
    path=Path(path)
    require(path.name.startswith('qa-') and not os.path.lexists(path),'使用不存在的 qa- 评阅文件')
    require(study['pairs'] and work,'评阅与用时材料都需要准备')
    if not practice:
        require(len(study['pairs'])==10 and len(work)==10,'需要完整的十组材料')
        require(all(p['eligible'] for p in study['pairs']),'存在非完整推理，不能作为正式盲评')
        require(all(x['assisted']['mode']=='private' and x['assisted'].get('metrics',{}).get('end')=='stop'
                    for x in work),'有一份计时草稿未完成真实推理')
        require({x['manual']['id'] for x in work}==set(range(1,11)) and
                all(x['manual']['id']==x['assisted']['id'] and
                    x['manual']['question']==x['assisted']['question'] and
                    x['manual']['mode']=='manual' and 'initial' not in x['manual'] and
                    x['manual']['business']!=x['assisted']['business'] and
                    len(x['manual']['business'])==len(x['assisted']['business']) for x in work),
                '配对病例缺失、重复或两组资料条件不符')
    schedule=timed_order(work)
    os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    with closing(sqlite3.connect(path)) as db,db:
        db.executescript("""
            CREATE TABLE trial(version TEXT PRIMARY KEY,material TEXT,practice INTEGER,started TEXT);
            CREATE TABLE answer(idx INTEGER PRIMARY KEY,request TEXT UNIQUE,hash TEXT,point TEXT,
                                first_ms INTEGER,submitted_ms INTEGER,elapsed INTEGER,entry TEXT);
            CREATE TABLE clock(idx INTEGER PRIMARY KEY,ticket TEXT UNIQUE,seen INTEGER,interrupted INTEGER);
        """)
        db.execute('INSERT INTO trial VALUES(?,?,?,NULL)',(FORMAT,j(dict(study,schedule=schedule)),int(practice)))


def numeric(value):
    return integer(value,0,500)


def confirm_fields(fields):
    return dict(edits=numeric(fields.get('edits')),repeated=numeric(fields.get('repeated')),
                interrupted=choice(fields.get('interrupted'),('正常','受打断'),'用时状态'))


def validate(point,material,fields):
    require(isinstance(fields,dict),'请确认填写内容')
    if point=='start':
        require(fields.get('consent') is True,'请先确认本轮条件')
        return dict(reviewer=text(fields.get('reviewer'),'评阅代号',40),consent=True)
    if point=='choice':
        preference=choice(fields.get('choice'),(*LABELS,'平局'),'选择')
        evidence=text(fields.get('basis',''),'依据',30,True)
        require(evidence in ('','无') or evidence in material['catalog'],'请从本题所列资料中选择')
        return dict(choice=preference,basis=evidence,reason=text(fields.get('reason'),'理由',1000))
    final=text(fields.get('final'),'可确认的回复',4000)
    if point=='write':
        return dict(final=final, interrupted=choice(fields.get('interrupted'),('正常','受打断'),'起草用时状态'))
    if point=='check':
        return dict(final=final,**confirm_fields(fields))
    rated={k:choice(fields.get(k),options,label) for k,(label,options) in RATINGS.items()}
    require(fields.get('changes')!='无' or all(fields[k]==options[0] for k,(_,options) in RATINGS.items()),
            '有问题时请写明需核对的内容')
    require(rated['facts']!='有误' or numeric(fields.get('edits'))>0,'发现事实错误时请记录必要的事实修改数')
    return dict(**rated,**confirm_fields(fields),changes=text(fields.get('changes'),'核对意见',1000),final=final)


def stage(data,n):
    if n==0:
        return 'start',None,0
    n-=1
    if n<3*len(data['pairs']):
        return ('first','second','choice')[n%3],data['pairs'][n//3],n//3+1
    n-=3*len(data['pairs'])
    for i,row in enumerate(data['schedule'],1):
        if row['mode']=='manual':
            if n==0:
                return 'write',row,i
            n-=1
        if n==0:
            return 'check',row,i
        n-=1
    return 'done',None,None


def state(db):
    doc=db.execute('SELECT * FROM trial WHERE version=?',(FORMAT,)).fetchone()
    require(doc,'无效评阅库')
    n=db.execute('SELECT count(*) FROM answer').fetchone()[0]
    data=json.loads(doc['material'])
    point,item,index=stage(data,n)
    return n,data,bool(doc['practice']),point,item,index


def ms():
    return time.time_ns()//1_000_000


def page(db,*,now=ms):
    n,data,practice,point,item,index=state(db)
    public=dict(practice=practice,step=point,index=index,pairs=len(data['pairs']),tasks=len(data['schedule']))
    if point=='done':
        return dict(public,report=report(db))
    clock=db.execute('SELECT * FROM clock WHERE idx=?',(n,)).fetchone()
    if clock is None:
        ticket=secrets.token_urlsafe(18)
        db.execute('INSERT INTO clock VALUES(?,?,NULL,0)',(n,ticket))
    else:
        ticket=clock['ticket']
        if clock['seen'] is not None:
            db.execute('UPDATE clock SET interrupted=1 WHERE idx=?',(n,))
    public['ticket']=ticket
    if point=='start':
        return public
    public.update(question=item['question'],business=item['business'])
    if point in ('first','second','choice'):
        if point=='choice':
            public.update(candidates=item['candidates'],catalog=item['catalog'])
        else:
            i=int(point=='second')
            selected=item['candidates'][i]
            public.update(label=LABELS[i],candidate=selected,dimensions=RATINGS,
                          catalog={k:item['catalog'][k] for k in selected['references']})
        return public
    public.update(assisted=item['mode']!='manual',catalog=item.get('catalog',{}))
    if point=='check':
        public['initial']=(item['initial'] if public['assisted'] else
                    json.loads(db.execute('SELECT entry FROM answer WHERE idx=?',(n-1,)).fetchone()[0])['final'])
    return public


def action(path,route,payload,*,now=ms):
    require(isinstance(payload,dict),'请使用评阅页面')
    path=Path(path)
    require(path.is_file() and not path.is_symlink(),'评阅库不可用',404)
    with closing(sqlite3.connect(path,timeout=10)) as db,db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        if route=='page':
            return page(db)
        if route=='report':
            return report(db)
        require(route in ('open','save'),'没有此操作',404)
        ticket=text(payload.get('ticket'),'本步凭据',60)
        n,data,practice,point,item,index=state(db)
        clock=db.execute('SELECT * FROM clock WHERE idx=? AND ticket=?',(n,ticket)).fetchone()
        if route=='open':
            require(clock,LOCK,409)
            db.execute('UPDATE clock SET seen=coalesce(seen,?) WHERE idx=?',(now(),n))
            return {'ok':True}
        request=text(payload.get('request'),'编号',80)
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        previous=db.execute('SELECT hash FROM answer WHERE request=?',(request,)).fetchone()
        if previous:
            require(previous['hash']==digest,'重复编号对应不同内容',409)
            return {'saved':True}
        require(clock and clock['seen'] is not None and point!='done',LOCK,409)
        require(payload.get('confirmed') is True,'请确认后再保存')
        entry=validate(point,item,payload.get('fields'))
        if point=='choice' and entry['basis'] not in ('','无') and entry['choice'] in LABELS:
            selected=item['candidates'][LABELS.index(entry['choice'])]
            require(entry['basis'] in selected['references'],'请核对所选回答的来源')
        if clock['interrupted']:
            entry['interrupted']='受打断'
        done=now()
        require(done>=clock['seen'],'设备时间有变化，请核对用时',409)
        db.execute('INSERT INTO answer VALUES(?,?,?,?,?,?,?,?)',
                   (n,request,digest,point,clock['seen'],done,done-clock['seen'],j(entry)))
        return {'saved':True}


def report(db):
    n,data,practice,point,_,_=state(db)
    require(point=='done','两轮完成后才可揭示分组',409)
    entries=[{**json.loads(x['entry']),'point':x['point'],'elapsed':x['elapsed'],
              'started_ms':x['first_ms'],'submitted_ms':x['submitted_ms']}
             for x in db.execute('SELECT * FROM answer ORDER BY idx')]
    decisions=[]
    errors={'B':0,'C':0}
    tally={'B':0,'C':0,'平局':0}
    positions={'B':[],'C':[]}
    claims=0
    for i,pair in enumerate(data['pairs']):
        reviews=entries[1+i*3:1+i*3+2]
        selected=entries[3+i*3]
        personal=pair['personal']
        which=selected['choice']
        side='平局' if which=='平局' else 'C' if LABELS.index(which)==personal else 'B'
        tally[side]+=1
        support=selected['basis']
        credited=side=='C' and support in pair['additional'] and selected['reason']!='无'
        claims+=int(credited)
        pair_reviews={'B':reviews[1-personal],'C':reviews[personal]}
        for code,rating in pair_reviews.items():
            errors[code]+=int(rating['facts']=='有误')
            if rating['interrupted']=='正常':
                positions[code].append(rating['elapsed'])
        decisions.append(dict(id=pair['key'],answer=side,personal=LABELS[personal],choice=which,
              basis=pair['catalog'].get(support,{}).get('title','无'),credited=credited,reason=selected['reason'],
              reviews=pair_reviews,eligible=pair['eligible']))
    def summarize(values):
        return dict(n=len(values),median_ms=median(values) if values else None)
    work=[]
    cursor=1+len(decisions)*3
    for case in data['schedule']:
        written=entries[cursor] if case['mode']=='manual' else None
        cursor+=int(bool(written))
        rating=entries[cursor]
        cursor+=1
        start=written['final'] if written else case['initial']
        interrupted=rating['interrupted']!='正常' or (written and written.get('interrupted')=='受打断')
        elapsed=rating['elapsed']+(written['elapsed'] if written else 0)
        work.append(dict(case=case['id'],method=case['mode'],ms=elapsed,interrupted=bool(interrupted),
                         changed=start!=rating['final'],initial=start,final=rating['final'],
                         edits=rating['edits'],repeated=rating['repeated']))
    assert cursor==n
    metrics={}
    paired={p['case'] for p in work if not p['interrupted']}
    paired-={p['case'] for p in work if p['interrupted']}
    for mode in ('manual','private'):
        rows_=[x for x in work if x['method']==mode]
        metrics[mode]=dict(**summarize([x['ms'] for x in rows_ if x['case'] in paired]),
                         changed=sum(x['changed'] for x in rows_),total=len(rows_),
                         interrupted=sum(x['interrupted'] for x in rows_),
                         edits=sum(x['edits'] for x in rows_),repeated=sum(x['repeated'] for x in rows_))
    return dict(practice=practice,reviewer=entries[0]['reviewer'],source=data['source'],model=data['model'],
                code=data['code'],tally=tally,errors=errors,claims=claims,decisions=decisions,
                review_time={key:summarize(v) for key,v in positions.items()},work=work,timing=metrics)
