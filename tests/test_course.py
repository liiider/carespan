"""V23 与阶段 B 复核。只使用新建的虚构病例和测试设备。"""
import json
from contextlib import closing

import care
import evidence
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_m2_m3 import BoundCase, PDF, SURVEY


class Facts(BoundCase):
    def context(self, question, tools=(), patient=False, eid=None):
        with closing(connect(self.path)) as c:
            actor = Scope(c, None, 1) if patient else Scope(c, DOCTOR)
            messages, _ = evidence.prepare(actor, eid or self.eid, question, tools=tools)
            return json.loads(messages[-1]['content'])['当前资料']['系统记录']

    def test_f_only_verified_patient_can_read_stage_or_submit(self):
        item = self.create(allow_upload=True)
        for result in [self.check_link(item, 401, ''),
                       self.write(item, PDF, 401, upload=True, cookie=''),
                       self.write(item, {'answers': {'q1': 0}}, 401, cookie='')]:
            self.assertNotIn(SURVEY['title'], j(result))
            self.assertNotIn(SURVEY['question'], j(result))
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)
        self.check_link(item)
        self.consult('unbind')
        self.check_link(item, 410)
        self.write(item, PDF, 410, upload=True)
        self.assertIsNone(self.sql('SELECT submitted FROM task'))

    def test_b_same_plan_despite_wording_and_doctor_vs_patient_counts(self):
        self.consult('handoff', confirmed=True, question='复查要带纸质材料吗？')
        self.act('schedule_next', content='核对两份原件', due=day(1))
        for word in ['安排', '计划']:
            q = '下次随访' + word + '是什么？'
            for tools in ([], ['get_patient_journey']):
                self.assertIn('核对两份原件', j(self.context(q, tools)['个人随访安排']))
            self.assertIn('核对两份原件', self.consult('chat', content=q)['answer'])
        self.sql("UPDATE journey_state SET plan='旧缓存'")
        self.assertNotIn('旧缓存', j(self.context('下一次怎么安排')))
        for expected, state in [(1, '待处理'), (0, '已办结')]:
            facts = self.context('今天有多少待办？患者还要提交什么？')
            self.assertEqual(facts['医生待处理数'], expected)
            self.assertEqual(facts['患者待提交数'], 0)
            self.assertEqual(facts['医生待处理数'], sum(
                not t['resolved_at'] for t in self.doctor('workbench')['todos']))
            self.assertEqual(self.doctor('todo?id=1')['state'], state)
            if expected:
                self.act('complete', reason='线下核对过')
        task = self.create()
        self.assertEqual(self.context('还有什么待办')['患者待提交数'], 1)
        self.doctor('link-mark', dict(id=task['link_id'], action='forwarded'))
        self.assertTrue(self.doctor('workbench')['tasks'][0]['forwarded_at'])

    def test_e_report_and_reply_share_one_receipt_even_across_midnight(self):
        self.consult('handoff', confirmed=True, question='另一件事')
        self.act('public_reply', content='不要串入这条答复', visible_to_patient=True)
        q = '昨天的报告交上去了吗？医生回复了什么？'
        self.assertNotIn('不要串入', self.consult('chat', content=q)['answer'])
        item = self.create(allow_upload=True)
        fid = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(answers={'q1': 0}, files=[fid]))
        self.sql('UPDATE todo SET created=? WHERE id=2', day(-1) + ' 23:59:59')
        self.act('public_reply', id=2, content='次日确认原件', visible_to_patient=True)
        for value in (self.consult('chat', content=q), self.context(q, patient=True), self.context(q)):
            self.assertIn('次日确认原件', j(value))
            self.assertNotIn('不要串入', j(value))
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', confirmed=True, question='第二份', files=[fid])
        self.act('public_reply', id=3, content='第二个答复', visible_to_patient=True)
        many = self.consult('chat', content='报告回复了吗')['answer']
        self.assertIn('哪一', many)
        self.assertNotIn('第二个答复', many)
        self.assertNotIn('次日确认原件', many)
        chosen = self.consult('chat', content='回执 2 的回复')['answer']
        self.assertIn('次日确认原件', chosen)
        self.assertNotIn('第二个答复', chosen)
        self.assertNotIn('不要串入', chosen)
