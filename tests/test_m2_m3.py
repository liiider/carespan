"""阶段 B。真实 HTTP、独立旧库与模拟模型，所有患者均为虚构身份。"""
import base64
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import care
import evidence
import followup
import model
import programs
import workspace
from catalog import checksum, connect, j, scalar, setup
from core import Fault, Scope, day
from test_m1 import LocalService


PDF = dict(name='本次.pdf', data=base64.b64encode(b'%PDF-1.4\nRAW-PRIVATE').decode())
PNG = dict(name='另一次.png', data=base64.b64encode(b'\x89PNG\r\n\x1a\nmock').decode())
SURVEY = dict(kind='survey', title='恢复反馈', question='资料是否齐全？', options=['齐全', '稍后补交'])
SECRET = 'INTERNAL-ONLY-SECRET'
DRAFT = 'DO-NOT-PUBLISH'


class BoundCase(LocalService):
    def setUp(self):
        super().setUp()
        self.eid, self.cookie = self.patient('小桥')
        self.round = dict(eid=self.eid, round='one')

    def patient(self, name):
        iid, token = self.invite()
        receipt = self.submit(token, name=name)
        e = self.review(iid, program=self.plan['ref'], ver=self.plan['current'])
        return e['eid'], self.claim(token, receipt)

    def create(self, **fields):
        return self.doctor('followup-create', dict(dict(SURVEY, confirmed=True, eid=self.eid), **fields))

    def sql(self, query, *args):
        with closing(connect(self.path)) as c, c:
            return scalar(c, query, *args)

    def check_link(self, item, status=200, cookie=None):
        token = item['link'].split('/')[-1]
        cookie = self.cookie if cookie is None else cookie
        result = self.call('/api/public/task?token=' + token, cookie=cookie, status=status)[0]
        if status == 410:
            self.assertEqual(result, {'error': followup.CLOSED})
        return result

    def write(self, item, data, status=200, *, upload=False, cookie=None):
        cookie = self.cookie if cookie is None else cookie
        return self.call('/api/public/task-' + ('upload' if upload else 'submit'),
                         dict(data, token=item['link'].split('/')[-1]), cookie, status)[0]

    def consult(self, op, status=200, **fields):
        return self.call('/api/consult/' + op, dict(self.round, **fields), self.cookie, status)[0]

    def act(self, kind, status=200, **fields):
        return self.doctor('todo-act', dict({'id': 1, 'kind': kind}, **fields), status)


class Loop(BoundCase):
    def test_v04_atomic_preview_upload_failure_and_competing_posts(self):
        item = self.create(allow_upload=True)
        self.assertTrue(self.create(allow_upload=True)['duplicate'])
        self.assertNotIn('小桥', item['message'])
        self.assertIn(SURVEY['question'], self.consult('chat', content='随访表怎么填？')['answer'])
        for _ in range(2):
            self.assertIn(SURVEY['question'], j(self.check_link(item)))
        self.assertIsNone(self.sql('SELECT consumed_at FROM task_link'))
        self.write(item, dict(PDF, name='bad.png'), 400, upload=True)
        with self.assertRaises(Fault):
            care.decode_file(dict(PDF, data=base64.b64encode(b'%PDF-' + bytes(20*1024*1024)).decode()), ['.pdf'])
        first = self.write(item, PNG, upload=True)['id']
        self.write(item, {'delete': first}, upload=True)
        ids = [self.write(item, file, upload=True)['id'] for file in (PDF, PNG)]
        self.write(item, dict(files=ids), 400)
        self.write(item, dict(answers={'q1': 0}), 400)
        self.write(item, dict(answers={'q1': 0}, files=[ids[0], first]), 400)
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM document'), 0)
        self.check_link(item)
        def send(_):
            return self.write(item, dict(files=ids, answers={'q1': 1}), (200, 410))
        with ThreadPoolExecutor(4) as pool:
            responses = list(pool.map(send, range(4)))
        self.assertEqual(responses.count({'state': 'submitted'}), 1)
        self.assertEqual(responses.count({'error': followup.CLOSED}), 3)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM document WHERE task=?', item['id']), 4)
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 2)
        self.assertEqual(self.sql('SELECT sum(length(body)) FROM staged_file'), 0)
        self.assertTrue(self.sql('SELECT consumed_at FROM task_link'))
        self.check_link(item, 410)
        self.write(item, PDF, 410, upload=True)
        self.assertNotIn(item['link'].split('/')[-1], j(self.doctor('todo?id=1')))

    def test_v05_reissue_revoke_supplement_end_and_scope(self):
        item = self.create(kind='report')
        other_eid, other = self.patient('小宁')
        self.check_link(item, 410, other)
        self.write(item, PDF, 410, upload=True, cookie=other)
        self.check_link(item, cookie=self.cookie)
        new = self.doctor('link-reissue', dict(task=item['task']))
        self.check_link(item, 410)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
        temp = self.write(new, PDF, upload=True)['id']
        for eid in (self.eid, other_eid):
            another = self.create(kind='report', eid=eid, title='另一个任务')
            cookie = self.cookie if eid == self.eid else other
            self.write(another, {'delete': temp}, 400, upload=True, cookie=cookie)
            self.write(another, dict(files=[temp]), 400, cookie=cookie)
            self.doctor('link-revoke', dict(id=another['link_id']))
            self.check_link(another, 410)
        self.write(new, dict(files=[temp]))
        self.doctor('link-reissue', dict(task=item['task']), 409)
        child = self.doctor('followup-supplement', dict(parent_task=item['task'], confirmed=True))
        self.assertEqual(self.sql('SELECT parent_task FROM task WHERE id=?', child['id']), item['task'])
        self.assertTrue(self.sql('SELECT submitted FROM task WHERE id=?', item['id']))
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 1)
        self.sql("UPDATE task_link SET expires='2000-01-01' WHERE id=?", child['link_id'])
        self.check_link(child, 410)
        renewed = self.doctor('link-reissue', dict(task=child['id']))
        self.act('schedule_next', due=day(), content='跟进')
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        self.check_link(renewed, 410)
        self.assertTrue(self.sql('SELECT revoked_at FROM task_link WHERE id=?', renewed['link_id']))
        self.assertEqual(self.sql('SELECT state FROM followup_plan'), '已取消')
        self.assertEqual(self.doctor('workbench')['due_plans'], [])
        self.assertEqual(self.doctor('workbench')['todos'][0]['state'], '待处理')
        self.act('schedule_next', 409, due=day(), content='跟进')
        self.act('complete', reason='结案核对完毕')
        second = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        self.assertEqual(self.session(self.cookie)['statuses'], [])
        self.assertEqual(self.doctor(f'overview?eid={second}')['todos'], [])
        self.assertIn('结案', j(self.doctor('person?id=1')['timeline']))
        self.check_link(renewed, 410)
        self.consult('chat', 409, content='回复')

    def test_reading_requires_confirmation_and_keeps_dispatched_revision(self):
        spec = dict(kind='article', title='材料说明', body='请保留所有原件。', category='QA-B', publish=True)
        original = self.doctor('asset-save', spec)
        item = self.create(kind='article', ref=original['ref'], ver=1)
        self.doctor('asset-save', dict(spec, ref=original['ref'], current=1, body='新版内容'))
        self.assertEqual(self.check_link(item)['payload']['body'], spec['body'])
        self.write(item, PDF, 400, upload=True)
        self.write(item, {'read': False}, 400)
        self.write(item, {'read': True})
        self.assertEqual(self.sql("SELECT content FROM document WHERE kind='打卡'"), spec['body'])
        child = self.doctor('followup-supplement', dict(parent_task=item['id'], confirmed=True))
        self.assertEqual(self.check_link(child)['payload']['body'], spec['body'])
        self.assertEqual(self.sql('SELECT revision FROM task WHERE id=?', child['id']), 1)
        instruction = self.create(kind='instruction', title='准备资料', body='请按日期整理')
        self.write(instruction, dict(read=True))
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 2)
        self.assertEqual(self.sql('SELECT count(*) FROM assessment'), 0)

    def test_v09_scale_alert_and_independent_actions(self):
        scale = dict(kind='scale', title='资料核对', category='QA-B',
                     questions=[dict(label='需要补交吗', options=[dict(label='是', score=2), dict(label='否', score=0)])],
                     alerts=[dict(key='q1', score=2, message='请核对资料')])
        saved = self.doctor('asset-save', scale)
        self.consult('handoff', confirmed=True, question='另一个问题')
        item = self.create(kind='scale', ref=saved['ref'], ver=1, allow_upload=True)
        self.doctor('asset-save', dict(scale, ref=saved['ref'], current=1, alerts=[]))
        self.assertNotIn('score', j(self.check_link(item)))
        copied = self.doctor('link-mark', dict(id=item['link_id'], action='copied'))
        self.assertIsNone(copied['forwarded_at'])
        self.doctor('link-mark', dict(id=item['link_id'], action='forwarded'))
        fid = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(files=[fid], answers={'q1': 0}))
        first, second = self.doctor('workbench')['todos']
        self.assertEqual(first['reasons'], ['随访提交', '测评提醒', '新报告'])
        self.assertEqual((first['priority'], second['priority']), (1, 0))
        self.assertEqual(first['source_key'], 'task:' + str(item['id']))
        self.assertEqual(first['alerts'], ['请核对资料'])
        self.assertEqual(first['score'], 2)
        todo = self.doctor('todo?id=2')
        self.assertTrue(todo['links'][0]['forwarded_at'])
        self.assertEqual(todo['original']['revision'], 1)
        self.assertEqual(todo['files'][0]['name'], PDF['name'])
        self.assertEqual(self.session(self.cookie)['statuses'][0]['status'], '已收到')
        def act(kind, **d):
            return self.act(kind, id=2, **d)
        self.assertEqual(act('read')['state'], '待处理')
        self.assertEqual(len(act('read')['actions']), 1)
        self.assertEqual(self.session(self.cookie)['statuses'][0]['status'], '医生已阅')
        self.assertEqual(act('internal_note', content=SECRET, visible_to_patient=True)['actions'][0]['visible_to_patient'], 0)
        act('public_reply', content=DRAFT)
        self.assertEqual(self.session(self.cookie)['replies'], [])
        reply = act('public_reply', content='请补发第二页', visible_to_patient=True)
        self.assertEqual(reply['state'], '待反馈')
        self.assertIsNone(reply['resolved_at'])
        self.assertEqual(self.session(self.cookie)['statuses'][0]['status'], '医生已回复')
        self.act('complete', 400, id=2)
        act('complete', state='待补充', next_due=day(1))
        self.assertEqual(act('contact_log', method='微信已回复')['next_due'], day(1))
        self.assertTrue(act('complete')['resolved_at'])
        for _ in range(2):
            act('schedule_next', due=day(), content='核对第二页', request_id='retry')
        self.assertIn('核对第二页', self.sql('SELECT plan FROM journey_state'))
        plan, = self.doctor('workbench')['due_plans']
        self.create(plan=plan['id'])
        self.assertEqual(self.session(self.cookie)['plans'], [])
        self.assertIsNone(self.sql('SELECT plan FROM journey_state'))
        self.assertEqual(self.doctor('workbench')['due_plans'], [])

    def test_v10_private_messages_selective_handoff(self):
        with patch.object(model, 'complete', return_value=('私聊回答', {})):
            for content in ['未转交消息甲', '未转交消息乙']:
                self.consult('chat', content=content)
        a, b = [self.consult('upload', **file)['id'] for file in (PDF, PNG)]
        self.assertFalse(self.doctor('workbench')['todos'])
        self.assertEqual(self.sql('SELECT count(*) FROM document'), 0)
        data = dict(question='请核对原件', summary='患者确认', files=[a], confirmed=True)
        self.consult('handoff', 400, **dict(data, confirmed=False))
        self.consult('handoff', 400, round='two', **data)
        self.consult('upload', 400, round='two', delete=b)
        item = self.create(kind='report')
        self.write(item, dict(files=[a]), 400)
        for _ in range(2):
            self.consult('handoff', **data)
        self.assertEqual(self.sql('SELECT count(*) FROM handoff'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM document'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 1)
        self.assertEqual(self.sql('SELECT consumed FROM staged_file WHERE id=?', b), 0)
        todo, = self.doctor('workbench')['todos']
        self.assertEqual(todo['question'], data['question'])
        self.assertEqual(todo['summary'], data['summary'])
        timeline = self.doctor('person?id=1')['timeline']
        for bad in (PNG['name'], '未转交消息', '私聊回答'):
            self.assertNotIn(bad, j([todo, timeline, self.doctor('todo?id=1')]))
        self.consult('exit')
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)

    def test_v10_parallel_projects_and_other_device_are_isolated(self):
        program = self.doctor('program-save', dict(title='乙', disease='虚构', stages=[dict(title='首次')]))
        second = self.doctor('join', dict(member=1, **program))['eid']
        temp = self.consult('upload', **PDF)['id']
        data = dict(question='问题甲', confirmed=True, files=[temp])
        self.consult('handoff', 400, eid=second, **data)
        other, cookie = self.patient('小宁')
        self.call('/api/consult/handoff', dict(data, eid=other, round='one'), cookie, 400)
        self.call('/api/consult/upload', dict(eid=other, round='one', delete=temp), cookie, 400)
        self.consult('handoff', **data)
        self.act('public_reply', content='甲的回复', visible_to_patient=True)
        self.act('schedule_next', content='甲的安排', due=day(1))
        self.assertNotIn('replies', self.session(self.cookie))
        for eid, expected in ((self.eid, True), (second, False)):
            session = self.call(f'/api/consult/session?eid={eid}', cookie=self.cookie)[0]
            answer = self.consult('chat', eid=eid, content='医生回复和随访安排')
            for item in (session, answer):
                for phrase in ('甲的回复', '甲的安排'):
                    self.assertEqual(phrase in j(item), expected)
        self.call(f'/api/consult/session?eid={self.eid}', cookie=cookie, status=409)
        self.assertEqual(self.session(cookie)['replies'], [])
        self.assertFalse(self.doctor(f'overview?eid={second}')['todos'])
        self.doctor('end', dict(eid=self.eid, state='已退出'))
        self.call(f'/api/consult/session?eid={self.eid}', cookie=self.cookie, status=409)
        self.assertEqual(self.session(self.cookie)['statuses'], [])

    def test_rejoin_preserves_doctor_visibility_without_carrying_over_replies(self):
        self.consult('handoff', question='首次入组问题', confirmed=True)
        self.act('internal_note', content=SECRET, visible_to_patient=True)
        self.act('public_reply', content=DRAFT)
        public = '首次入组答复。'
        self.act('public_reply', content=public, visible_to_patient=True)
        self.assertEqual(self.consult('chat', content='医生怎么回复的')['answer'], '医生回复\n' + public)
        with patch.object(model, 'complete', return_value=(public + '。', {})):
            self.assertEqual(self.consult('chat', content='本次随访如何')['answer'], public)
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        new = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        self.assertNotEqual(new, self.eid)
        timeline = self.doctor('person?id=1')['timeline']
        self.assertEqual({x['content']: x['visible_to_patient'] for x in timeline
                          if x['kind'] in ('患者回复', '内部备注') and x['eid'] == self.eid},
                         {SECRET: 0, DRAFT: 0, public: 1})
        with closing(connect(self.path)) as c:
            prompt, _ = evidence.prepare(Scope(c, None, 1), new, '报告提交、回复与随访安排')
        for value in (prompt, self.session(self.cookie), self.doctor(f'overview?eid={new}'),
                      self.consult('chat', eid=new, content='医生怎么回复的')):
            for text in (SECRET, DRAFT, public, '首次入组问题'):
                self.assertNotIn(text, j(value))

    def test_old_family_cannot_open_link_submissions_or_handoff_reports(self):
        with closing(connect(self.path)) as c, c:
            _, family = workspace.demo_scopes(c)
            c.execute('UPDATE member SET family=? WHERE id=1', (family.owner,))
        item = self.create(allow_upload=True)
        with closing(connect(self.path)) as c:
            _, family = workspace.demo_scopes(c)
            with self.assertRaises(Fault):
                family.task(item['task'])
            with self.assertRaises(Fault):
                care.submission(family, dict(id=item['task'], answers={'q1': 0}))
        fid = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(files=[fid], answers={'q1': 0}))
        temp = self.consult('upload', **PNG)['id']
        self.consult('handoff', question='转交原件', files=[temp], confirmed=True)
        with closing(connect(self.path)) as c:
            _, family = workspace.demo_scopes(c)
            overview = care.overview(family, {'eid': self.eid})
            self.assertEqual(overview['tasks'], [])
            self.assertEqual(overview['documents'], [])
            with self.assertRaises(Fault):
                care.download(family, 1)
            prompt, _ = evidence.prepare(family, self.eid, '任务、问卷和档案')
            self.assertNotIn(SURVEY['title'], j(prompt))

    def test_v11_privacy_unparsed_report_and_offline(self):
        self.consult('chat', 503, content='咨询问题')
        item = self.create(kind='report')
        fid = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(files=[fid]))
        self.act('internal_note', content=SECRET, visible_to_patient=True)
        self.act('public_reply', content=DRAFT, visible_to_patient='false')
        self.act('public_reply', content='核对完毕', visible_to_patient=True)
        self.act('schedule_next', due=day(2), content='复核安排')
        self.assertIn('未解析', self.consult('chat', content='帮我看看报告')['answer'])
        self.assertIn('未查到', self.consult('chat', content='昨天的报告交上去了吗')['answer'])
        self.assertIn('未查到', self.consult('chat', content='复诊预约是哪天')['answer'])
        self.assertIn('复核安排', self.consult('chat', content='下次随访安排是什么')['answer'])
        self.assertIn('核对完毕', self.consult('chat', content='医生怎么回复的')['answer'])
        with closing(connect(self.path)) as c:
            prompt, _ = evidence.prepare(Scope(c, None, 1), self.eid, '报告提交、回复与随访安排')
        self.assertIn('核对完毕', j(prompt))
        with patch.object(model, 'complete', side_effect=Fault('生成中断')) as engine:
            self.consult('chat', 503, content='这次随访有什么变化？')
            sent = engine.call_args.args[0]
        for value in (self.session(self.cookie), prompt, sent, self.call('/consult')[0]):
            for bad in (SECRET, DRAFT, 'RAW-PRIVATE', PDF['data']):
                self.assertNotIn(bad, j(value))
        self.consult('handoff', question='转医生', confirmed=True)
        self.assertEqual(len(self.doctor('workbench')['todos']), 2)
        self.call('/api/consult/todo?id=1', cookie=self.cookie, status=404)
        self.call('/api/doctor/todo?id=1', cookie=self.cookie, status=401)


class Upgrade(unittest.TestCase):
    def test_v13_all_paths_and_rollback(self):
        for version in '123':
            with self.subTest(version=version), tempfile.TemporaryDirectory(prefix='qa-v4-') as folder:
                path = Path(folder) / 'qa-old.sqlite3'
                with closing(connect(path)) as c, c:
                    setup(c)
                    c.executescript(Path(__file__).with_name(f'schema_v{version}.sql').read_text())
                    c.execute("INSERT INTO meta VALUES('schema',?)", (version,))
                    doc, patient = workspace.demo_scopes(c)
                    program = programs.save_program(doc, dict(title='旧版', disease='虚构', stages=[dict(title='初次')]))
                    if version == '3':
                        care.add_member(patient, dict(name='小桥'))
                        care.invite_create(doc, {'kind': 'rebind', 'member': 1})
                    else:
                        c.execute("INSERT INTO member(family,name,mrn) VALUES('qa','小桥','001')")
                    care.join(doc, dict(member=1, **program))
                    c.execute("INSERT INTO task(eid,title,payload) VALUES(1,'旧任务',?)", (j(SURVEY),))
                    c.execute("INSERT INTO attachment(eid,body) VALUES(1,X'123456')")
                    c.execute("INSERT INTO document(eid,file,task,kind) VALUES(1,1,1,'报告')")
                    c.execute("INSERT INTO conversation(owner,eid) VALUES('doctor',1)")
                    c.execute("INSERT INTO message(conversation,content) VALUES(1,'旧消息')")
                original = checksum(path)
                upgrade = workspace.upgrade_v4
                def interrupt(c):
                    upgrade(c)
                    raise RuntimeError('模拟 v4 中断')
                with patch.object(workspace, 'upgrade_v4', interrupt), self.assertRaises(RuntimeError):
                    workspace.migrate(path)
                self.assertEqual(checksum(path), original)
                workspace.migrate(path)
                upgraded = checksum(path)
                workspace.migrate(path)
                self.assertEqual(checksum(path), upgraded)
                backup = next(path.parent.glob('*.v' + version + '-*.sqlite3'))
                with closing(connect(path)) as c, closing(connect(backup)) as old:
                    workspace.compare_originals(old, c)
                    workspace.check_database(c)
                    self.assertEqual(workspace.schema_version(c), workspace.SCHEMA_VERSION)
                    self.assertGreaterEqual(int(workspace.schema_version(c)), 5)
                    self.assertEqual(scalar(c, 'SELECT allow_upload FROM task'), 0)
                    self.assertEqual(scalar(c, 'SELECT body FROM attachment'), b'\x12\x34\x56')
