"""V42。真实 Chromium 请求和同进程观察器，记录页面、推理及子进程内存。只允许全新 qa- 演练目录。"""
import argparse
import base64
from collections import Counter
from contextlib import closing, contextmanager
import ctypes
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import app
import budgets
import care
from catalog import connect, j, scalar
import consult_samples
import consulting
from core import DOCTOR, Scope, day, Fault
import followup
import m5_baseline
import model
import programs
import qa_demo
import qa_exam
from qa_inference import inference
import reading_samples as long
import workspace


def fixture(path):
    with patch.object(workspace,'CATALOG',path.with_name('absent.sqlite3')):
        workspace.initialize(path,'blank')
    members=[]
    with closing(connect(path)) as c,c:
        doc=Scope(c,DOCTOR)
        plan=programs.save_program(doc,dict(title='胸外科随访',disease='胸外科（虚构）',
                    description='收件与清单核对',stages=[dict(title='收件回顾',body='仅核对材料与清单。')]))
        for i,name in enumerate(('小桥','小林','小禾'),1):
            user,cookie=qa_demo.register(doc,plan,name,'1300000000'+str(i))
            eid=user['eid']
            task=followup.create(doc,dict(eid=eid,kind='report',title='复查材料核对',due=day(),confirmed=True))
            followup.change_link(doc,dict(id=task['link_id'],action='forwarded'))
            token=task['link'].split('/')[-1]
            file=followup.public_task(c,'task-upload',dict(token=token,name='复查资料清单.pdf',
                      data=base64.b64encode(qa_demo.sample_pdf(day(-3))).decode()),cookie)
            followup.public_task(c,'task-submit',dict(token=token,files=[file['id']],
                    file_dates={str(file['id']): day(-3)},request_id='receipt-'+str(i)),cookie)
            assert scalar(c,'SELECT id FROM todo WHERE eid=? AND task=?',eid,task['id'])==eid==i
            care.binding_revoke(doc,dict(member=user['member']))
            invite=care.invite_create(doc,dict(kind='rebind',member=user['member'],hours=2))
            members.append(dict(name=name,path=invite['link']))
        reference=programs.save_program(doc,dict(title='另一专科随访',disease='另一专科（虚构）',description='验证范围',
                           stages=[dict(title='复核',body='核对自己的监测日记。')]))
        qa_demo.materials(doc,plan,reference)
        m5_baseline.upload(doc,'流转长指南','\f'.join(long.long_pages()))
        workspace.check_database(c)
        assert not scalar(c,'SELECT count(*) FROM todo_action')
    return members


def memory(pid):
    if sys.platform=='darwin':
        # macOS SDK sys/resource.h 的 rusage_info_v0，16 字节 UUID 后为 10 个 uint64_t。
        probe=ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage
        probe.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_void_p]
        probe.restype=ctypes.c_int
        buffer=(ctypes.c_uint64*12)()
        if probe(pid,0,ctypes.byref(buffer))==0:
            return int(buffer[8]),int(buffer[9])
    elif sys.platform.startswith('linux'):
        stat=Path('/proc')/str(pid)/'statm'
        try:
            return int(stat.read_text().split()[1])*os.sysconf('SC_PAGE_SIZE'),None
        except FileNotFoundError:
            pass
    return None,None


@contextmanager
def observe(pid,observations):
    """服务端按测试请求头关联，仅存时长、计数、错误码和本次进程占用，绝不记录询问、凭据和病程。"""
    previous=app.Handler.do_POST
    complete=model.complete
    prepare=consulting.prepare
    local=threading.local()
    gate=threading.Lock()
    running={}
    stop=threading.Event()
    def capture():
        while not stop.wait(.25):
            rss,physical=memory(pid)
            with gate:
                for current in running.values():
                    current['peak_rss']=max(current.get('peak_rss',0),rss or 0)
                    current['peak_physical']=max(current.get('peak_physical',0),physical or 0)
    def post(handler):
        tag=handler.headers.get('X-QA-Request','')
        if not re.fullmatch(r'(?:consult|read|draft)--?\d+-[012]',tag) or handler.path not in (
                '/api/doctor/case-draft','/api/doctor/file-query','/api/consult/chat'):
            return previous(handler)
        current={'events':[]}
        with gate:
            assert tag not in observations
            observations[tag]=current
            running[tag]=current
            current['simultaneous']=len(running)
        started=time.monotonic()
        local.current=current
        try:
            return previous(handler)
        finally:
            current['server_ms']=round(1000*(time.monotonic()-started))
            with gate:
                running.pop(tag,None)
            local.current=None

    def count_queries(*args,**kw):
        direct,pending=prepare(*args,**kw)
        current=getattr(local,'current',None)
        if current is not None:
            current['checked']=current.get('checked',0)+1
            if pending:
                current['consult_chars']=pending[2].get('usage',[])
        return direct,pending

    def measured(messages,on_delta,*args,**kw):
        current=getattr(local,'current',None)
        if current is None:
            return complete(messages,on_delta,*args,**kw)
        event=dict(chars=sum(len(m['content']) for m in messages))
        current['events'].append(event)
        start=time.monotonic()
        def delta(piece):
            if 'first_ms' not in event:
                event['first_ms']=round(1000*(time.monotonic()-start))
            on_delta(piece)
        try:
            result=complete(messages,delta,*args,**kw)
            for key in ('first_ms','total_ms','prompt_tokens','completion_tokens','end'):
                event[key]=result[1].get(key)
            return result
        except Fault as problem:
            event['status']=problem.status
            raise
        finally:
            event['wall_ms']=round(1000*(time.monotonic()-start))

    monitor=threading.Thread(target=capture,daemon=True)
    monitor.start()
    try:
        with patch.object(app.Handler,'do_POST',post),patch.object(model,'complete',measured),\
             patch.object(consulting,'prepare',count_queries):
            yield
    finally:
        stop.set()
        monitor.join(timeout=3)


def percentile(values,p):
    values=sorted(x for x in values if x is not None)
    return values[max(0,math.ceil(len(values)*p)-1)] if values else None


def summarize(batch):
    assert len({(r['task'],r['lanes'],r['size']) for r in batch})==1
    assert len(set(r['id'] for r in batch))==len(batch)
    times=[r['started'] for r in batch]
    span=max(r['started']+r['elapsed'] for r in batch)-min(times)
    summary=dict(task=batch[0]['task'],lanes=batch[0]['lanes'],size=batch[0]['size'],n=len(batch),
              success=sum(int(r['success']) for r in batch),span_ms=span,
              failures=dict(Counter(r['issue'] for r in batch if not r['success'])),
              peak_rss=max(x.get('peak_rss',0) for x in batch),
              peak_physical=max(x.get('peak_physical',0) for x in batch),
              concurrency=max(x.get('simultaneous',0) for x in batch),
              hands=sum(bool(x.get('handoff')) for x in batch))
    summary['per_minute']=round(summary['success']*60000/span,2) if span else None
    for name in ('first_ms','total_ms','prompt_tokens','completion_tokens','elapsed','tools','round_count','server_ms'):
        def value(row):
            if name=='round_count':
                return sum(x>0 for x in row.get('rounds',[]))
            if name=='elapsed' and not row['painted']:
                return None
            if name in ('first_ms','total_ms'):
                return next((e.get(name) for e in row['events'] if e.get(name) is not None),None)
            if name.endswith('tokens'):
                values=[e.get(name) for e in row['events']]
                return sum(values) if values and all(v is not None for v in values) else None
            return row.get(name)
        values=[value(r) for r in batch]
        summary[name]=[percentile(values,.5),percentile(values,.95),sum(v is not None for v in values)]
    summary['meets']=len(batch)>=20 and summary['concurrency']==summary['lanes'] and summary['success']*100>=95*len(batch)
    return summary


def config(members,lanes,count,tasknames,warmup):
    return dict(names=[x['name'] for x in members],lanes=lanes,count=count,warmup=warmup,
             tasks=tasknames,short=consult_samples.PREPARE,long=long.Q,
             seconds={k:b.seconds for k,b in budgets.TASKS.items()},
             evidence=list(long.EXPECTED.values()))


def exercise(path,artifacts,options,envvars,service,site,results):
    env=dict(os.environ,TEST_PORT=str(service.server_port),TEST_PATIENT_PORT=str(site.server_port),
        ARTIFACTS=str(artifacts),QA_TIMING=j(options),**envvars)
    with subprocess.Popen(['node',str(HERE/'latency.cjs')],env=env,stdout=subprocess.PIPE,text=True) as runner:
        for line in runner.stdout:
            row=json.loads(line)
            results.append(row)
            print(row['id'],row['elapsed'],row['mode'],row['issue'] or 'OK',flush=True)
        if runner.wait():
            raise RuntimeError('浏览器验证未完成，当前结果保留')
    with closing(connect(path)) as c:
        workspace.check_database(c)
        assert scalar(c,'SELECT count(*) FROM task')==3 and scalar(c,'SELECT count(*) FROM todo')==3
        assert not scalar(c,'SELECT count(*) FROM todo_action')
        assert not scalar(c,'SELECT count(*) FROM assist_use')
        versions=[x['draftId'] for x in results if x.get('draftId')]
        assert len(versions)==len(set(versions))
        assert scalar(c,'SELECT count(*) FROM assist_draft')==len(versions)
        assert scalar(c,'SELECT count(DISTINCT request) FROM assist_draft')==len(versions)
        assert not scalar(c,'SELECT count(*) FROM assist_draft WHERE eid!=todo')


def bench(name,size,lanes,count,tasknames,*,warmup=True):
    root=qa_exam.folder(name)
    root.mkdir(0o700,parents=True,exist_ok=True)
    run=root/f'{size}-{lanes}'
    run.mkdir(0o700)
    if count%lanes:
        raise ValueError('请求数必须是整轮并发的倍数')
    with tempfile.TemporaryDirectory(prefix='qa-bench-') as directory:
        path=Path(directory)/'qa-bench.sqlite3'
        members=fixture(path)
        options=config(members,lanes,count,tasknames,warmup)
        records={}
        results=[]
        with inference(size,slots=lanes,context=4096*lanes) as (cfg,server,cold):
            model.save_settings(cfg,path,'private')
            qa_exam.save(run/'conditions.json',dict(code=qa_exam.version(),runtime=qa_exam.sources_digest(),
                         cold_ms=cold,model=cfg['model'],slots=lanes,context=4096*lanes,options=options))
            with observe(server.pid,records),app.make_server(path,0) as service,app.patient_site(service,0) as site:
                worker=threading.Thread(target=service.serve_forever,kwargs={'poll_interval':.05},daemon=True)
                worker.start()
                try:
                    exercise(path,run,options,{'TEST_INVITES':j([p['path'] for p in members])},
                             service,site,results)
                finally:
                    service.shutdown()
                    worker.join()
                    for row in results:
                        row.update(records.get(row['id'],{}),lanes=lanes,size=size)
                        row.setdefault('events',[])
                        if row['task']=='consult':
                            row['tools']=row.get('checked',0)
                            row['rounds']=row.get('consult_chars',[])
                        if row['success'] and not (row['events'] and all(e.get('end')=='stop' for e in row['events'])):
                            row.update(success=False,issue='无完整推理记录')
                        if not row['success'] and any(e.get('status')==504 for e in row['events']):
                            row['issue']='推理超时'
                    qa_exam.save(run/'attempts.json',results)
        summary=[]
        for task in tasknames:
            group=[r for r in results if r['task']==task and r['index']>=0]
            assert len(group)==count
            report=summarize(group)
            summary.append(report)
            print(j(report),flush=True)
        qa_exam.save(run/'stats.json',summary)


if __name__=='__main__':
    os.umask(0o077)
    os.environ['CARESPAN_DISABLE_PARSER']='1'
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('size',choices=qa_exam.SIZES)
    parser.add_argument('lanes',type=int,choices=(1,3))
    parser.add_argument('--count',type=int,default=21)
    parser.add_argument('--tasks',nargs='+',choices=list(budgets.TASKS),default=list(budgets.TASKS))
    parser.add_argument('--no-warmup',action='store_true',help='仅供验证计时程序')
    args=parser.parse_args()
    bench(args.name,args.size,args.lanes,args.count,args.tasks,warmup=not args.no_warmup)
