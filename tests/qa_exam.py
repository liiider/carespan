"""V41 冻结题集离线重放。只读全新虚构快照。只将输出保存在专用本机目录，评分单独执行。"""
import argparse
from contextlib import closing, contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import budgets
from catalog import j, scalar
import chat
import comparison
import consulting
from core import Fault, Scope, require
import draft_context
import evidence
import gateway
import grounding
import knowledge
import model
import workspace
import qa_exam_data as data
import qa_read_modes as reading
from qa_inference import inference

RESULTS=ROOT/'.carespan/m5/assessments'
SIZES=('14','7','35')


def folder(name):
    if not re.fullmatch('qa-[a-z0-9-]{1,50}',name):
        raise ValueError('请仅用 qa- 开头的独立试验名')
    root=RESULTS/name
    if root.is_symlink():
        raise ValueError('需要独立目录')
    return root


def save(path, payload):
    # 无覆盖地原子写入。中断后按同一轮的缺项继续，不能只挑成功的重复。
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.row-',delete=False) as tmp:
        tmp.write(j(payload).encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.link(tmp.name,path)
    finally:
        Path(tmp.name).unlink()


def version():
    return subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()


def sources_digest():
    critical = [*ROOT.glob('*.py'), *ROOT.glob('*.sql'), *(Path(__file__).parent/name for name in (
        'qa_exam_data.py','qa_exam.py','qa_inference.py','qa_weights.py','qa_read_modes.py','m5_baseline.py'))]
    return draft_context.digest([(p.name,hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(critical)])


def snapshots(root):
    for key in ('pending', 'finished'):
        path = root/('qa-'+key+'.sqlite3')
        if path.is_symlink() or not path.is_file():
            raise ValueError('快照缺失或指向其他文件')
        for suffix in ('-wal', '-journal'):
            side = path.with_name(path.name+suffix)
            if side.is_symlink() or (side.exists() and side.stat().st_size):
                raise ValueError('存在未合入快照的事务，请停止评测并检查原始记录')
        yield path


def snapshot(root):
    return [hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshots(root)]


def copy_snapshots(previous, target, info):
    """只复制已冻结的两份虚构快照。保留随机生成的方案与资料编号，不复制任何答卷或评语。"""
    for path, digest in zip(snapshots(previous), info['snapshots']):
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError('来源已变更，不能复用')
        dest = target/path.name
        with dest.open('xb') as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(payload)
        with closing(sqlite3.connect(dest.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            workspace.check_database(db)
    if snapshot(previous) != info['snapshots'] or snapshot(target) != info['snapshots']:
        raise ValueError('两轮业务快照不一致')
    return info['ids']


def create(name, previous=None):
    root=folder(name)
    limits = {k:vars(v) for k,v in budgets.TASKS.items()}
    settings = dict(business_day=str(data.FIXED), limits=limits, context=4096, temperature=0,
                    max_tokens=768, seed=45)
    if previous:
        reference = folder(previous)
        old = manifest(reference)
        if any(old[key] != value for key,value in json.loads(j(settings)).items()):
            raise ValueError('前次时钟、模型参数或预算不一致')
    root.mkdir(0o700,parents=True)
    ids=copy_snapshots(reference, root, old) if previous else data.prepare(root)
    (root/'rows').mkdir(0o700)
    info=dict(ids=ids,code=version(),runtime=sources_digest(),snapshots=snapshot(root),
              exam=hashlib.sha256(data.checked('exam.tsv').encode()).hexdigest(),
              materials=hashlib.sha256(data.checked('sources.json').encode()).hexdigest(),
              created=time.time(),**settings)
    if previous:
        info['previous_code'] = old['code']
    save(root/'run.json',info)
    print(name,info['code'][:10],'两份业务快照就绪',flush=True)


def manifest(root):
    if (root/'run.json').is_symlink():
        raise ValueError('评测记录不能是链接')
    meta=json.loads((root/'run.json').read_text())
    if (meta['snapshots']!=snapshot(root)
        or meta['exam']!=hashlib.sha256(data.checked('exam.tsv').encode()).hexdigest()
        or meta['materials']!=hashlib.sha256(data.checked('sources.json').encode()).hexdigest()):
        raise ValueError('题目或业务快照改变，不能继续本次对照')
    return meta


@contextmanager
def observe():
    """仅看本次实际输入、成功或错误、标注结果，不替换模型返回值。"""
    calls=[]
    marks=[]
    complete=model.complete
    focus=grounding.focus
    def tally(messages, on_delta, *args, **kw):
        before=time.monotonic()
        call=dict(chars=sum(len(m['content']) for m in messages),input=draft_context.digest(messages))
        calls.append(call)
        try:
            result=complete(messages,on_delta,*args,**kw)
            call.update(result[1])
            return result
        except Fault as error:
            call.update(error=error.status)
            raise
        finally:
            call['wall_ms']=round((time.monotonic()-before)*1000)
    def annotate(*args,**kw):
        result=focus(*args,**kw)
        marks.extend(result[0])
        return result
    with patch.object(model,'complete',tally),patch.object(grounding,'focus',annotate):
        yield calls,marks


def consult(doc,record,question,cfg):
    eid=record['eid']
    patient=Scope(doc.db,None,bound_member=doc.enrollment(eid)['member'])
    with doc.db:
        doc.db.execute('BEGIN')
        direct,prepared=consulting.prepare(patient,eid,question,[])
    if direct:
        result=direct
    else:
        result=consulting.reply(prepared,cfg)
        with doc.db:
            doc.db.execute('BEGIN')
            consulting.recheck(patient,eid,question,[],prepared)
    return dict(answer=result['answer'],refs=result.get('sources',[]),
                mode=result.get('mode','direct' if direct else 'records'),parts=result.get('parts',[]),
                urgent=result.get('urgent',False),transfer=result.get('transfer',False),
                approved=prepared[1] if prepared else [],record=result.get('record',False))


def ask(doc,eid,q,cfg):
    with doc.db:
        thread=chat.new_thread(doc,dict(eid=eid))
    events=[]
    chat.respond(doc,dict(thread,content=q,request='ask'),lambda event,item:events.append((event,item)),
                 engine=partial(gateway.answer,cfg=cfg,allow_records=True),selector=partial(gateway.select,cfg=cfg))
    response=chat.thread(doc,thread)['messages'][-1]
    assert response['who']=='assistant' and events[-1][0]=='done'
    state=response['context']
    tools=state.get('selection',{}).get('names',[])
    # 用刚才实际选中的工具在同一静态快照重取，核对出处与已归档的逐条一致。
    messages,refs=evidence.prepare(doc,eid,q,tools=tools)
    assert refs==state.get('sources',[])
    payload=json.loads(messages[-1]['content'])['当前资料']
    excerpts=payload.get('参考摘录',[])
    if not isinstance(excerpts,list):
        excerpts=[]
    assert len(excerpts)==len(refs)
    sources=[dict(x,body=excerpt['正文']) for x,excerpt in zip(refs,excerpts)]
    return dict(answer=response['content'],mode=state.get('boundary',state.get('channel','')),
                refs=sources,case=state.get('case_sources',[]),facts=payload.get('系统记录',{}),
                gaps=payload.get('阅读缺口',[]),read=state.get('reading',{}),selection=state.get('selection',{}),
                tools=[x['name'] for x in state['tools']])


@budgets.timed(budgets.DRAFT)
def professional_only(view,cfg):
    records=[knowledge.excerpt(x) for x in view['knowledge'] if x['category'] in knowledge.PROFESSIONAL]
    role=('协助医生核对随访信息。仅有公共资料，请审查请求需要哪些尚未给出的信息。'
          '起草要求不能当作病例或事实。无个案或个人依据须说明缺口，不猜测提交、处置、时间及偏好。'
          '只返回三个字段，reply 为可供医生核对的话，plan 为还需核对的内容，summary 为受限原因。')
    messages=[dict(role='system',content=role),dict(role='user',content=j(
              {'本次起草要求':view['question'],'专业依据':records,'业务事实':None,'个人资料':None}))]
    schema={k:dict(type='string') for k in ('reply','plan','summary')}
    answer,stats=model.complete(messages,lambda _:None,cfg=model.structured(cfg,'draft',schema))
    return dict(answer=answer,mode='private',refs=records,metrics=stats)


def draft(doc,record,q,cfg,arm):
    eid,todo=record['eid'],record['todo']
    with doc.db:
        doc.db.execute('BEGIN')
        views=comparison.controlled(doc,eid,todo,q)
        b,c=views['professional'],views['personal']
        assert b['facts']==c['facts'] and b['patient']==c['patient']
        assert b['knowledge']==[x for x in c['knowledge'] if x['category'] in knowledge.PROFESSIONAL]
        assert not c['facts']['对应反馈'] and not any(x['category']=='reply' for x in c['knowledge'])
        left,prefix_b,options_b=draft_context.private_request(doc,eid,b,cfg)
        right,prefix_c,options_c=draft_context.private_request(doc,eid,c,cfg)
        assert (left[0],prefix_b,options_b)==(right[0],prefix_c,options_c)
        for field in ('业务事实','患者可读说明'):
            assert json.loads(left[-1]['content'])[field]==json.loads(right[-1]['content'])[field]
        common=draft_context.digest([b['facts'],b['knowledge'],b['patient']])
    if arm=='A':
        return professional_only(b,cfg)
    view=b if arm=='B' else c
    result=draft_context.generate(doc,eid,view,cfg)
    with doc.db:
        doc.db.execute('BEGIN')
        comparison.verify(doc,eid,todo,q,views,True)
    return dict(result,answer=result['reply'],refs=view['sources'],facts=view['facts'],approved=view['patient'],
                knowledge=view['knowledge'],common=common,read=view['reading'])


def evaluate(root,meta,cfg,arm,question,entry,group,extra=None):
    with data.actor(root,entry=='draft') as doc,observe() as (calls,marks):
        start=time.monotonic()
        accessed=set()
        def observe_query(sql):
            accessed.update(re.findall(r'\b(?:FROM|JOIN)\s+([a-z_]+)',sql,re.I))
        doc.db.set_trace_callback(observe_query)
        record=meta['ids'][group]
        try:
            if arm in ('old','whole'):
                result=reading.compare(question,extra[0],cfg)
                result['tools']=extra[1]
            elif entry=='draft':
                result=draft(doc,record,question,cfg,arm)
            elif entry=='patient':
                result=budgets.timed(budgets.CONSULT)(consult)(doc,record,question,cfg)
            else:
                result=ask(doc,record['eid'] if entry=='case' else None,question,cfg)
        except Fault as error:
            result=dict(error=error.reason,status=error.status,mode='error',answer='',refs=[])
        elapsed=round((time.monotonic()-start)*1000)
        doc.db.set_trace_callback(None)
        result['queried']=sorted(accessed)
        # 无一条评阅结果可进入回复、补录、任务或经验。
        assert scalar(doc.db,'SELECT count(*) FROM assist_draft')==0
        assert scalar(doc.db,'SELECT count(*) FROM task')==2
        assert scalar(doc.db,'SELECT count(*) FROM knowledge_version')==12
        result.update(model=cfg['model'],calls=calls,selected=marks,wall_ms=elapsed)
        return result


def file(root,size,arm,key,variant):
    return root/'rows'/f'{size}-{arm}-{key}-{variant}.json'


def items(stage):
    for item in data.questions():
        if stage=='retrieval' and not item['id'].startswith('F'):
            continue
        for variant in ('question','alternate'):
            yield item,variant


def run(root,size,stage):
    meta=manifest(root)
    if sources_digest()!=meta['runtime']:
        raise ValueError('请使用建库提交复跑，代码变更需要新建独立轮次。')
    if stage=='retrieval' and size!='14':
        raise ValueError('取材对照固定首测模型')
    with tempfile.TemporaryDirectory(prefix='qa-eval-') as tmp,inference(size,context=meta['context']) as (raw,server,cold):
        path=Path(tmp)/'qa-model.sqlite3'
        model.save_settings(raw,path,'private')
        cfg=model.demo_configuration(db_path=path,deployment_mode='private')
        require(cfg['provider']=='local' and cfg['model']==raw['model'],'本机服务未启用')
        pending=[]
        def execute(item,variant,arm,extra=None):
            key=item['id']
            dest=file(root,size,arm,key,variant)
            if dest.exists():
                return json.loads(dest.read_text())
            if server.poll() is not None:
                raise RuntimeError('本机模型进程已退出，已保留完成项')
            row=evaluate(root,meta,cfg,arm,item[variant],item['entry'],key[1],extra)
            row.update(key=key,variant=variant,arm=arm,size=size,cold_ms=cold,code=meta['code'])
            save(dest,row)
            print(time.strftime('%H:%M:%S'),size,arm,key,variant,row['mode'],row['wall_ms'],
                  len(row['calls']),flush=True)
            return row
        for item,variant in items(stage):
            res=execute(item,variant,'C')
            if stage=='retrieval':
                pending.append((item,variant,res.get('selection',{}).get('names',[])))
            elif item['entry']=='draft' and variant=='question':
                execute(item,variant,'B')
                execute(item,variant,'A')
        if pending:
            old=reading.old([(i[v],tools) for i,v,tools in pending])
            for (item,variant,_),pair in zip(pending,old):
                execute(item,variant,'old',pair)
                execute(item,variant,'whole',(reading.complete(),['read_all_authorized']))
    assert manifest(root)==meta


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('stage',choices=('prepare','retrieval','model'))
    parser.add_argument('size',nargs='?',default='14',choices=SIZES)
    parser.add_argument('--from-run',help='建库时逐字节复用前一轮冻结的虚构快照，须用全新目录')
    args=parser.parse_args()
    if args.stage=='prepare':
        create(args.name,args.from_run)
    elif args.from_run:
        parser.error('--from-run 仅用于 prepare')
    else:
        run(folder(args.name),args.size,args.stage)
