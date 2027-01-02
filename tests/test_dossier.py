"""仅使用虚构入组、内存库和进程内 HTTP 连接。"""
import asyncio
import csv
import io
import zipfile
import http.client
import json
import socket
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import app
import briefing as b
import dossier as d
import workspace
from catalog import j, rows
from core import Fault, Scope, day, stamp, create_session


class Dossier(unittest.TestCase):
    def setUp(self):
        self.c = workspace.memory('demo')
        self.addCleanup(self.c.close)
        self.s = Scope(self.c,'doctor')

    def tool(self, src, name, **args):
        return asyncio.run(src.tools()[name].read(args))

    def test_dates_and_claims(self):
        self.c.execute('DELETE FROM document_detail WHERE document=2')
        self.c.execute('DELETE FROM attachment_envelope WHERE attachment=1')
        self.c.execute("DELETE FROM attachment_extract WHERE field_key='report_date'")
        src = b.Sources(self.s,1)
        data = json.loads(src.directory())
        doc = data['documents'][1]
        self.assertIsNone(doc['occurred_at'])
        self.assertTrue(doc['recorded_at'])
        self.assertNotIn('date',doc)
        a = data['originals'][0]
        self.assertIsNone(a['report_date'])
        self.assertTrue(a['received_at'] and a['exam_date'])
        fields = b.normalize(b.rules('报告日：2026-12-10'), '2026-12-11')
        self.assertEqual(fields[-1]['field_key'],'exam_date')
        self.assertTrue(fields[-1]['blank_reason'])
        self.assertIsNone(b.validate_claims(
            dict(text='上传日期2026-12-11'),
            [dict(ref='D:2',title='2026年随访',content='12月11日上传',created='2026-12-24')]))
        for claim in ['首次启用日期是 12 月 24 日','请继续用药','报告日为2026-12-18']:
            spec = dict(blocks=[dict(type='structured_draft',title='核对',text='',refs=['D:2','A:1'],
                                     patient_message=claim)])
            with self.assertRaises(b.RecoverableToolError):
                b.validate_and_hydrate(src,spec)

    def test_packages(self):
        packages = json.loads(Path(d.__file__).with_name('clinical_templates.json').read_text())
        self.assertEqual({k:len(v) for k,v in packages.items()},{'内分泌与肾病':15,'胸外科术后':4})
        for specialty, cards in packages.items():
            for m in cards:
                self.assertEqual(m['specialty'],specialty)
                self.assertTrue(m['ucum'])
                self.assertEqual(d.DEFAULT_METRICS[m['metric_key']]['loinc'],m['loinc'])
        m = d.save_metric(self.s,dict(metric_key='creatinine',ref_high=100))
        self.assertEqual((m['loinc'],m['ucum']),('14682-9','umol/L'))
        self.assertEqual(d.DEFAULT_METRICS['sbp']['ucum'],'mm[Hg]')
        self.assertEqual(d.DEFAULT_METRICS['fev1_pct']['ref_low'],80)

    def test_optional_columns_and_occurred(self):
        self.c.execute("UPDATE document_detail SET occurred='2025-08-13' WHERE document=2")
        src = b.Sources(self.s,1)
        src.directory()
        item = dict(type='evidence_point',title='记录',text='',refs=['D:2'],
                    doctor_notes='检查日期为2025-08-13',patient_message=None)
        draft = dict(item,type='structured_draft',doctor_notes=None)
        a,z = b.validate_and_hydrate(src,dict(blocks=[item,draft]))['blocks']
        self.assertEqual(a['text'],item['doctor_notes'])
        for k in ('doctor_notes','patient_message'):
            self.assertEqual(b.BLOCK['properties'][k]['type'],['string','null'])
            self.assertNotIn(k,a)
            self.assertEqual(z[k],'')
        with self.assertRaises(b.RecoverableToolError):
            b.validate_and_hydrate(src,dict(blocks=[dict(item,text='报告日期为2025-08-13')]))

    def test_saved_checklist_refresh(self):
        view = b.case_workspace(self.s,dict(eid=1))
        x = next(x for x in view['extracts'][0]['fields'] if x['status']=='留空待补填')
        b.confirm(self.s,dict(eid=1,extract_id=x['id'],action='fill',value='7.0'))
        view = b.case_workspace(self.s,dict(eid=1))
        item, = [p for block in view['brief']['blocks'] if block['type']=='checklist'
                 for p in block['items'] if p['ref']==x['ref']]
        self.assertEqual((item['status'],item['value']),('医生已核实','7.0'))

    def test_candidates(self):
        a = b.original(self.s,1,1)
        fields = b.normalize(b.rules('肌酐：88 μmol/L\n肌酐：1.2 mg/dL'),None)
        for _ in range(2):
            b.store_fields(self.c,a,fields,'qa')
        saved = rows(self.c,"SELECT * FROM attachment_extract WHERE attachment=1 AND canonical_key='creatinine' ORDER BY id")
        self.assertEqual([x['field_key'] for x in saved],['creatinine','creatinine#2'])
        self.assertEqual([x['candidate_value'] for x in saved],['88','1.2'])
        self.assertEqual(saved[-1]['normalized_value'],106.08)
        self.assertEqual(saved[-1]['abnormal_flag'],'H')

    def test_comparability(self):
        a = dict(field_label='Scr',value='88',unit='μmol/L',exam_date='2026-11-18',attachment_id=1)
        z = dict(a,value='1.2',unit='mg/dL',exam_date='2026-12-18',attachment_id=2)
        def series(last,env=None):
            return d.compile_series([last,a],env or {},d.DEFAULT_METRICS)[0]
        g = series(z)
        self.assertEqual((g['delta'],g['direction'],g['chart_ready']),(18.08,'上升',True))
        self.assertIn('换算',g['comparability_note'])
        self.assertEqual(g['points'][1]['value'],'1.2')
        for bad in [series(dict(z,unit='mg')),series(dict(z,value='<1.2')),
                    series(z,{2:dict(notes=['酶法与苦味酸法不可直接比对'])})]:
            self.assertFalse(bad['comparable'])
            self.assertIsNone(bad['delta'])
            self.assertIn('暂不合并',bad['trend_summary'])

    def test_hydration(self):
        a = b.original(self.s,1,1)
        fields = [b.field('albumin','尿微量白蛋白',v,u) for v,u in [('45','mg/L'),('180','mg/24h')]]
        b.store_fields(self.c,a,fields,'qa')
        src = b.Sources(self.s,1)
        refs = [x['ref'] for x in src.query()['pending_extracts'] if x['unit']]
        draft = dict(type='structured_draft',title='沟通',text='',refs=refs,
                     doctor_notes='核对标本',patient_message='请补充完整报告。')
        spec = dict(blocks=[dict(type='longitudinal_table',title='尿蛋白',text='持续升高',refs=refs),draft])
        table,msg = b.validate_and_hydrate(src,spec)['blocks']
        self.assertEqual({x['canonical_key'] for x in table['groups']},{'urine_albumin_conc','urine_albumin_24h'})
        self.assertNotIn('持续升高',table['text'])
        self.assertIn('不可比',table['text'])
        self.assertEqual(msg['doctor_notes'],draft['doctor_notes'])
        self.assertEqual(msg['patient_message'],draft['patient_message'])

    def test_template(self):
        m = d.save_metric(self.s,dict(metric_key='creatinine',ref_high=110))
        self.assertTrue(m['overridden'])
        self.assertFalse(m['is_custom'])
        def latest():
            view = b.case_workspace(self.s,dict(eid=2))
            return next(x for x in view['series'] if x['canonical_key']=='creatinine')['points'][-1]
        self.assertEqual(latest()['abnormal_flag'],'N')
        d.delete_metric(self.s,m['id'])
        self.assertEqual(latest()['abnormal_flag'],'H')
        custom = d.save_metric(self.s,dict(metric_key='qa',label='虚构指标',aliases=['QA-A'],canonical_unit='分'))
        self.assertTrue(custom['is_custom'])
        self.assertEqual(d.enrich_field(dict(field_label='QA-A'),d.list_metrics(self.s))['canonical_key'],'qa')
        self.assertRaises(Fault,d.list_metrics,Scope(self.c,'patient'))

    def test_library_and_enrollment(self):
        self.c.execute('UPDATE enrollment SET member=1 WHERE id=2')
        src = b.Sources(self.s,1)
        overview = json.loads(src.directory())['overview']
        self.assertTrue(overview['experience'][0]['ref'].startswith('K:'))
        page = overview['literature'][0]
        ref = page['ref']
        self.assertIn(ref,j(self.tool(src,'list',domain='literature')))
        body = self.tool(src,'read',ref=ref)['body']
        self.assertIn(ref,j(self.tool(src,'grep',term=body[:8])))
        self.assertNotIn('E:7',src.refs)
        self.assertRaises(b.ToolBlocked,self.tool,src,'read',ref='E:7')
        self.c.execute('UPDATE kb_file SET disabled=1')
        self.assertNotIn(ref,b.Sources(self.s,1).refs)
        self.assertRaises(Fault,d.read_literature_page,self.s,ref)

    def test_large_chart(self):
        self.c.execute("UPDATE document SET content='青霉素严重过敏' WHERE id=1")
        for i in range(35):
            self.c.execute("INSERT INTO document(eid,headline,content) VALUES(1,?,?)",('病程'+str(i),'记录'*300))
        b.store_fields(self.c,b.original(self.s,1,1),[b.field('cr','肌酐',str(i),'μmol/L') for i in range(65)],'qa')
        src = b.Sources(self.s,1)
        summary = src.directory()
        self.assertLess(len(summary),12000)
        self.assertIn('青霉素严重过敏',summary)
        self.assertEqual(json.loads(summary)['series_index'][0]['count'],65)
        cursor, refs = 0,[]
        while cursor is not None:
            page = self.tool(src,'query',metric='肌酐',cursor=cursor,status='机读待核对')
            self.assertLess(len(json.dumps(page,ensure_ascii=False)),8000)
            self.assertEqual(page['total'],65)
            refs.extend(x['ref'] for x in page['items'])
            cursor = page['next_cursor']
        self.assertEqual(len(set(refs)),65)
        table = dict(type='longitudinal_table',title='逐条核对',text='',refs=refs)
        self.assertEqual(len(b.validate_and_hydrate(src,dict(blocks=[table]))['citations']),65)

    def test_vision(self):
        env = dict(document_type='生化',institution='虚构院区',body_site='',specimen='血清',exam_date='2026-12-09',
                   report_date='2026-12-10',conclusion_raw='',notes=['第1页 酶法不可直接比对'])
        x = dict(b.field('creatinine','肌酐','88','μmol/L','肌酐 88'),reference_raw='44-80',abnormal_flag='↑',
                 method='酶法',specimen='血清')
        async def fake(messages,response_format):
            self.assertTrue(response_format['json_schema']['strict'])
            return j(dict(choices=[dict(message=dict(content=j(dict(envelope=env,fields=[x]))))]))
        with patch.object(b,'configured',return_value={'model':'qa'}),patch.object(b,'openai_demo_chat',return_value=fake):
            b.extract_attachment(self.s,dict(eid=2,attachment_id=2))
        view = b.case_workspace(self.s,dict(eid=2))
        self.assertEqual(view['envelopes'][2]['institution'],'虚构院区')
        self.assertEqual(view['originals'][0]['report_date'],'2026-12-10')
        self.assertEqual(view['originals'][0]['exam_date'],'2026-12-09')
        self.assertEqual(view['extracts'][0]['fields'][2]['abnormal_flag'],'↑')
        self.assertEqual(view['extracts'][0]['fields'][2]['reference_raw'],'44-80')

    def test_v12_upgrade(self):
        import test_digital_migration
        from catalog import connect
        with tempfile.TemporaryDirectory(prefix='qa-v13-') as folder:
            path = Path(folder)/'qa-old.sqlite3'
            test_digital_migration.Migration().make_old(path,12)
            with closing(connect(path)) as c,c:
                c.execute("""INSERT INTO attachment_extract(eid,doc,attachment,attachment_sha,field_key,
                    field_label,candidate_value,doctor_value,status,created,updated) VALUES
                    (1,1,1,'qa','cr','肌酐','80','81','医生已订正','2026-12-01','2026-12-01')""")
            workspace.migrate(path)
            workspace.migrate(path)
            with closing(connect(path)) as c:
                self.assertEqual(workspace.schema_version(c),'14')
                x, = rows(c,'SELECT * FROM attachment_extract')
                self.assertEqual((x['doctor_value'],x['candidate_value'],x['canonical_key']),('81','80',''))

    def test_http(self):
        import test_workspace_v12
        with tempfile.TemporaryDirectory(prefix='qa-metrics-') as folder:
            path = workspace.initialize(Path(folder)/'qa-metrics.sqlite3','empty')
            with patch.object(app.Server,'server_bind'),patch.object(app.Server,'server_activate'):
                server = app.make_server(path,0)
            with server:
                server.server_port=8976
                call = test_workspace_v12.Deployment.http_client(self,server)
                call('doctor/metrics',status=401)
                cookie = call('doctor/login',dict(user='doctor',password='demo'))
                self.assertEqual(len(call('doctor/metrics',cookie=cookie)),19)
                item = call('doctor/metrics',dict(metric_key='qa',label='虚构'),cookie)
                with closing(http.client.HTTPConnection('127.0.0.1',8976)) as conn:
                    conn.sock,peer=socket.socketpair()
                    server.process_request(peer,('127.0.0.1',10000))
                    conn.request('DELETE','/api/doctor/metrics/'+str(item['id']),headers={'Cookie':cookie})
                    self.assertEqual(conn.getresponse().status,200)
                self.assertEqual(len(call('doctor/metrics',cookie=cookie)),19)


class Specialty(unittest.TestCase):
    def seeded(self,key):
        c=workspace.connect(':memory:')
        self.addCleanup(c.close)
        workspace.populate(c,'demo',key)
        return Scope(c,'doctor')

    def test_v14_isolation_and_checks(self):
        import sqlite3
        import test_digital_migration
        import demo_seed
        with tempfile.TemporaryDirectory(prefix='qa-v14-') as folder:
            path=Path(folder)/'qa-upgrade.sqlite3'
            test_digital_migration.Migration().make_old(path,13)
            workspace.migrate(path)
            with closing(workspace.connect(path)) as c:
                self.assertEqual(workspace.schema_version(c),'14')
                c.execute("""INSERT INTO enrollment(member,program,ver,state,stage,started)
                             SELECT member,program,ver,'已完成',stage,started FROM enrollment""")
                write=demo_seed.writer(c,1)
                write('S','surgery','手术','2026-02-01','D:1',side='右',lobe='上叶',approach='胸腔镜',resection='楔形切除')
                write('N','lesion','对侧结节','2026-02-02','D:2',side='左',lobe='下叶')
                demo_seed.writer(c,2)('S','surgery','另一次入组','2026-02-02','D:3',side='左')
                self.assertFalse(d.compile_checks(c,1)['checks'])
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute('UPDATE clinical_fact SET eid=2 WHERE entity_id=1')
                write('S','surgery','手术','2026-02-03','D:2',side='左',lobe='下叶',approach='开胸',resection='肺叶切除')
                checks=d.compile_checks(c,1)['checks']
                self.assertEqual({x['field_key'] for x in checks},{'side','lobe','approach','resection'})
                self.assertTrue(all(x['refs']==['D:1','D:2'] for x in checks))
                self.assertFalse(d.compile_checks(c,2)['checks'])

    def test_lung(self):
        s=self.seeded('thoracic')
        view=b.today(s,{})
        self.assertEqual([x['enrollment']['name'] for x in view['cases']],['林安','沈清','顾明','陈默'])
        self.assertEqual(len([x for x in view['alerts'] if x['eid']==1 and x['kind']=='conflict']),3)
        self.assertTrue(any(x['eid']==3 and '心内科' in x['title'] for x in view['alerts']))
        first,second=b.case_workspace(s,dict(eid=2))['lesions']
        self.assertEqual([x['diameter'] for x in first['rows']],list('5568')+['10'])
        self.assertIn('出现实性成分',first['rows'][3]['change'])
        self.assertIn('+2 mm',first['rows'][4]['change'])
        self.assertTrue(all(not x['change'] for x in second['rows']))
        self.assertEqual(len(second['rows']),5)
        if workspace.CATALOG.is_file():
            self.assertEqual(s.db.execute("SELECT count(*) FROM asset WHERE ref IN ('A01','S01')").fetchone()[0],2)

    def test_renal(self):
        s=self.seeded('endocrine')
        authors=s.db.execute("SELECT DISTINCT author FROM reading WHERE basis='复诊监测记录'")
        self.assertEqual({row[0] for row in authors},{'Dr. Claire'})
        view=b.today(s,{})
        self.assertEqual([x['enrollment']['name'] for x in view['cases']],['周晴','许宁','韩梅'])
        data=b.case_workspace(s,dict(eid=1))
        self.assertIn('RASi · 调药后复查血钾',data['profile']['risks'])
        self.assertEqual(sum(x['field_key']=='hypoglycemia' for x in data['checks']),2)
        self.assertFalse(data['lesions'])
        keys=[x['key'] for x in data['joint_matrix']['rows']]
        self.assertEqual(keys,['hba1c','glucose','creatinine','egfr','uacr','urine_albumin_conc','potassium','sbp','events'])
        if workspace.CATALOG.is_file():
            self.assertTrue(s.db.execute("SELECT 1 FROM assessment WHERE asset='S02' AND eid=2").fetchone())
            self.assertIn('UACR',j(rows(s.db,'SELECT body FROM kb_page')))
        self.assertIn('RASi',b.Sources(s,1).directory())

    def test_switch(self):
        import test_workspace_v12
        with tempfile.TemporaryDirectory(prefix='qa-dual-') as folder:
            path=workspace.initialize(Path(folder)/'qa-dual.sqlite3','demo')
            with patch.object(app.Server,'server_bind'),patch.object(app.Server,'server_activate'):
                host=app.make_server(path,0,deployment_mode='demo_cloud')
            with host:
                host.server_port=8976
                call=test_workspace_v12.Deployment.http_client(self,host)
                def login(route,key,cookie=''):
                    with closing(http.client.HTTPConnection('127.0.0.1',8976)) as conn:
                        conn.sock,peer=socket.socketpair()
                        host.process_request(peer,('127.0.0.1',10000))
                        conn.request('POST','/api/doctor/'+route,j(dict(specialty=key)).encode(),
                                     {'Content-Type':'application/json','Cookie':cookie})
                        res=conn.getresponse()
                        self.assertEqual(res.status,200,res.read())
                        cookies=[v for k,v in res.getheaders() if k.lower()=='set-cookie']
                        self.assertIn(f'demo_8976_specialty={key}; Path=/; HttpOnly; SameSite=Lax',cookies)
                        return '; '.join(v.split(';')[0] for v in cookies)
                call('doctor/switch-specialty',dict(specialty='thoracic'),status=401)
                a=login('login','thoracic')
                self.assertEqual(call('home',cookie=a)['specialty'],'thoracic')
                link=call('doctor/demo-upload-link',dict(eid=1),a)['link']
                z=login('switch-specialty','endocrine',a)
                self.assertEqual(call('home',cookie=z)['specialty'],'endocrine')
                call('today',cookie=z.replace('endocrine','thoracic'),status=401)
                call('doctor/demo-reset?_workspace=thoracic',{},z,status=401)
                call('doctor/demo-reset?_workspace=endocrine',{},z)
                self.assertEqual(len(call('today',cookie=z)['cases']),3)
                self.assertEqual(len(call('today',cookie=a)['cases']),4)
                self.assertIn(b'entry.js',call(link,cookie=z))
                for site in host.specialties.values():
                    self.assertEqual(site.config_path,path.resolve())
                import base64
                import care
                from core import stamp
                upload=dict(token=link.rsplit('/',1)[1],name='复查.png',
                            data=base64.b64encode(call('attachment/1',cookie=a)).decode())
                with patch.object(app.SpecialtyWorkspace,'after_upload'):
                    self.assertTrue(call('public/demo-upload',upload,z)['ok'])
                call('public/demo-upload',upload,z,status=410)
                self.assertEqual(call('case-workspace?eid=1',cookie=z)['brief']['state'],'已准备')
                self.assertEqual(call('case-workspace?eid=1',cookie=a)['brief']['state'],'有新增资料')
                for cookie,key,name in [(a,'thoracic','Dr. Alex'),(z,'endocrine','Dr. Claire')]:
                    invite=call('doctor/invite-create',dict(kind='register'),cookie)['link']
                    self.assertIn(name.encode(),call(invite))
                    self.assertEqual(call('public/invite?token='+invite.split('/')[-1])['doctor_name'],name)
                    token=care.secrets.token_urlsafe(32)
                    with closing(workspace.connect(host.specialties[key].db_path)) as db,db:
                        db.execute("""INSERT INTO device_binding(member,token_hash,expires,created,last_seen)
                                      VALUES(1,?,?,?,?)""",(care.digest(token),care.after(1),stamp(),stamp()))
                    phone='device_binding_8976='+token
                    self.assertIn(name.encode(),call('/consult',cookie=phone))
                    self.assertEqual(call('consult/session',cookie=phone)['doctor_name'],name)
                    task=call('doctor/followup-create',dict(eid=1,kind='report',confirmed=True),cookie)['link']
                    self.assertIn(name.encode(),call(task))
                    self.assertEqual(call('public/task?token='+task.split('/')[-1],cookie=phone)['doctor_name'],name)
                with patch.dict('os.environ',OPENAI_API_KEY=''):
                    call('doctor/model-settings',dict(provider='openai',model='qa-shared',
                         endpoint='https://example.invalid/v1',key='fictional-qa-key'),a)
                    settings=call('doctor/model-settings',cookie=z)
                    self.assertEqual(settings['profiles']['openai']['model'],'qa-shared')
                    self.assertEqual(settings['profiles']['openai']['key_status'],'saved')

    def test_no_reference(self):
        import demo_seed
        with tempfile.TemporaryDirectory(prefix='qa-no-catalog-') as folder, patch.object(demo_seed,'CATALOG',Path(folder)/'missing'):
            for key in d.SPECIALTIES:
                s=self.seeded(key)
                self.assertTrue(d.literature_catalog(s))
                self.assertTrue(b.today(s,{})['cases'])

    def test_mdt_and_archive(self):
        for key,eid in [('thoracic',1),('thoracic',2),('endocrine',1),('endocrine',3)]:
            s=self.seeded(key)
            src=b.Sources(s,eid)
            sheet=d.compile_mdt(s,src)
            self.assertEqual(sheet,d.compile_mdt(s,src))
            self.assertEqual(len(sheet['blocks']),9)
            self.assertEqual(sheet['final_decision'],'')
            final=sheet['blocks'][-1]
            self.assertEqual((final['type'],final['items'],final['text']),('final_decision',[],''))
            options,=[x['options'] for x in sheet['blocks'] if x['type']=='decision_options']
            self.assertEqual([o['option'] for o in options],list('ABC'))
            for option in options:
                self.assertTrue(option['basis'] and option['risks'] and option['pending'])
                self.assertTrue(set(option['basis'])<=src.refs.keys())
                self.assertTrue(any(x['text']==option['evidence'] and x['refs']==option['basis']
                                    for block in sheet['blocks'] for x in block['items']))
            saved=b.mdt_sheet(s,dict(eid=eid))
            self.assertEqual(saved['kind'],'delegation')
            self.assertEqual(saved['id'],b.mdt_sheet(s,dict(eid=eid))['id'])
            s.db.execute("INSERT INTO decision(eid,title) VALUES(?,'新的决定')",(eid,))
            old=b.artifact(s,dict(id=saved['id']))
            self.assertEqual(old['blocks'],sheet['blocks'])
            self.assertNotEqual(old['state'],'已准备')
            self.assertIn('新的决定',j(b.mdt_sheet(s,dict(eid=eid))))

    def test_guidance_allowlist(self):
        for key,eid,wanted in [('thoracic',1,['CEA']),('thoracic',3,['心内科会诊','用药']),
                               ('endocrine',1,['血钾','尿微量白蛋白','药品清单'])]:
            s=self.seeded(key)
            secret='内部诊断 A/B/C 手术侧别不一致 术式错误'
            s.db.execute('UPDATE followup_plan SET content=?',(secret,))
            s.db.execute("UPDATE clinical_fact SET field_label=?,value=? WHERE field_key='diagnosis'",(secret,secret))
            s.db.execute("UPDATE clinical_fact SET field_label=? WHERE category IN ('decision','event')",(secret,))
            src=b.Sources(s,eid)
            draft=d.compile_guidance(s,src)
            for forbidden in ['诊断','A/B/C','侧别','术式','不一致','肺叶','切除','开胸','胸腔镜','左','右']:
                self.assertNotIn(forbidden,j(draft))
            for word in wanted:
                self.assertIn(word,draft['content'])
            self.assertTrue(all('□ '+x in draft['content'] for x in draft['items']))
            if src.plans:
                self.assertEqual(draft['due'],src.plans[0]['due'])

    def test_cohort(self):
        expected={
            'thoracic':{'postop':['林安'],'egfr_pos':['林安'],'nodule_watch':['沈清'],'pending_checks':['林安','顾明']},
            'endocrine':{'ckd_g3':['周晴'],'renal_abnormal':['周晴'],'hypoglycemia':['周晴','许宁'],'med_gap':['周晴']}}
        for specialty,groups in expected.items():
            s=self.seeded(specialty)
            result=app.cohort(s,{})
            self.assertEqual([x['key'] for x in result['cohort_filters']],list(groups))
            for key,names in groups.items():
                self.assertCountEqual([m['name'] for m in result['people']
                                       if any(t['key']==key and t['reason'] for t in m['cohort_tags'])],names)
            other,=expected.keys()-{specialty}
            self.assertEqual(d.cohort_tags(s.db,1,other),[])
            self.assertRaises(Fault,app.cohort,Scope(s.db,'patient'),{})
        s.db.execute("UPDATE clinical_fact SET clinical_date=? WHERE field_key='hypoglycemia'",(day(-31),))
        self.assertNotIn('hypoglycemia',j(d.cohort_tags(s.db,1,'endocrine')))
        s=self.seeded('thoracic')
        s.db.execute("UPDATE clinical_fact SET value='EGFR 阴性，其他阳性' WHERE field_key='gene'")
        self.assertNotIn('egfr_pos',j(d.cohort_tags(s.db,1,'thoracic')))

    def test_guidance_and_export_http(self):
        import care
        import test_workspace_v12
        with tempfile.TemporaryDirectory(prefix='qa-wave2-') as folder:
            path=workspace.initialize(Path(folder)/'qa-wave2.sqlite3','demo')
            with patch.object(app.Server,'server_bind'),patch.object(app.Server,'server_activate'):
                host=app.make_server(path,0,deployment_mode='demo_cloud')
            with host:
                host.server_port=8976
                call=test_workspace_v12.Deployment.http_client(self,host)
                with closing(workspace.connect(host.specialties['thoracic'].db_path)) as db,db:
                    cookie='demo_8976_specialty=thoracic; demo_8976_doctor='+create_session(db,'doctor')['token']
                    token=care.secrets.token_urlsafe(32)
                    db.execute("""INSERT INTO device_binding(member,token_hash,expires,created,last_seen)
                                  VALUES(1,?,?,?,?)""",(care.digest(token),care.after(1),stamp(),stamp()))
                    db.execute('UPDATE enrollment SET member=1 WHERE id=2')
                    db.execute("UPDATE attachment SET name='../../非法\\路径.png' WHERE eid=1")
                    db.execute("INSERT INTO attachment(eid,name,body) VALUES(1,'../同名.png',?)",(b'local',))
                    db.execute("INSERT INTO attachment(eid,name,body) VALUES(2,'跨入组.png',?)",(b'other-enrollment',))
                    db.execute("INSERT INTO document(eid,headline,content) VALUES(2,'禁止混入','另一入组')")
                call('doctor/case-export?eid=1',status=401)
                call('doctor/case-export?eid=999',cookie=cookie,status=404)
                call('doctor/case-export?eid=1&_workspace=endocrine',cookie=cookie,status=401)
                call('doctor/guidance-send',dict(eid=1),status=401)
                self.assertEqual(len(call('doctor/cohort',cookie=cookie)['cohort_filters']),4)
                self.assertEqual(call('doctor/mdt-sheet',dict(eid=1),cookie)['output'],'mdt_sheet')
                draft=call('doctor/guidance-draft',dict(eid=1),cookie)
                phone='device_binding_8976='+token
                request=dict(eid=1,title='医生修改后的复诊指导',content=draft['content']+'\n带上就诊卡。',due=day(),allow_upload=False)
                call('doctor/guidance-send',dict(request,confirmed=False),cookie,status=400)
                sent=call('doctor/guidance-send',request,cookie)
                self.assertTrue(sent['task'])
                self.assertTrue(sent['url'].startswith('/t/'))
                again=call('doctor/guidance-send',request,cookie)
                self.assertEqual((again['task'],again['url'],again['duplicate']),(sent['task'],None,True))
                self.assertIn(b'entry.js',call(sent['url']))
                token=sent['url'].split('/')[-1]
                call('public/task?token='+token,status=401)
                task=call('public/task?token='+token,cookie=phone)
                self.assertEqual(task['payload']['body'],request['content'])
                self.assertEqual(task['title'],request['title'])
                view=call('case-workspace?eid=1',cookie=cookie)
                self.assertIn(sent['task'],[x['id'] for x in view['stats']['pending_tasks']])
                self.assertNotIn(request['title'],j(call('case-workspace?eid=2',cookie=cookie)))
                self.assertEqual(call('public/task-submit',dict(token=token,read=True),phone)['state'],'submitted')
                call('public/task-submit',dict(token=token,read=True),phone,status=410)
                self.assertTrue(call('doctor/task?id='+str(sent['task']),cookie=cookie)['submitted'])
                with closing(workspace.connect(host.specialties['thoracic'].db_path)) as db:
                    src=b.Sources(Scope(db,'doctor'),1)
                    self.assertIn(request['title'],src.directory())
                    self.assertNotIn(request['title'],b.Sources(Scope(db,'doctor'),2).directory())
                with io.BytesIO(call('doctor/case-export?eid=1',cookie=cookie)) as data,zipfile.ZipFile(data) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertTrue({'病例概览.md','历次指标.csv','来源清单.json','originals/'}<=set(archive.namelist()))
                    self.assertNotIn('病灶演变.csv',archive.namelist())
                    self.assertTrue(archive.read('历次指标.csv').startswith(b'\xef\xbb\xbf'))
                    audit=json.loads(archive.read('来源清单.json'))
                    self.assertTrue(all(doc['eid']==1 for doc in audit['documents']))
                    self.assertEqual(len(audit['originals']),2)
                    self.assertIn(b'local',[archive.read(a['path']) for a in audit['originals']])
                    for name in archive.namelist():
                        self.assertNotRegex(name,r'\.\.|\\|^/')
                        for word in ['跨入组','禁止混入','other-enrollment','利伐沙班']:
                            self.assertNotIn(word.encode(),archive.read(name))
                with zipfile.ZipFile(io.BytesIO(call('doctor/case-export?eid=2',cookie=cookie))) as archive:
                    lesions=list(csv.reader(io.StringIO(archive.read('病灶演变.csv').decode('utf-8-sig'))))
                    self.assertEqual([x[0] for x in lesions[1:]],['N01']*5+['N02']*5)
                    self.assertNotIn('CEA',archive.read('病例概览.md').decode())

    def test_guidance_report_and_metric_archive(self):
        import base64
        import care
        import followup
        s=self.seeded('endocrine')
        c=s.db
        binding=care.secrets.token_urlsafe(32)
        c.execute("""INSERT INTO device_binding(member,token_hash,expires,created,last_seen)
                     VALUES(1,?,?,?,?)""",(care.digest(binding),care.after(1),stamp(),stamp()))
        draft=b.guidance_draft(s,dict(eid=1))
        send=dict(draft,eid=1,due=day(),allow_upload=True,confirmed=True)
        self.assertRaises(Fault,app.guidance_send,s,dict(send,reviewed_report=9999))
        sent=app.guidance_send(s,send)
        token=sent['url'].split('/')[-1]
        request=dict(token=token,read=True)
        self.assertEqual(followup.public_task(c,'task',request,binding)['payload'],sent['preview']['payload'])
        self.assertRaises(Fault,followup.public_task,c,'task-submit',request,binding)
        body=b.original(s,1,1)['body']
        uploaded=followup.public_task(c,'task-upload',dict(token=token,name='补交.png',
                                      data=base64.b64encode(body).decode()),binding)
        followup.public_task(c,'task-submit',dict(request,files=[uploaded['id']]),binding)
        src=b.Sources(s,1)
        self.assertIn('补交.png',[x['name'] for x in src.originals])
        self.assertNotIn('补交.png',j(b.Sources(s,2).originals))
        filename,body=d.case_export(s,src)
        self.assertEqual(filename,'周晴_随访档案.zip')
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            header,*records=csv.reader(io.StringIO(archive.read('历次指标.csv').decode('utf-8-sig')))
            self.assertEqual(header,'检查日 项目 原始值 单位 规范值 规范单位 异常标记 参考范围 核实状态 来源'.split())
            point,=[x for x in records if x[2]=='106.8']
            self.assertEqual(point[3:7],['μmol/L','106.8','μmol/L','H'])
            self.assertEqual(point[8],'机读待核对')
            self.assertIn(point[9],src.refs)
            self.assertTrue(any(x[8]=='医生已核实' for x in records))
            self.assertTrue(any(x[8]=='留空待补填' and not x[4] for x in records))
            self.assertIn('RASi',archive.read('病例概览.md').decode())
