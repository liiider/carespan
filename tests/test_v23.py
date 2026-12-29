"""V23 完整先后关系。先由任务交报告，后由固定入口提出问题，医生再关联原件。"""
import json

from catalog import j
from core import day
from test_drafts import DraftCase, generated
from test_gateway import start_model
from test_m2_m3 import PDF


class EarlierReport(DraftCase):
    def setUp(self):
        super().setUp()
        link = self.create(kind='report', title='上次复查资料')
        fid = self.write(link, PDF, upload=True)['id']
        self.write(link, dict(files=[fid], file_dates={str(fid): day(-62)}))
        self.act('public_reply', content='不能串到转交问题的回复', visible_to_patient=True)
        self.act('complete', reason='已当面解释')
        self.consult('handoff', question='之前的那份清单还要补交吗', confirmed=True)
        self.original = self.doctor('todo?id=1')['course']['reports'][0]
        self.note = self.doctor('course-note', dict(eid=1, todo=2, source_document=self.original['id'],
            content='核实第一份清单的页数', basis='原件逐页核对', occurred=day(-1), confirmed=True, request_id='checked'))
        self.act('public_reply', id=2, content='请保留此前提交的清单', visible_to_patient=True)
        self.act('schedule_next', id=2, due=day(3), content='回顾清单保管情况')
        self.service, _ = start_model(self)
        self.service.generate = lambda _: generated()[0]

    def check(self, facts):
        self.assertEqual(facts['本次报告份数'], 0, '此前收的报告不应被计为这次新上传')
        self.assertEqual(facts['本次关联的历史报告'], [self.original['id']])
        report = facts['原始资料'][0]
        self.assertEqual((report['档案'], report['报告日期'], report['回执']),
                         (self.original['id'], day(-62), 1))
        self.assertEqual(report['医生关联记录'], self.note['id'])
        self.assertEqual(facts['随访记录'][0]['依据档案'], self.original['id'])
        for text in ['之前的那份清单还要补交吗', '请保留此前提交的清单', '回顾清单保管情况',
                     '核实第一份清单的页数', '原件逐页核对', day(3)]:
            self.assertIn(text, j(facts))
        self.assertNotIn('不能串到', j(facts))

    def test_v23_exact_order_and_two_phrasings(self):
        draft = self.generate(todo=2)
        self.check(draft['facts'])
        self.check(json.loads(self.service.requests[0]['messages'][-1]['content'])['业务事实'])
        self.assertNotIn('RAW-PRIVATE', j(self.service.requests))
        self.assertIn(self.original['file'], [x.get('file') for x in draft['sources']])
        thread = self.doctor('thread-create', dict(eid=1))
        for i, synonym in enumerate(('随访安排', '随访计划')):
            question = '回执 2 关联的报告、患者问题、核对记录和医生回复，下次' + synonym + '是什么？'
            self.doctor('chat', dict(thread, request='turn'+str(i), content=question))
            self.check(json.loads(self.service.requests[-1]['messages'][-1]['content'])['当前资料']['系统记录'])
            patient = self.consult('chat', content='下次' + synonym + '是什么？')
            self.assertIn('回顾清单保管情况', patient['answer'])
        self.assertIn('请保留此前提交的清单', self.consult('chat', content='回执2医生怎么回复？')['answer'])
        self.assertNotIn('核实第一份清单的页数', j(self.session(self.cookie)))
        timeline = self.doctor('person?id=1')['timeline']
        event, = [x for x in timeline if x['kind'] == '随访记录']
        self.assertEqual((event['todo'], event['source_document'], event['document']),
                         (2, self.original['id'], self.note['id']))

    def test_earlier_linked_document_wins_over_more_recent_unrelated_files(self):
        ids = [self.consult('upload', **dict(PDF, name=f'较新材料{n}.pdf'))['id'] for n in range(12)]
        self.consult('handoff', question='最近补充的其他资料', files=ids,
                     file_dates={str(f): day(-1) for f in ids}, confirmed=True)
        self.check(self.generate(todo=2)['facts'])

    def test_model_must_not_label_old_report_as_a_new_attachment(self):
        self.service.generate = lambda _: generated(reply='已收到您本次上传的报告。')[0]
        draft = self.generate(todo=2)
        self.assertEqual(draft['mode'], 'records')
        self.assertIn('之前提交的报告', draft['reply'])
        self.assertNotIn('本次上传', draft['reply'])
