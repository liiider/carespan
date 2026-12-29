"""V42 计时与失败统计本身的回归。只用显式标注的模拟时长，与真实计时分开。"""
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from catalog import connect, scalar,j
import app
import qa_latency as latency
import model
import qa_perf_report as perf


class Latency(unittest.TestCase):
    def test_recompute_every_row_and_separate_warmup(self):
        options=dict(warmup=True,count=21,lanes=3,tasks=list(perf.NAMES),seconds={'consult':15,'read':90,'draft':75})
        condition=dict(options=options,slots=3,context=12288)
        batch=[dict(id=f'{task}-{i}-{k}',task=task,lanes=3,size='test',started=10000+i*3000+k*100,
                    elapsed=2800 if i<0 else 700,success=True,issue='',painted=True,simultaneous=k+1,
                    index=i,lane=k,mode=mode,status=200,
                    events=[dict(first_ms=200,total_ms=600,prompt_tokens=80,completion_tokens=9,end='stop')])
               for task,mode in perf.MODES.items() for i in range(-1,7) for k in range(3)]
        expected=[latency.summarize([r for r in batch if r['task']==key and r['index']>=0]) for key in perf.NAMES]
        actual=perf.validate(condition,batch,expected,'test',3)
        self.assertTrue(all(g['meets'] for g in actual))
        self.assertEqual(perf.pair(actual[2],'elapsed',1000),'0.700 / 0.700')
        for change in (dict(lane=2),dict(started=500),dict(events=[]),dict(mode='records'),
                       dict(elapsed=420),dict(painted=False),dict(status=503)):
            bad=batch[:4]+[dict(batch[4],**change)]+batch[5:]
            with self.subTest(change=change),self.assertRaises(ValueError):
                perf.validate(condition,bad,expected,'test',3)
        with self.assertRaises(ValueError):
            perf.validate(condition,batch[:-1],expected,'test',3)
        with self.assertRaises(ValueError):
            perf.validate(condition,batch,[], 'test',3)

    def test_nearest_rank_keeps_all_failures_and_checks_concurrency(self):
        def attempt(i,success=True):
            return dict(id=str(i),task='draft',lanes=3,size='test',started=1000+i*100,elapsed=i*10,
                        success=success,issue='超时' if not success else '',painted=success,simultaneous=3,
                        events=[dict(first_ms=i,total_ms=i*8,prompt_tokens=100,completion_tokens=25)] if success else [])
        batch=[attempt(n) for n in range(1,21)]
        self.assertFalse(latency.summarize(batch[:19])['meets'])
        batch[-1]=attempt(20,False)
        r=latency.summarize(batch)
        self.assertTrue(r['meets'])
        self.assertEqual(r['success'],19)
        self.assertEqual(r['n'],20)
        self.assertEqual(r['first_ms'],[10,19,19])
        self.assertEqual(r['elapsed'],[100,190,19])
        self.assertEqual(r['failures'],{'超时':1})
        self.assertLess(r['per_minute'],600)
        batch.append(attempt(21,False))
        self.assertFalse(latency.summarize(batch)['meets'])
        sequential=[dict(attempt(i),simultaneous=1) for i in range(1,22)]
        self.assertFalse(latency.summarize(sequential)['meets'])

    def test_development_requests_use_realistic_parallel_cases_and_long_read(self):
        with tempfile.TemporaryDirectory(prefix='qa-latency-check-') as tmp:
            path=Path(tmp)/'qa-fixture.sqlite3'
            members=latency.fixture(path)
            self.assertEqual(len(members),3)
            with closing(connect(path)) as db:
                for i in (1,2,3):
                    patient=latency.Scope(db,None,bound_member=i)
                    for q in latency.consult_samples.PREPARE:
                        answer,prepared=latency.consulting.prepare(patient,i,q,[])
                        self.assertIsNone(answer)
                        self.assertTrue(prepared[1])
                import bookcase
                doctor=latency.Scope(db,latency.DOCTOR)
                summary=bookcase.ask(doctor,dict(question=latency.long.Q),model.disabled('private'))
                self.assertEqual({int(x['place']) for x in summary['sources']},set(latency.long.EXPECTED))
                self.assertEqual(scalar(db,'SELECT count(*) FROM todo_action'),0)


class TimingEndpoint(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        spec=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        data=json.loads(spec['messages'][-1]['content'])
        self.server.calls.append(len(spec['messages']))
        if self.server.late:
            time.sleep(16.5)
            return
        if '业务事实' in data:
            answer=dict(summary='核对本次回执。',reference=1,plan='核对附件。')
        elif '逐句原文' in data:
            answer={'重点':[2,3]}
        else:
            answer={'引用':[1]}
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        chunk={'choices':[{'delta':{'content':j(answer)},'finish_reason':'stop'}],
               'usage':{'prompt_tokens':50,'completion_tokens':10}}
        self.wfile.write(('data: '+j(chunk)+'\n\ndata: [DONE]\n').encode())


@contextmanager
def temporary(service):
    with service:
        worker=threading.Thread(target=service.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        worker.start()
        try:
            yield service
        finally:
            service.shutdown()
            worker.join()


def probe(path,artifacts):
    """浏览器计时器自检 + 真实 socket 超时。明确使用模拟服务，不产出性能表。"""
    artifacts.mkdir(parents=True,exist_ok=True)
    people=latency.fixture(path)
    with temporary(ThreadingHTTPServer(('127.0.0.1',0),TimingEndpoint)) as endpoint:
        endpoint.calls=[]
        endpoint.late=False
        cfg=dict(provider='local',model='qa-clock-only',
                 endpoint=f'http://127.0.0.1:{endpoint.server_port}/v1/chat/completions')
        model.save_settings(cfg,path,'private')
        attempts=[]
        observed={}
        with temporary(app.make_server(path,0)) as doctor,app.patient_site(doctor,0) as site,\
                latency.observe(os.getpid(),observed):
            options=latency.config(people,3,6,['consult','read','draft'],False)
            links={'TEST_INVITES':j([p['path'] for p in people])}
            latency.exercise(path,artifacts,options,links,doctor,site,attempts)
            assert len(attempts)==len(observed)==len(endpoint.calls)==18
            for row in attempts:
                metrics=observed[row['id']]['events']
                assert row['success'] and row['painted'],row
                assert len(metrics)==1 and metrics[0]['end']=='stop' and metrics[0]['first_ms'] is not None
            print('✓ 3 个并发页面、18 次模拟提交只校验计时与内容断言，不计入实测',flush=True)
        with closing(connect(path)) as db,db:
            doc=latency.Scope(db,latency.DOCTOR)
            latency.care.binding_revoke(doc,dict(member=1))
            invite=latency.care.invite_create(doc,dict(kind='rebind',member=1,hours=1))
        endpoint.late=True
        with temporary(app.make_server(path,0)) as doctor,app.patient_site(doctor,0) as site:
            env=dict(os.environ,TEST_PORT=str(doctor.server_port),TEST_PATIENT_PORT=str(site.server_port),
                     TEST_INVITES=j([invite['link']]),ARTIFACTS=str(artifacts))
            subprocess.run(['node',str(latency.HERE/'timeout.cjs')],env=env,check=True,timeout=90)
        assert len(endpoint.calls)==19
        with closing(connect(path)) as db:
            assert scalar(db,'SELECT count(*) FROM todo')==4
            assert scalar(db,'SELECT count(*) FROM todo WHERE handoff IS NOT NULL')==1
            assert scalar(db,'SELECT count(*) FROM task')==3
            assert scalar(db,'SELECT count(*) FROM assist_use')==0
