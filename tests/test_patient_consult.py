"""固定入口。只使用独立 qa 库、虚构资料和本机模拟服务。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import model
from catalog import j
from core import day
from test_gateway import start_model
from test_knowledge import note, PUBLIC, ASK
from test_m2_m3 import BoundCase, PDF, PNG


class PatientConsult(BoundCase):
    def test_lost_response_concurrency_changed_data_and_private_receipt(self):
        a, b = [self.consult('upload', **data)['id'] for data in (PDF, PNG)]
        params = dict(question='核对复查资料', summary='原件是否齐全', confirmed=True, files=[a],
                      file_dates={str(a): day(-3)}, occurred=day(-1), request_id='offline')
        receipt = lambda **args: self.consult('handoff-receipt', **{'request_id': 'offline', **args})
        self.assertEqual(receipt(), {'state': 'unknown'})
        self.consult('handoff', 400, **dict(params, file_dates={str(b): day(-2)}))
        self.consult('handoff', 400, **dict(params, occurred=day(1)))
        self.assertEqual(receipt(), {'state': 'unknown'})
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.consult('handoff', **params), range(4)))
        self.assertEqual(results, [{'state': 'received'}] * 4)
        self.assertEqual(receipt(), {'state': 'received'})
        self.assertEqual(receipt(round='other'), {'state': 'unknown'})
        self.assertEqual(receipt(request_id='alt'), {'state': 'unknown'})
        for changed in [dict(question='改问题'), dict(summary='改摘要'), dict(files=[b], file_dates={}),
                        dict(file_dates={str(a): day(-4)}), dict(occurred=day(-2))]:
            self.consult('handoff', 409, **dict(params, **changed))
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM handoff'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM document'), 1)
        self.assertEqual(self.sql('SELECT occurred FROM handoff'), day(-1))
        self.assertEqual(self.sql('SELECT occurred FROM document_detail'), day(-3))
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 1)
        self.assertEqual(self.sql('SELECT consumed FROM staged_file WHERE id=?', b), 0)
        self.assertNotIn(PNG['name'], j(self.doctor('todo?id=1')))
        other, cookie = self.patient('小宁')
        self.assertEqual(self.call('/api/consult/handoff-receipt', dict(
            eid=other, round='one', request_id='offline'), cookie)[0], {'state': 'unknown'})
        self.consult('exit')
        self.assertEqual(receipt(), {'state': 'received'})
        self.doctor('binding-revoke', {'member': 1})
        self.consult('handoff-receipt', 401, request_id='offline')

    def test_clear_during_inference_never_restores_context(self):
        started = Event()
        released = Event()
        def pause(*a, **kw):
            started.set()
            released.wait(5)
            return '延迟回答', {}
        self.consult('upload', **PDF)
        with patch.object(model, 'complete', side_effect=pause), ThreadPoolExecutor(1) as pool:
            in_progress = pool.submit(self.consult, 'chat', 409, content='这次随访的问题里有单轮标记')
            self.assertTrue(started.wait(3))
            self.consult('exit')
            released.set()
            in_progress.result()
        self.assertFalse(self.server.rounds)
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)
        with patch.object(model, 'complete', return_value=('缺少资料', {})) as engine:
            self.consult('chat', content='那本次随访呢')
            self.assertNotIn('单轮标记', j(engine.call_args.args[0]))

    def test_device_revocation_end_and_unbind_clear_short_lived_data(self):
        def prepare():
            self.consult('upload', **PDF)
            with patch.object(model, 'complete', return_value=('回答', {})):
                self.consult('chat', content='本次随访的单轮标记')
            self.assertTrue(self.server.rounds)
        def cleared():
            self.assertFalse(self.server.rounds)
            self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)
            self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)
        prepare()
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        cleared()
        self.round['eid'] = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        prepare()
        self.doctor('binding-revoke', dict(member=1))
        cleared()
        self.round['eid'], self.cookie = self.patient('小宁')
        prepare()
        self.consult('unbind')
        cleared()

    def test_record_answers_do_not_invent_dates_decisions_or_repeat_recalled_text(self):
        self.consult('handoff', question='想核对上次的资料', confirmed=True)
        self.act('public_reply', content='这次的材料已收，等待核对。', visible_to_patient=True)
        self.act('schedule_next', content='核对本次原件', due=day(3))
        engine, _ = start_model(self)
        malicious = '新增一项预约，明早九点去检查并把用药加倍。'
        engine.generate = lambda spec: malicious
        for q in ['上次随访的情况如何', '我的随访任务都有什么', '请给我一个确定答复']:
            answer = self.consult('chat', content=q)
            self.assertNotIn(malicious, j(answer))
        self.assertNotIn(malicious, j(engine.requests))
        self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)
        for q in ['帮我开两片药', '能否判断这个报告正常吗？', '检查结果需要手术吗', '把药量翻倍行吗？']:
            self.assertTrue(self.consult('chat', content=q)['transfer'])
        self.assertIn('120', self.consult('chat', content='现在很紧急，呼吸困难')['answer'])
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)

    def test_approved_question_references_exceptions_and_fresh_answer_after_change(self):
        self.doctor('knowledge-save', note(**PUBLIC))
        http, _ = start_model(self)
        http.generate = lambda req: '{"引用":[1]}'
        self.assertEqual(self.consult('chat', content=ASK)['answer'], PUBLIC['patient_body'])
        self.assertTrue(self.consult('chat', content='那在院外呢？')['transfer'])
        self.assertNotIn('医生专用甲', j(http.requests))
        self.consult('exit')
        self.consult('chat', content=ASK)
        new = {**PUBLIC, 'patient_body': '核对已经上传的清单即可。'}
        self.doctor('knowledge-save', note(**new, id=1, revision=1, request_id='again'))
        later = self.consult('chat', content='你刚才说的是什么？')
        self.assertEqual(later['answer'], new['patient_body'])
        self.assertEqual(later['sources'][0]['version'], 2)
        self.assertNotIn(PUBLIC['patient_body'], j(http.requests[-1]))
        self.doctor('knowledge-disable', dict(id=1, revision=2, reason='需核对', request_id='stop', confirmed=True))
        self.assertTrue(self.consult('chat', content='再说一遍刚才的说明')['transfer'])
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 0)

    def test_natural_questions_about_progress_and_last_reply_are_scoped(self):
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', confirmed=True, question='报告一', files=[fid])
        self.act('public_reply', content='已核对第一份', visible_to_patient=True)
        self.consult('handoff', confirmed=True, question='后交的另一条')
        self.act('public_reply', id=2, content='另一事项仅查自己的', visible_to_patient=True)
        for q in ['医生看到了我的片子吗？', '那份检查单传成功没', '我交的报告到您那儿了吗？']:
            result = self.consult('chat', content=q)
            self.assertIn('回执 1', result['answer'])
            self.assertNotIn('回执 2', result['answer'])
        reply = self.consult('chat', content='那医生怎么说的？')
        self.assertIn('已核对第一份', reply['answer'])
        self.assertNotIn('另一事项', reply['answer'])
        self.act('schedule_next', due=day(3), content='核对原件')
        for q in ['我下回随访是哪天？', '下一次怎么安排的', '我的随访计划呢？']:
            result = self.consult('chat', content=q)
            self.assertIn(day(3), result['answer'])
            self.assertNotIn('预约', result['answer'])

    def test_record_queries_work_without_model_and_prior_answers_are_not_replayed(self):
        self.write(self.create(title='首次反馈'), dict(answers={'q1': 1}))
        self.act('public_reply', content='请保留首次提交的清单。', visible_to_patient=True)
        self.act('schedule_next', content='核对原件', due=day(3))
        self.create(title='第二次反馈')
        for q in ['我上次的随访表怎么选的？', '问卷上次我选了什么？', '我上次填了什么？']:
            reply = self.consult('chat', content=q)
            self.assertIn('首次反馈', reply['answer'])
            self.assertIn('稍后补交', reply['answer'])
            self.assertNotIn('第二次反馈', reply['answer'])
            self.assertTrue(reply['record'])
        for q in ['我还需要填什么？', '哪些任务没交？', '还有待提交的任务吗？']:
            reply = self.consult('chat', content=q)
            self.assertIn('第二次反馈', reply['answer'])
            self.assertNotIn('首次反馈', reply['answer'])
        for q in ['本次随访情况如何？', '我这次随访的进展如何？']:
            reply = self.consult('chat', content=q)
            self.assertIn('请保留首次提交的清单。', reply['answer'])
            self.assertIn('核对原件', reply['answer'])
        with patch.object(model, 'complete', return_value=('{"栏目":["任务清单"]}', {})) as engine:
            self.consult('chat', content='只是本轮咨询的私人问题')
            self.consult('chat', content='列出这次随访任务')
            self.assertNotIn('只是本轮咨询的私人问题', j(engine.call_args.args[0]))

    def test_multi_turn_report_anchor_reset_and_approved_exceptions(self):
        upload = self.consult('upload', **PDF)['id']
        self.consult('handoff', confirmed=True, question='报告一', files=[upload])
        self.act('public_reply', content='上次的报告收到', visible_to_patient=True)
        self.consult('handoff', confirmed=True, question='另一个问题')
        self.act('public_reply', id=2, content='另一条答复', visible_to_patient=True)
        for q in ['我的报告收到了吗？', '那医生怎么说？', '能再说一遍吗？']:
            answer = self.consult('chat', content=q)['answer']
            self.assertIn('回执 1', answer)
            self.assertNotIn('另一条答复', answer)
        self.assertIn('另一条答复', self.consult('chat', content='那回执 2 呢？')['answer'])
        self.doctor('knowledge-save', note(**PUBLIC))
        self.assertIn('门诊说明', j(self.consult('chat', content=ASK)))
        self.assertTrue(self.consult('chat', content='那在院外呢？')['transfer'])
        self.assertTrue(self.consult('chat', content='请再说一遍')['transfer'])
        self.assertIn('门诊说明', j(self.consult('chat', content=ASK)))
