"""超过一屏的病程和旧回执。最近若干条只是展示上限，不能替代已选事实。"""
import json
from contextlib import closing
from unittest.mock import patch

import evidence
import model
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_drafts import DraftCase, generated
from test_knowledge import PUBLIC, note
from test_m2_m3 import PDF


class LongCourse(DraftCase):
    def ask_doctor(self, question):
        with closing(connect(self.path)) as c:
            messages, _ = evidence.prepare(Scope(c, DOCTOR), self.eid, question)
        return json.loads(messages[-1]['content'])['当前资料']['系统记录']

    def reports(self, count, q, offset=-1):
        ids = [self.consult('upload', **dict(PDF, name=f'材料{i}.pdf'))['id'] for i in range(count)]
        return self.consult('handoff', question=q, files=ids, confirmed=True, occurred=day(offset),
                            file_dates={str(i): day(offset) for i in ids})

    def entry(self, i, **kwargs):
        return self.doctor('course-note', dict(eid=1, content=f'核实说明{i}', confirmed=True,
                                               request_id='entry' + str(i), **kwargs))

    def test_old_selected_report_receipt_keeps_its_question_note_and_feedback(self):
        self.reports(1, '早期转交问题', -90)
        self.entry(1, occurred=day(-89), source_document=1)
        self.act('public_reply', content='已核对早期原件。', visible_to_patient=True)
        self.act('complete', reason='已记录')
        for i in range(2, 34):
            self.consult('handoff', confirmed=True, question=f'后续新问题{i}')
        for i in range(2, 10):
            self.entry(i, occurred=day(-i))
        reply = self.ask_doctor('查询回执 1 的报告、转交原话和对应回复')
        for word in ['早期转交问题', '已核对早期原件', '核实说明1', day(-90)]:
            self.assertIn(word, j(reply))
        self.assertNotIn('后续新问题', j(reply))
        self.assertNotIn('核实说明4', j(reply))
        draft = self.generate()
        self.assertIn('核实说明1', j(draft['facts']))
        self.assertIn('核实说明1', j(draft['sources']))
        self.assertIn('已核对早期原件', j(self.session(self.cookie)['replies']))
        self.assertNotIn('后续新问题', self.consult('chat', content='回执 1 的回复')['answer'])

    def test_many_attachments_are_counted_independently_of_excerpt_limit(self):
        self.reports(13, '分次拍了多张')
        draft = self.generate()
        self.assertEqual(draft['mode'], 'records')
        self.assertIn('13 份报告', draft['reply'])
        files = [x for x in draft['sources'] if x.get('file')]
        self.assertEqual(len(files), 13)
        self.assertEqual({x['file'] for x in files}, set(range(1, 14)))
        self.assertNotIn('材料1.pdf', j(draft['facts']))

    def test_sources_follow_exact_items_selected_and_pair_with_previous_measurement(self):
        first = self.create(title='重复的随访问卷')
        self.write(first, dict(answers={'q1': 0}))
        self.act('complete', reason='保留答案')
        for i in range(2, 12):
            self.consult('handoff', confirmed=True, question=f'其他挂起事项{i}')
        last = self.create(title='重复的随访问卷', due=day(-1))
        self.write(last, dict(answers={'q1': 1}))
        draft = self.generate(todo=12)
        changed = draft['facts']['上次以来的变化'][0]
        self.assertEqual(changed['previous']['todo'], 1)
        selected = {x['回执'] for x in draft['facts']['近期病程'] + draft['facts']['未解决事项']}
        actual = {x['id'] for x in draft['sources'] if x['kind'] == 'todo'}
        self.assertEqual(actual, selected | {1, 12})

    def test_scope_does_not_mix_other_issues_with_missed_measurement_or_private_reply(self):
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[
            dict(key='am', label='晨间观察', unit='U', type='number', position=1, enabled=1)]))
        fields = self.doctor('monitor-fields?eid=1')
        task = self.create(kind='monitor', fields=fields)
        self.write(task, dict(readings=[dict(key='am', observed=day(-5)+'T08:00', missing='未带仪器')]))
        self.act('public_reply', content='仅留在医生工作区的说明')
        self.act('complete', reason='已沟通')
        self.reports(1, '本次只查另一份材料')
        self.assertNotIn('仅留在医生工作区', j(self.ask_doctor('上次以来的病程变化和反馈')))
        self.assertNotIn('仅留在医生工作区', j(self.ask_doctor('上次以来的病程变化')))
        draft = self.generate(todo=2)
        self.assertNotIn('未测项目', draft['reply'])
        self.assertNotIn('未测项目', draft['plan'])
        self.assertIn('未带仪器', draft['summary'])

    def test_doctor_private_paragraph_or_new_appointment_never_copied_into_patient_draft(self):
        body = '核对时留意患者之前不愿提起的细节，不作为患者阅读内容。'
        self.doctor('knowledge-save', note(body=body, **PUBLIC))
        self.consult('handoff', question='复查要带哪些材料？', confirmed=True)
        self.entry(1)
        for i, changes in enumerate([dict(reply=body), dict(plan=body), dict(reply='请明早八点到门诊复查。'),
                                       dict(plan='下周四去医院。'), dict(reply='请在3月12日带来原件。')]):
            with patch.object(model, 'complete', return_value=generated(**changes)):
                d = self.generate(request_id='private' + str(i))
            self.assertEqual(d['mode'], 'records', changes)
            self.assertNotIn(body, d['reply'] + d['plan'])
            self.assertIn(PUBLIC['patient_body'], d['reply'])

    def test_archive_stops_new_enrollments_without_revoking_existing_approved_scope(self):
        self.doctor('knowledge-save', note(program=self.plan['ref'], **PUBLIC))
        self.consult('handoff', question='复查要带哪些材料？', confirmed=True)
        self.doctor('program-state', dict(ref=self.plan['ref'], action='archive'))
        self.assertIn(PUBLIC['patient_body'], self.consult('chat', content='复查材料带哪些？')['answer'])
        self.assertEqual(self.generate()['knowledge'][0]['version'], 1)
