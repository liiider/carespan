"""独立虚构工作库，HTTP 测试使用进程内 socketpair，无需监听端口。"""
import asyncio
import base64
import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import agent_core
import app
import briefing as b
import care
import demo_seed
import model
import workspace
from agent_core.lab import frame
from agent_core.private import openai_demo_chat
from catalog import connect, j, scalar
from core import Fault, Scope, DOCTOR, stamp


class Deployment(unittest.TestCase):
    def test_migrate_and_isolate(self):
        with tempfile.TemporaryDirectory(prefix='qa-v12-') as folder:
            path = Path(folder)/'qa-old.sqlite3'
            workspace.initialize(path,'joined')
            with closing(connect(path)) as c,c:
                c.execute('DROP TABLE work_artifact')
                c.execute('DROP TABLE attachment_extract')
                c.execute("UPDATE meta SET value='11' WHERE key='schema'")
                before = list(map(tuple,c.execute('SELECT * FROM enrollment')))
            workspace.migrate(path)
            workspace.migrate(path)
            with closing(connect(path)) as c:
                workspace.check_database(c)
                self.assertEqual(workspace.schema_version(c),workspace.SCHEMA_VERSION)
                self.assertEqual(before,list(map(tuple,c.execute('SELECT * FROM enrollment'))))
                self.assertEqual(len(c.execute('PRAGMA foreign_key_list(attachment_extract)').fetchall()),3)
                self.assertRaises(Fault,demo_seed.reset,Scope(c,DOCTOR),{})
            for name in ('main','fresh','unmarked'):
                self.assertRaises(Fault,app.make_server,path.with_name(name+'.sqlite3'),0,deployment_mode='demo_cloud')
            link = path.with_name('demo-link.sqlite3')
            link.symlink_to(path)
            self.assertRaises(Fault,app.check_deployment,link,'demo_cloud')
            app.check_deployment(path,'demo_cloud',mount=True)
            self.assertRaises(Fault,app.check_deployment,path,'private',mount=True)
            with patch.dict(os.environ,OPENAI_API_KEY='qa-key',OPENAI_BASE_URL='https://example.invalid/v1'):
                cfg = model.demo_configuration(db_path=path,deployment_mode='demo_cloud')
                self.assertEqual(cfg['endpoint'],'https://example.invalid/v1/chat/completions')
                self.assertNotIn('qa-key',j(app.public_model(cfg)))
                self.assertEqual(model.demo_configuration(db_path=path)['provider'],'disabled')
                for provider in ('openai','custom'):
                    self.assertRaises(Fault,model.check_target,provider,cfg['endpoint'],'private')

    def test_demo_model_settings(self):
        with tempfile.TemporaryDirectory(prefix='qa-model-') as folder, patch.dict(os.environ,
                OPENAI_API_KEY='env-secret', OPENAI_BASE_URL='', CARESPAN_DEMO_MODEL=''):
            path = workspace.initialize(Path(folder)/'qa-model.sqlite3','demo')
            app.check_deployment(path,'demo_cloud',mount=True)
            mode = 'demo_cloud'
            initial = model.settings(path,mode)
            self.assertTrue(initial['env_key'])
            self.assertEqual(initial['profiles']['openai']['model'],'gpt-4.1-mini')
            self.assertEqual(model.demo_key(model.demo_openai(path)), 'env-secret')
            data = dict(provider='openai', model='qa', endpoint='https://example.invalid/v1')
            self.assertRaises(Fault,model.save_settings,data,path,mode)
            for key in ('qa-first','qa-replacement'):
                model.save_settings(dict(data,key=key),path,mode)
                cfg = model.demo_openai(path)
                self.assertEqual(model.demo_key(cfg),key)
                self.assertEqual(cfg['endpoint'],data['endpoint']+'/chat/completions')
                self.assertEqual(model.settings(path,mode)['profiles']['openai']['key_status'],'saved')
                self.assertNotIn(key,j(model.settings(path,mode)))
            model.save_settings(dict(data,model='qa-updated'),path,mode)
            self.assertEqual(model.demo_openai(path)['model'],'qa-updated')
            self.assertRaises(Fault,model.save_settings,dict(data,key='x'),path,'cloud')
            self.assertRaises(Fault,model.save_settings,dict(provider='openai',model='qa',key='x'),path,'private')
            self.assertRaises(Fault,model.save_settings,dict(data,provider='local'),path,'private')
            self.assertRaises(Fault,model.demo_candidate,dict(data,endpoint='https://other.invalid'),path)
            with patch.object(http.client,'HTTPSConnection') as client:
                response = client.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b'{"choices":[{"message":{"content":"pong"}}]}'
                self.assertTrue(model.test_connection(cfg)['ok'])
                sent = json.loads(client.return_value.request.call_args.kwargs['body'])
                self.assertEqual(sent['max_tokens'],16)
                self.assertFalse(sent['stream'])
                response.status = 401
                with self.assertRaisesRegex(Fault,'密钥无效'):
                    model.test_connection(cfg)

    def http_client(self, server):
        def call(route, data=None, cookie='',status=200, headers=None):
            with closing(http.client.HTTPConnection('127.0.0.1',8976)) as client:
                client.sock, peer = socket.socketpair()
                client.sock.settimeout(4)
                server.process_request(peer,('127.0.0.1',10000))
                client.request('POST' if data is not None else 'GET',route if route.startswith('/') else '/api/'+route,
                               j(data).encode() if data is not None else None,
                               {'Content-Type':'application/json','Cookie':cookie, **(headers or {})})
                response = client.getresponse()
                body = response.read()
                self.assertEqual(response.status,status,body[:150])
                if route=='/doctor':
                    self.assertIn('HttpOnly',response.getheader('Set-Cookie'))
                    return response.getheader('Set-Cookie').split(';')[0]
                if route=='doctor/login':
                    return next(v.split(';')[0] for k,v in response.getheaders()
                                if k.lower()=='set-cookie' and v.startswith('demo_'))
                return json.loads(body) if response.getheader('Content-Type').startswith('application/json') else body

        return call

    def test_sandbox_visitors(self):
        with tempfile.TemporaryDirectory(prefix='qa-sandbox-') as folder, patch.dict(os.environ,
                OPENAI_API_KEY='qa-secret', OPENAI_BASE_URL=''):
            path = workspace.initialize(Path(folder)/'qa-demo.sqlite3','demo')
            self.assertRaises(Fault,app.make_server,path,0,demo_sandbox=True)
            with patch.object(app.Server,'server_bind'), patch.object(app.Server,'server_activate'):
                server = app.make_server(path,0,deployment_mode='demo_cloud',demo_sandbox=True)
            self.addCleanup(server.server_close)
            server.server_port = 8976
            call = self.http_client(server)
            def login():
                session = call('/doctor')
                return session+'; '+call('doctor/login',dict(user='doctor',password='demo'),session)
            first, second = login(),login()
            self.assertNotEqual(first.split(';')[0],second.split(';')[0])
            self.assertEqual(len(server.sandbox.paths()),2)
            view = call('doctor/model-settings',cookie=first)
            self.assertTrue(view['fixed'] and view['enabled'])
            self.assertNotIn('qa-secret',j(view))
            call('doctor/model-settings',dict(key='change'),first,status=409)
            call('doctor/model-test',dict(key='change'),second,status=409)
            self.assertEqual(model.demo_key(server.provider),'qa-secret')
            with patch.dict(os.environ,OPENAI_API_KEY=''):
                call('workspace-run',dict(eid=1,mode='delegation',prompt='仅乙可见'),second)
                self.assertEqual(call('delegations',cookie=first),[])
                link = call('doctor/demo-upload-link',dict(eid=1),second)['link']
                call(link)
                raw = call('attachment/1',cookie=second)
                call('public/demo-upload',dict(token=link.split('/')[-1],name='only-b.png',
                                              data=base64.b64encode(raw).decode()))
                call('demo-reset',{},first)
                self.assertNotIn('only-b.png',j(call('case-workspace?eid=1',cookie=first)))
                self.assertIn('only-b.png',j(call('case-workspace?eid=1',cookie=second)))
                self.assertIn('仅乙可见',j(call('delegations',cookie=second)))
                with closing(connect(path)) as db:
                    self.assertEqual(scalar(db,'SELECT count(*) FROM sessions'),0)
                expired = server.sandbox.paths()[0]
                os.utime(expired,(1,1))
                server.sandbox.next_cleanup = 0
                server.sandbox.cleanup()
                self.assertFalse(expired.exists())

    def test_http_doctor_and_mobile(self):
        with tempfile.TemporaryDirectory(prefix='qa-http-') as folder, patch.dict(os.environ,
                OPENAI_API_KEY='',CARESPAN_DEMO_AUTO_EXTRACT='0'):
            path = workspace.initialize(Path(folder)/'qa-http.sqlite3','demo')
            with patch.object(app.Server,'server_bind'), patch.object(app.Server,'server_activate'):
                server = app.make_server(path,0,deployment_mode='demo_cloud',host='0.0.0.0',
                                         public_url='https://demo.example.org/')
            self.addCleanup(server.server_close)
            server.server_port = 8976

            call = self.http_client(server)
            call('today',status=401)
            auth = call('doctor/login',dict(user='doctor',password='demo'))
            def doctor(route,d=None):
                return call(route,d,auth)
            self.assertTrue(doctor('home')['demo_cloud'])
            self.assertEqual(doctor('home')['host'],'0.0.0.0')
            self.assertEqual(doctor('home')['public_url'],'https://demo.example.org')
            self.assertEqual(doctor('doctor/model-settings')['provider'],'openai')
            with patch.object(http.client,'HTTPSConnection') as service:
                response = service.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b'{"choices":[{"message":{"content":"pong"}}]}'
                result = doctor('doctor/model-test',dict(model='qa',key='test-only'))
                self.assertIn('elapsed_ms',result)
                self.assertFalse(doctor('doctor/model-settings')['enabled'])
            self.assertEqual(len(doctor('today')['cases']),3)
            request = dict(eid=2,mode='quick_query',prompt='汇总肌酐')
            events = doctor('doctor/workspace-run-stream',request).decode().strip().split('\n\n')
            self.assertTrue(events[0].startswith('event: progress'))
            self.assertTrue(events[-1].startswith('event: done'))
            self.assertEqual(json.loads(events[-1].split('data: ')[1]),doctor('workspace-run',request))
            self.assertIn(b'event: error',doctor('doctor/workspace-run-stream',dict(mode='invalid')))
            raw = doctor('attachment/1')
            with closing(connect(path)) as c,c:
                c.execute("""INSERT INTO device_binding(member,token_hash,expires,created,last_seen)
                          VALUES(1,?,?,?,?)""",(care.digest('qa'),care.after(1),stamp(),stamp()))
            mobile = 'device_binding_8976=qa'
            upload = dict(name='补交报告.png',data=base64.b64encode(raw).decode())
            task = doctor('doctor/followup-create',dict(eid=1,kind='report',confirmed=True))
            token = task['link'].split('/')[-1]
            fid = call('public/task-upload',dict(upload,token=token),mobile)['id']
            call('public/submit',dict(token=token,files=[fid]),mobile)
            view = doctor('case-workspace?eid=1')
            self.assertEqual(view['brief']['state'],'有新增资料')
            self.assertTrue(any(x['url'] for x in view['brief']['delta_items']))
            self.assertEqual(doctor('workspace-run',dict(eid=1,mode='visit_brief'))['state'],'已准备')
            fid = call('consult/upload',dict(upload,eid=1,round='r'),mobile)['id']
            call('consult/handoff',dict(eid=1,round='r',files=[fid],confirmed=True,question='补交'),mobile)
            self.assertEqual(doctor('case-workspace?eid=1')['brief']['state'],'有新增资料')
            self.assertIn('answer',doctor('workspace-run',dict(eid=1,mode='quick_query',prompt='肌酐')))
            item = doctor('workspace-run',dict(eid=1,mode='delegation',prompt='核对资料'))
            self.assertEqual(item,doctor('artifact?id='+str(item['id'])))
            self.assertEqual([item],doctor('delegations'))
            self.assertEqual(doctor('extract-run',dict(eid=1,attachment_id=4))['fields'][0]['status'],'留空待补填')
            self.assertTrue(doctor('demo-reset',{})['ok'])
            self.assertEqual(doctor('today')['counts']['cases'],3)
            self.assertEqual(doctor('delegations'),[])
            revision = doctor('home')['care_revision']
            link = doctor('doctor/demo-upload-link',dict(eid=2))['link']
            self.assertIn(b'entry.js',call(link,headers={'Host':'demo.example.org'}))
            call(link,headers={'Host':'other.invalid'},status=403)
            payload = dict(upload,token=link.split('/')[-1],eid=1)
            self.assertTrue(call('public/demo-upload',payload,headers={
                'Host':'demo.example.org','Origin':'https://demo.example.org'})['ok'])
            call('public/demo-upload',payload,status=410)
            self.assertNotEqual(revision,doctor('home')['care_revision'])
            today = doctor('today')
            self.assertEqual(today['cases'][0]['brief']['state'],'已准备')
            self.assertEqual(today['cases'][1]['brief']['state'],'有新增资料')
            self.assertTrue(any(x['kind']=='stale' and x['eid']==2 for x in today['alerts']))
            delta = today['cases'][1]['brief']['delta_items']
            item, = [x for x in delta if x['title']==upload['name']]
            self.assertTrue(item['url'] and item['ref'].startswith('A:'))
            alert, = [x for x in today['alerts'] if x['kind']=='stale' and x['eid']==2]
            self.assertEqual(alert['summary'].count(upload['name']),1)
            todo, = [t for t in today['todos'] if t['eid']==2]
            file, = todo['files']
            self.assertEqual(file['name'],upload['name'])
            self.assertEqual(doctor('attachment/'+str(file['id'])),raw)
            self.assertEqual(doctor('workspace-run',dict(eid=2,mode='visit_brief'))['state'],'已准备')
            doctor('doctor/model-settings',dict(provider='openai',key='qa-secret',model='qa-vision'))
            self.assertEqual(server.provider['model'],'qa-vision')
            link = doctor('doctor/demo-upload-link',dict(eid=1))['link']
            done = threading.Event()
            def extract(scope, data, tx):
                self.assertEqual(data['eid'],1)
                self.assertEqual(scope.demo_provider['model'],'qa-vision')
                done.set()
            with patch.object(b,'extract_attachment',side_effect=extract) as worker:
                call('public/demo-upload',dict(upload,token=link.split('/')[-1]))
                self.assertTrue(done.wait(3))
                server.wait_for_reports(1)
                worker.assert_called_once()
                self.assertFalse(server.report_jobs)
            with patch.object(server,'deployment_mode','private'):
                call('doctor/demo-upload-link',dict(eid=1),auth,status=403)
                call('public/demo-upload',{},status=404)
                call('doctor/model-test',{},auth,status=403)


class Workspace(unittest.TestCase):
    def setUp(self):
        self.c = workspace.memory('demo')
        self.addCleanup(self.c.close)
        self.s = Scope(self.c,DOCTOR)

    def test_auto_patient(self):
        for eid, prompt in [(1,'把林安整理成明日 MDT 讨论材料'), (2,'@周晴 汇总指标')]:
            item = b.workspace_run(self.s, dict(mode='delegation', prompt=prompt))
            self.assertEqual(b.artifact(self.s, dict(id=item['id']))['eid'], eid)
            self.assertTrue(item['blocks'])
        self.c.execute("UPDATE enrollment SET member=(SELECT member FROM enrollment WHERE id=1) WHERE id=2")
        question = dict(mode='delegation', prompt='@林安 汇总指标')
        result = b.workspace_run(self.s, question)
        self.assertEqual(result['kind'], 'clarify')
        self.assertEqual([x['eid'] for x in result['candidates']], [1,2])
        self.assertEqual(b.workspace_run(self.s, dict(question,eid=2))['eid'], 2)

    def test_global_question(self):
        view = b.today(self.s, {})
        with patch.object(b, 'generate', side_effect=AssertionError):
            for args in [dict(mode='delegation'), dict(mode='quick_query', eid='')]:
                result = b.workspace_run(self.s, dict(args, prompt='今天有哪些需要优先核对的？'))
                self.assertEqual(result['kind'], 'today_summary')
                self.assertTrue(result['answer'])
                self.assertEqual(result['alerts'], view['alerts'])
                self.assertEqual(result['cases'], view['cases'])

    def test_seed(self):
        from PIL import Image
        view = b.today(self.s,{})
        self.assertEqual([x['enrollment']['name'] for x in view['cases']],['林安','周晴','陈默'])
        self.assertIsNone(view['cases'][2]['brief'])
        for alert in view['alerts']:
            self.assertIn(alert['kind'], ('conflict','blank','stale','todo'))
            self.assertTrue(alert['patient_name'] and alert['program_title'])
            self.assertTrue(0 < len(alert['summary']) <= 60)
        self.assertEqual(view['todos'][0]['eid'],3)
        for raw, in self.c.execute('SELECT body FROM attachment'):
            with Image.open(BytesIO(raw)) as im:
                self.assertEqual(im.format,'PNG')
                im.verify()
        a = b.case_workspace(self.s,dict(eid=1))
        for word in ('左上肺','右下肺','CEA','反光','conflict'):
            self.assertIn(word,j(a['brief']))
        z = b.case_workspace(self.s,dict(eid=2))
        self.assertIn('source_compare',j(z['brief']))
        self.assertEqual([x['exam_date'][5:] for x in z['originals']],['12-18','11-18'])
        self.assertEqual(z['stats']['submission_count'],2)
        self.assertEqual(care.overview(self.s,dict(eid=2))['course']['readings'][0]['unit'],'μmol/L')
        table = next(x for x in z['brief']['blocks'] if x['type']=='longitudinal_table')
        for unit,values in [('μmol/L',['88.0','96.5','106.8']),('%',['6.4','6.8'])]:
            self.assertEqual([x['value'] for x in table['items'] if x['unit']==unit],values)
        self.assertIn('截屏裁切',j(z['brief']))

    def test_directory_and_checks(self):
        src = b.Sources(self.s,2)
        data = src.query()
        self.assertEqual([x['value'] for x in data['pending_extracts']],['96.5','6.4','106.8','6.8'])
        blank, = data['blank_extracts']
        self.assertEqual(blank['field_label'],'尿微量白蛋白')
        self.assertEqual(len(data['originals']),2)
        for group in ('verified','pending_extracts','blank_extracts','originals'):
            self.assertTrue(all(x['ref'] in src.seen for x in data[group]))
        block = dict(type='checklist',title='缺项',text='核对原件',refs=['R:1'])
        self.assertRaises(b.RecoverableToolError,b.validate_and_hydrate,src,dict(blocks=[block]))
        block.update(type='longitudinal_table',refs=['R:1','E:7'])
        self.assertEqual(len(b.validate_and_hydrate(src,dict(blocks=[block]))['citations']),2)
        block.update(refs=[blank['ref']])
        self.assertRaises(b.RecoverableToolError,b.validate_and_hydrate,src,dict(blocks=[block]))

    def test_vision_alias(self):
        self.s.deployment_mode='demo_cloud'
        self.c.execute("INSERT INTO meta VALUES('demo_cloud','1')")
        self.s.demo_provider=dict(provider='openai',deployment_mode='demo_cloud')
        alias = b.field('main_lesion_diameter','主病灶/残端 测量径线',reason='反光')
        with patch.object(b,'vision',return_value=[alias]):
            for value in (None,'7.0'):
                fields = b.extract_attachment(self.s,dict(eid=1,attachment_id=1))['fields']
                row, = [r for r in fields if '径线' in r['field_label']]
                self.assertEqual(row['engine'],'openai_vision')
                self.assertEqual(row['doctor_value'],value)
                self.assertEqual(row['status'],'医生已核实' if value else '留空待补填')
                if not value:
                    b.confirm(self.s,dict(eid=1,extract_id=row['id'],action='fill',value='7.0'))

    def test_confirm_and_refresh(self):
        x = b.case_workspace(self.s,dict(eid=1))['extracts'][0]['fields'][-1]
        self.assertIsNone(x['candidate_value'])
        d = dict(eid=1,extract_id=x['id'],action='fill',value='7.0')
        self.assertRaises(Fault,b.confirm,self.s,dict(d,eid=2))
        for action in ('fill','correct'):
            d.update(action=action,value='7.0' if action=='fill' else '8.0')
            updated = b.confirm(self.s,d)
            a = b.original(self.s,1,1)
            b.store_fields(self.c,a,[b.field('diameter','径线','99')],'qa')
            fields = b.extract_attachment(self.s,dict(eid=1,attachment_id=1))['fields']
            actual, = [r for r in fields if r['id']==updated['id']]
            for key in ('doctor_value','status','unit','confirmed_by','confirmed_at'):
                self.assertEqual(actual[key],updated[key])
            self.assertEqual(actual['candidate_value'],'99')
        self.assertEqual(b.artifact(self.s,dict(id=1))['state'],'需要复核')
        self.assertEqual(scalar(self.c,"SELECT count(*) FROM job WHERE kind='原件字段核对'"),2)
        d = dict(eid=1,mode='visit_brief')
        item = b.workspace_run(self.s,d)
        self.assertEqual(item['id'],b.workspace_run(self.s,d)['id'])
        self.c.execute("UPDATE enrollment SET state='已退出' WHERE id=1")
        result = b.artifact(self.s,dict(id=item['id']))
        self.assertEqual(result['state'],'已失效')
        self.assertNotIn('blocks',result)
        self.assertNotIn('林安',j(result))

    def test_same_member_and_round(self):
        other = care.join(self.s,dict(member=1,ref=self.s.enrollment(2)['program'],ver=1))['eid']
        doc = care.record(self.c,other,'医生记录','不可见','另一入组')
        src = b.Sources(self.s,1)
        tools = src.tools()
        def emit(ref,body='核对'):
            return asyncio.run(tools['emit_artifact'].read(dict(blocks=[dict(type='evidence_point',
                              title='核实',text=body,refs=[ref])])))
        self.assertRaises(agent_core.RecoverableToolError,emit,'E:3')
        self.assertRaises(agent_core.RunError,emit,'D:'+str(doc))
        self.assertRaises(agent_core.RunError,emit,'A:2')
        self.assertNotIn('另一入组',j(asyncio.run(tools['list'].read({}))))
        self.assertRaises(agent_core.RecoverableToolError,emit,'E:3','<script>')
        self.assertRaises(agent_core.RecoverableToolError,emit,'E:3','x'*1201)
        emit('E:3')
        self.assertIn('右下肺',b.validate_and_hydrate(src,src.spec)['citations'][0]['value'])

    def test_numeric_prose(self):
        src = b.Sources(self.s,2)
        src.seen.add('E:7')
        body = '术后 1 个月 / HbA1c'
        result = b.validate_and_hydrate(src,dict(blocks=[dict(type='evidence_point',
            title='第 1 页',text=body,refs=['E:7'])]))
        self.assertEqual(result['blocks'][0]['text'],body)
        self.assertEqual(result['citations'][0]['value'],'106.8')

    def test_undated_photo(self):
        fields = b.normalize([b.field('cr','肌酐','96.5','μmol/L','肌酐 96.5')],None)
        self.assertEqual(len(fields),2)
        self.assertEqual(fields[1]['field_key'],'exam_date')
        self.assertEqual(fields[1]['blank_reason'],'原图未识别到明确检查日期，请查看原件第 1 页后补填')
        b.store_fields(self.c,b.original(self.s,1,1),fields,'qa')
        row = self.c.execute("SELECT candidate_value,status FROM attachment_extract WHERE attachment=1 AND field_key='cr'").fetchone()
        self.assertEqual(tuple(row),('96.5','机读待核对'))

    def test_pi_directory_delivery(self):
        cfg = dict(provider='openai',deployment_mode='demo_cloud',model='qa')
        def block(kind, *refs):
            return dict(type=kind,title='核对',text='请核对原件',refs=list(refs))
        for eid, blocks, terms in [
                (1,[block('checklist','D:2','A:1','E:4'),block('conflict','D:1','E:3')],
                 ['左上肺','右下肺','CEA','径线']),
                (2,[block('checklist','E:13'),block('longitudinal_table','R:1','E:7','E:8','E:11','E:12')],
                 ['88.0','96.5','106.8','6.4','6.8','尿微量白蛋白'])]:
            src = b.Sources(self.s,eid,'汇总资料')
            responses = iter([frame(tool='emit_artifact',args=dict(blocks=blocks)),frame('已核对')])
            async def chat(messages,tools):
                for term in terms:
                    self.assertIn(term,j(messages))
                return next(responses)
            steps = []
            with patch.object(b,'openai_demo_chat',return_value=chat):
                spec, meta = b.generate(src,'delegation',cfg,emit=steps.append)
            self.assertEqual(meta['mode'],'pi')
            self.assertEqual(meta['calls'],1)
            self.assertIn('正在整理结构化卡片…',steps)
            result = b.validate_and_hydrate(src,spec)['blocks']
            self.assertEqual(result[-1]['type'],'checklist')
            self.assertEqual(result[0]['type'],blocks[-1]['type'])

    def test_pi_stages_only_complete_artifacts(self):
        spec = dict(blocks=[dict(type='longitudinal_table',title='肌酐',text='核实来源',refs=['E:7'])])
        responses = iter([frame(tool='list'),frame(tool='emit_artifact',args=spec,call_id='b'),frame('已核对')])
        async def chat(messages,tools):
            for term in ('尿微量白蛋白','106.8','96.5','基线检验','longitudinal_table'):
                self.assertIn(term,j(messages))
            return next(responses)
        self.s.deployment_mode='demo_cloud'
        self.s.demo_provider=dict(provider='openai',deployment_mode='demo_cloud',model='qa')
        self.c.execute("INSERT INTO meta VALUES('demo_cloud','1')")
        d = dict(eid=2,mode='delegation',prompt='查看肌酐')
        with patch.object(b,'openai_demo_chat',return_value=chat):
            result = b.workspace_run(self.s,d)
            self.assertEqual(result['engine_meta']['mode'],'pi')
            self.assertEqual(result['blocks'][0]['items'][0]['value'],'106.8')
            responses = iter([frame(tool='list'),frame(tool='emit_artifact',args=spec,call_id='b'),
                              frame(tool='read',args=dict(ref='A:1'),call_id='c')])
            self.assertRaises(Fault,b.workspace_run,self.s,dict(d,title='不得写入'))
            self.assertEqual(len(b.delegations(self.s,{})),1)

    def test_reset_rolls_back_and_private_stays_offline(self):
        with patch.object(b,'openai_demo_chat',side_effect=AssertionError):
            result = b.workspace_run(self.s,dict(eid=2,mode='quick_query',prompt='肌酐'))
            self.assertIn('106.8',result['answer'])
            self.assertEqual(result['engine_meta']['mode'],'deterministic_fallback')
            data = dict(eid=2,mode='delegation',prompt='肌酐',snapshot=result['snapshot'],signature=result['signature'])
            self.assertRaises(Fault,b.workspace_run,self.s,dict(data,eid=1))
            self.assertRaises(Fault,b.workspace_run,self.s,dict(data,snapshot='{}'))
            with patch.object(b,'generate',side_effect=AssertionError):
                saved = b.workspace_run(self.s,data)
                self.assertEqual(saved['blocks'],result['blocks'])
                self.assertEqual(saved['id'],b.workspace_run(self.s,data)['id'])
        self.s.deployment_mode='demo_cloud'
        with self.c:
            self.c.execute("INSERT INTO meta VALUES('demo_cloud','1')")
        with patch.object(demo_seed,'report',side_effect=RuntimeError),self.assertRaises(RuntimeError):
            with app.care_transaction(self.c,True):
                demo_seed.reset(self.s,{})
        workspace.check_database(self.c)
        self.assertEqual(b.today(self.s,{})['counts']['cases'],3)

    def test_vision_and_uncertainty(self):
        seen = []
        async def fake(messages,response_format):
            seen.append(messages)
            fields = [b.field('cr','肌酐','96.5','μmol/L','肌酐 96.5'),b.field('x','其他','3','','反光')]
            return j(dict(choices=[dict(message=dict(content=j(dict(fields=fields))))]))
        with patch.object(b,'openai_demo_chat',return_value=fake):
            b.extract_attachment(self.s,dict(eid=2,attachment_id=2))
            self.assertFalse(seen)
            self.s.deployment_mode='demo_cloud'
            self.c.execute("INSERT INTO meta VALUES('demo_cloud','1')")
            self.s.demo_provider=dict(provider='openai',deployment_mode='demo_cloud')
            result=b.extract_attachment(self.s,dict(eid=2,attachment_id=2))
            self.assertIn('data:image/png;base64,',j(seen))
            self.assertIsNone(result['fields'][-1]['candidate_value'])
            cr, = [r for r in result['fields'] if r['field_label']=='肌酐']
            self.assertEqual(cr['candidate_value'],'96.5')
        body = '肌酐：88\n肌酐：96\n报告日：2026-01-01'
        self.assertEqual([x['candidate_value'] for x in b.normalize(b.rules(body),None)[:2]],['88','96'])


class Pi(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_and_denial(self):
        async def wrong(args):
            raise agent_core.RecoverableToolError('请改引用号')
        events = []
        async def chat(messages,tools):
            if messages[-1]['role']=='tool':
                self.assertTrue(json.loads(messages[-1]['content'])['error']['recoverable'])
                return frame('<think>隐含思考</think>已核对')
            return frame(tool='read')
        options = dict(system='虚构',tools={'read':agent_core.Tool('核对',b.schema({}),wrong)},emit=events.append)
        result = await agent_core.run('核对',chat=chat,**options)
        self.assertEqual(result.text,'已核对')
        self.assertEqual(events[-1]['calls'],1)
        for name,error in [('read','纠错上限'),('write','未注册')]:
            async def repeat(messages,tools):
                return frame(tool=name,call_id=str(len(messages)))
            with self.assertRaisesRegex(agent_core.RunError,error):
                await agent_core.run('核对',chat=repeat,**options)

    async def test_cancel_closes_active_socket(self):
        a,peer = socket.socketpair()
        self.addCleanup(peer.close)
        cfg = dict(model='qa',endpoint='http://127.0.0.1/v1/chat/completions')
        with patch.object(model,'demo_key',return_value='qa'),patch.object(http.client.HTTPConnection,
                'connect',lambda client:setattr(client,'sock',a)):
            task = asyncio.create_task(openai_demo_chat(cfg)([],[]))
            peer.settimeout(2)
            self.assertIn(b'POST',await asyncio.to_thread(peer.recv,8192))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            while await asyncio.to_thread(peer.recv,8192):
                pass
            self.assertEqual(a.fileno(),-1)
