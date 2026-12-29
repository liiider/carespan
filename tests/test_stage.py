"""阶段属于医生明确确认的一次随访管理。与方案通用说明和个人日程分开。"""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import care
import evidence
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_drafts import DraftCase, generated
from test_gateway import start_model


class Stage(DraftCase):
    def setUp(self):
        super().setUp()
        self.plan_spec = dict(title='居家回访', disease='虚构项目',
                stages=[dict(title='资料核对', body='仅供医生核对材料页数'),
                        dict(title='回顾缺项', body='医生专用阶段原文')])
        self.saved = self.doctor('program-save', self.plan_spec)
        self.eid = self.doctor('join', dict(self.saved, member=1))['eid']
        self.round['eid'] = self.eid
        self.fields = dict(eid=self.eid, ver=1, position=1, previous=0, confirmed=True, request_id='first',
                           occurred=day(), basis='电话已核对页数')

    def stage(self, status=200, **changes):
        return self.doctor('course-stage', {**self.fields, **changes}, status)

    def get(self, eid=None):
        return self.doctor('overview?eid=' + str(eid or self.eid))

    def ask(self, question):
        t = self.doctor('thread-create', dict(eid=self.eid))
        self.doctor('chat', dict(t, request='query', content=question))
        return self.doctor(f"thread?id={t['id']}")['messages'][-1]

    def test_no_inference_from_submission_or_current_program_version(self):
        self.assertIsNone(self.get()['enrollment']['stage'])
        self.write(self.create(), dict(answers={'q1': 0}))
        self.assertIsNone(self.get()['enrollment']['stage'])
        self.doctor('program-save', dict(self.plan_spec, ref=self.saved['ref'], current=1,
            stages=[dict(title='新版单一阶段')]))
        self.doctor('program-state', dict(ref=self.saved['ref'], action='archive'))
        url = f'stage-material?eid={self.eid}&position=2'
        preview = self.doctor(url)
        self.assertEqual((preview['title'], preview['body'], preview['ver']), ('回顾缺项', '医生专用阶段原文', 1))
        self.assertIsNone(self.get()['enrollment']['stage'])
        self.stage(409, ver=2)
        self.stage(404, position=3)
        self.stage(400, confirmed=False)
        self.stage(400, occurred=day(1))
        self.stage(400, position=-1)
        self.stage(400, previous=None)
        self.assertEqual(self.sql("SELECT count(*) FROM document WHERE kind='随访阶段'"), 0)
        doc = self.stage(position=2)
        self.write(self.create(title='下一次提交'), dict(answers={'q1': 1}))
        self.assertEqual(self.get()['enrollment']['stage_title'], '回顾缺项')
        self.assertIsNone(self.get(1)['enrollment']['stage'])
        reply = self.ask('当前阶段由谁核对，依据是什么？')
        for term in ('回顾缺项', '电话已核对页数', '档案 ' + str(doc['id'])):
            self.assertIn(term, reply['content'])
        self.assertNotIn('新版单一阶段', j(reply))
        self.assertIn(dict(kind='document', id=doc['id']), reply['context']['case_sources'])
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 2)

    def test_concurrent_changes_replay_withdrawal_and_ended_enrollment(self):
        with ThreadPoolExecutor(4) as pool:
            receipts = list(pool.map(lambda _: self.stage(), range(4)))
        self.assertTrue(all(x == receipts[0] for x in receipts))
        one = receipts[0]
        self.stage(409, basis='改用另一个理由')
        self.stage(409, request_id='late', position=2)
        self.stage(409, request_id='same', previous=one['id'])
        self.stage(409, request_id='other', previous=one['id'], eid=1)
        two = self.stage(request_id='next', position=2, previous=one['id'], basis='本次核对缺项')
        self.stage(400, request_id='clear', position=0, previous=two['id'], basis='')
        three = self.stage(request_id='clear', position=0, previous=two['id'], basis='撤回误选')
        self.assertIsNone(self.get()['enrollment']['stage'])
        events = {x['version']: x for x in self.doctor('person?id=1')['timeline'] if x['kind'] == '随访阶段'}
        self.assertEqual(len(events), 3)
        for i, doc in enumerate((one, two, three), 1):
            self.assertEqual(events[i]['document'], doc['id'])
            self.assertEqual(events[i]['category'], '医生确认')
            self.assertEqual(events[i]['occurred'], day())
            self.assertIn('张医生', events[i]['author'])
        self.assertEqual(events[1]['superseded'], two['id'])
        self.assertIn('回顾缺项', events[2]['content'])
        self.assertIn('撤回误选', events[3]['basis'])
        self.assertNotIn('本次核对缺项', self.ask('现在处于哪个阶段？')['content'])
        self.stage(previous=three['id'], request_id='restored')
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        self.stage(409, request_id='ended')
        self.assertEqual(self.get()['enrollment']['stage_title'], '资料核对')
        new_eid = self.doctor('join', dict(self.saved, member=1))['eid']
        self.assertIsNone(self.get(new_eid)['enrollment']['stage'])
        self.assertEqual(self.get(new_eid)['documents'], [])

    def test_current_confirmation_is_private_and_revalidated_in_drafts(self):
        self.consult('handoff', confirmed=True, question='需要再提交吗？')
        service, _ = start_model(self)
        service.generate = lambda _: generated()[0]
        old = self.generate()
        doc = self.stage()
        self.act_on(old, 'reply', 409)
        result = self.generate(request_id='verified')
        self.assertEqual(result['mode'], 'private')
        prompt = json.loads(service.requests[-1]['messages'][-1]['content'])['业务事实']
        self.assertEqual(prompt['当前阶段'], '资料核对')
        self.assertEqual(prompt['阶段确认']['档案'], doc['id'])
        self.assertEqual(prompt['阶段确认']['核对依据'], '电话已核对页数')
        self.assertNotIn('医生专用阶段原文', j(prompt))
        self.assertIn(doc['id'], [x['id'] for x in result['sources'] if x['kind'] == 'document'])
        n = len(service.requests)
        public = self.consult('chat', content='当前随访阶段有哪些记录？')
        with closing(connect(self.path)) as db, db:
            family = Scope(db, 'qa-family')
            db.execute('UPDATE member SET family=? WHERE id=1', (family.owner,))
            self.assertEqual(care.overview(family, {'eid': self.eid})['documents'], [])
            actor = Scope(db, None, bound_member=1)
            patient = evidence.prepare(actor, self.eid, '随访阶段有个人计划吗？')
            other = evidence.prepare(Scope(db, DOCTOR), 1, '当前随访阶段的病程记录')
        for term in ('电话已核对页数', '仅供医生核对材料页数', '医生专用阶段原文', '资料核对'):
            self.assertNotIn(term, j([public, service.requests[n:], patient, other]))
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 0)

    def test_legacy_journey_is_historical_even_when_no_structured_plan_exists(self):
        self.sql("INSERT INTO journey_state(eid,plan) VALUES(?,?)", self.eid, '旧模板随访说明')
        with closing(connect(self.path)) as db:
            for q in ('下次安排是什么？', '下次随访计划是什么？'):
                messages, _ = evidence.prepare(Scope(db, DOCTOR), self.eid, q)
                facts = json.loads(messages[-1]['content'])['当前资料']['系统记录']
                self.assertIn('未查到', facts['个人随访安排'])
                self.assertNotIn('旧模板随访说明', j(messages))
                self.assertNotIn('旧模板随访说明', j(self.consult('chat', content=q)))
        self.assertEqual(self.get()['journey']['plan'], '旧模板随访说明')
        self.assertIn('旧模板随访说明', j(self.ask('核对历史旅程安排')))

    def test_change_during_generation_and_doctor_only_basis_copied_by_model(self):
        self.consult('handoff', confirmed=True, question='资料已收到吗？')
        service, _ = start_model(self)

        def change_stage(_):
            self.stage()
            return generated()[0]

        service.generate = change_stage
        self.generate(409)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'), 0)
        service.generate = lambda _: generated(reply='电话已核对页数。')[0]
        fallback = self.generate(request_id='copy')
        self.assertEqual(fallback['mode'], 'records')
        self.assertNotIn('电话已核对页数', fallback['reply'] + fallback['plan'])
        self.assertNotIn('电话已核对页数', j(self.session(self.cookie)))
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 0)

    def test_stage_basis_never_reaches_cloud_model(self):
        self.consult('handoff', confirmed=True, question='核对材料')
        self.stage()
        server, _ = start_model(self, 'cloud')
        result = self.ask('核对患者的当前阶段与历史依据')
        self.assertIn('电话已核对页数', result['content'])
        self.generate()
        self.assertEqual(len(server.requests), 3)
        for term in ('电话已核对页数', '医生专用阶段原文', '资料核对', '居家回访', self.plan_spec['title']):
            self.assertNotIn(term, j(server.requests))
