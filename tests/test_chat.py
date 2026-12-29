import json
import unittest
from unittest.mock import patch

import care
import chat
import evidence
import library
import programs
import workspace
from catalog import CATALOG, j, scalar
from core import Fault, Scope, phone_owner


class Assistant(unittest.TestCase):
    def setUp(self):
        self.c = workspace.memory('joined')
        self.addCleanup(self.c.close)
        self.doc, self.patient = workspace.demo_scopes(self.c)
        self.unknown = Scope(self.c, phone_owner('13000000002'))
        spec = care.EXPERIENCE
        self.confirmed = (f'已确认，今天派发问卷。标题：{spec["title"]}。题目：{spec["question"]}'
                          f'选项：{"、".join(spec["options"])}。')
        with self.c:
            self.ps = chat.new_thread(self.patient, {'eid': 1})
            self.ds = chat.new_thread(self.doc, {'eid': 1})
            self.gs = chat.new_thread(self.doc, {})
        self.index = 0
        self.calls = []

    def capture(self, messages, chunk):
        self.calls.append(messages)
        chunk('实际')
        chunk('回调')
        return '实际回调', {'end': 'stop'}

    def send(self, s, thread, question, engine=None, selector=None, **args):
        self.index += 1
        events = []
        msg = dict(thread, content=question, request=str(self.index))
        chat.respond(s, {**msg, **args}, lambda k, v: events.append((k, v)), engine or self.capture, selector)
        self.assertEqual(events[-1][0], 'done')
        text = ''.join(v['text'] for k, v in events if k == 'delta')
        self.assertTrue(text)
        return text, events[-1][1]['context']

    def total(self, table='task'):
        return scalar(self.c, 'SELECT count(*) FROM ' + table)

    def test_explicit_survey_confirmation_and_retry(self):
        assets = self.total('asset')
        self.send(self.doc, self.ds, '能否派发一份单题体验问卷？')
        self.assertEqual(self.total(), 0)
        question = self.confirmed
        result = self.send(self.doc, self.ds, question, request='confirm')
        self.assertEqual(result[1]['channel'], 'receipt')
        self.assertEqual(result, self.send(self.doc, self.ds, question, request='confirm'))
        self.assertIn('未重复派发', self.send(self.doc, self.ds, question)[0])
        with self.assertRaises(Fault):
            self.send(self.doc, self.ds, question + '撤销', request='confirm')
        self.assertEqual(self.total(), 1)
        self.assertEqual(self.total('notice'), 1)
        self.assertEqual(self.total('asset'), assets)
        self.assertEqual(self.total('document'), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.patient.task(1)['title'], care.EXPERIENCE['title'])

    def test_confirmation_must_be_latest_in_same_conversation(self):
        _, pending = self.send(self.doc, self.ds, '请派发一份单题体验问卷')
        self.assertEqual(self.total(), 0)
        with self.c:
            other = chat.new_thread(self.doc, {'eid': 1})
        for actor, t in ((self.patient, self.ps), (self.doc, other), (self.doc, self.gs)):
            with self.assertRaises(Fault):
                self.send(actor, t, '确认派发当前问卷', confirm=pending['confirm'])
        with self.assertRaises(Fault):
            self.send(self.doc, self.ds, '不要创建', confirm=pending['confirm'])
        self.send(self.doc, self.ds, '取消，不要派发')
        with self.assertRaises(Fault):
            self.send(self.doc, self.ds, '确认派发', confirm=pending['confirm'])
        self.assertEqual(self.send(self.doc, self.ds, '确认派发')[1]['channel'], 'notice')
        self.assertEqual(self.total(), 0)
        self.send(self.doc, self.ds, '派发问卷。标题：文字核对。题目：可见吗？选项：可见、不可见。')
        self.send(self.doc, self.ds, '确认派发')
        self.send(self.doc, self.ds, '确认派发')
        self.assertEqual(self.total(), 1)
        self.assertEqual(self.patient.task(1)['title'], '文字核对')

    def test_no_write_for_questions_or_general_assistant(self):
        question = self.confirmed
        for message in [question.replace('已确认', '未确认'), '不要创建或派发一份问卷', '我能否派发一份单题体验问卷？',
                        '只需要说明，不派发', question.replace('今天', '明天'), '请给全体成员群发体验问卷']:
            self.send(self.doc, self.ds, message)
        self.assertEqual(self.send(self.doc, self.gs, question)[1]['channel'], 'notice')
        self.send(self.patient, self.ps, question)
        self.assertEqual(self.total(), 0)
        self.assertEqual(self.total('notice'), 0)

    def test_button_confirmation_and_ended_enrollment(self):
        _, pending = self.send(self.doc, self.ds, '发送一份单题体验问卷')
        with self.assertRaises(Fault):
            with patch.object(chat, 'day', return_value='2040-01-01'):
                self.send(self.doc, self.ds, '确认派发当前问卷', confirm=pending['confirm'])
        self.send(self.doc, self.ds, '确认派发当前问卷', confirm=pending['confirm'])
        self.assertEqual(self.total(), 1)
        with self.c:
            care.end_care(self.doc, {'eid': 1, 'state': '已完成'})
        with self.assertRaises(Fault):
            self.send(self.doc, self.ds, '确认派发当前问卷')
        with self.assertRaises(Fault):
            self.send(self.patient, self.ps, '还能问吗')
        self.assertEqual(len(chat.thread(self.doc, self.ds)['messages']), 4)

    def test_ownership_and_thread_binding(self):
        for actor, conv in [(self.unknown, self.ps), (self.doc, self.ps), (self.patient, self.ds)]:
            with self.assertRaises(Fault):
                chat.thread(actor, conv)
        with self.assertRaises(Fault):
            chat.new_thread(self.patient, {})
        with self.assertRaises(Fault):
            self.send(self.doc, self.ds, '查看任务', eid=2)
        self.send(self.patient, self.ps, '查看任务')
        self.assertFalse(chat.list_threads(self.doc, {}))
        self.assertEqual(len(chat.list_threads(self.patient, {'eid': 1})), 1)

    def test_record_and_extract_only_explicit_values(self):
        with self.c:
            programs.save_metrics(self.doc, {'ref': self.doc.enrollment(1)['program'], 'metrics': [
                dict(key=f'field_{i}', label=key, unit=unit, type='number', position=i, enabled=1)
                for i, (key, unit) in enumerate([('CEA', 'ng/mL'), ('CYFRA21-1', 'ng/mL'), ('DLCO 占预计值', '%')])
            ]})
        sample = '记录：只应保留于本机的原文\nCEA：3 ng/mL\nCYFRA21-1：3\nDLCO 占预计值：10%\nDLCO 占预计值：20%'
        self.send(self.doc, self.ds, sample)
        self.assertEqual(self.total('document'), 0)
        self.send(self.doc, self.ds, '确认记录')
        self.send(self.doc, self.ds, '确认记录')
        self.assertEqual(self.total('document'), 1)
        self.assertEqual(care.reextract(self.doc, {'eid': 1}), {'documents': 1, 'added': 0})
        self.c.commit()
        with self.assertRaises(Fault):
            care.reextract(self.patient, {'eid': 1})
        obs = care.overview(self.patient, {'eid': 1})['observations']
        self.assertEqual([(x['label'], x['unit'], x['value']) for x in obs], [('CEA', 'ng/mL', '3')])
        self.send(self.doc, self.ds, '核对已登记的指标')
        self.assertNotIn('只应保留于本机的原文', j(self.calls))
        self.assertIn('CEA', j(self.calls))

    def test_failure_visible_and_excluded_from_next_model_context(self):
        def interrupted(messages, chunk):
            chunk('部分')
            raise Fault('模型回复中断', 502)
        with self.assertRaisesRegex(Fault, '模型回复中断'):
            self.send(self.patient, self.ps, '第一次未完成的问题', engine=interrupted)
        self.assertEqual([x['who'] for x in chat.thread(self.patient, self.ps)['messages']], ['user', 'error'])
        self.send(self.patient, self.ps, '重试')
        self.assertNotIn('第一次未完成的问题', j(self.calls[-1]))
        self.assertEqual(self.total(), 0)

    def test_queries_follow_data_changes_and_mask_personal_fields(self):
        question = '虚构成员小桥 LOCAL-DEMO-01 13000000001 联系人a@example.org，邮箱b@example.com后面是中文，最近的问卷选择了什么？'
        self.send(self.patient, self.ps, question)
        with self.c:
            tid = workspace.example_dispatch(self.doc, 1)
            care.submission(self.patient, {'id': tid, 'answers': {'q1': 1}})
        self.send(self.patient, self.ps, '我上次选了哪项？')
        for sensitive in ('虚构成员小桥', 'LOCAL-DEMO-01', '13000000001', 'a@example.org', 'b@example.com'):
            self.assertNotIn(sensitive, j(self.calls))
        self.assertNotIn('需要更大字体', j(self.calls[0]))
        self.assertIn('需要更大字体', j(self.calls[1]))
        self.assertNotIn('个人复诊预约', j(self.calls[1]))
        self.assertEqual(len(self.calls[1]), 4)

    @unittest.skipUnless(CATALOG.is_file(), "需要扩展资料库")
    def test_program_and_library_scope(self):
        message, refs = evidence.prepare(self.doc, None, '肺癌全病程管理有哪些阶段？')
        self.assertIn('12. 随访与长期管理', j(message))
        self.assertFalse(refs)
        _, refs = evidence.prepare(self.doc, None, '请查找隐睾诊疗专家共识的来源')
        self.assertTrue(refs)
        self.assertTrue(all(x['ref'] == 'L04' for x in refs))
        self.assertFalse(evidence.prepare(self.doc, None, '查找隐睾全生命周期管理临床实践指南（2026版）原文')[1])
        self.assertFalse(evidence.prepare(self.patient, 1, '请查找隐睾诊疗专家共识的来源')[1])
        library.set_state(self.doc, {'ref': 'S03', 'action': 'disable'})
        self.assertFalse(evidence.prepare(self.doc, None, '请找 PHQ-9 量表')[1])
        question = '我现在的随访任务有哪些？'
        source = evidence.sources(self.patient, self.patient.enrollment(1), question)
        self.assertEqual([x['place'] for x in source], ['12'])

    def test_capability_question_excludes_patient_data_and_history(self):
        with self.c:
            tid = workspace.example_dispatch(self.doc, 1)
            care.submission(self.patient, {'id': tid, 'answers': {'q1': 0}})
        self.send(self.doc, self.ds, '上一轮只查我的任务')
        question = '能否派发一份不计分的体验问卷？只回答功能，不执行。'
        _, ctx = self.send(self.doc, self.ds, question, selector=lambda *_: self.fail('不需要选工具'))
        self.assertEqual(ctx['tools'], [])
        self.assertEqual(len(self.calls[-1]), 2)
        data = json.loads(self.calls[-1][-1]['content'])
        self.assertEqual(data['用户提问'], question)
        self.assertNotIn('能看清', j(data))
        self.assertNotIn('当前项目', j(data))
        self.assertEqual(self.total(), 1)
        _, ctx = self.send(self.doc, self.ds, '仅说明功能，派发问卷。')
        self.assertEqual(ctx['channel'], 'model')
        self.assertEqual(self.total('action_request'), 0)

    def test_local_draft_does_not_load_generation_history(self):
        with patch.object(chat, 'recent_history', side_effect=AssertionError):
            self.send(self.doc, self.ds, '派发一份体验问卷')
            self.send(self.doc, self.ds, '确认派发')
        self.assertFalse(self.calls)

    def test_survey_status_and_answers_are_reads_even_with_dispatch_verbs(self):
        with self.c:
            tid = workspace.example_dispatch(self.doc, 1)
            care.submission(self.patient, {'id': tid, 'answers': {'q1': 1}})
            care.dispatch(self.doc, {**care.EXPERIENCE, 'title': '待填问卷', 'kind': 'survey',
                                     'eid': 1, 'confirmed': True})
        chosen = []
        def select(question, prior, tools):
            chosen.append(question)
            return {'names': ['get_record_entry']}
        for q in ['今天派发的体验问卷完成了吗？', '那份派发的体验问卷选了什么？', '今天派发了几份问卷？',
                  '昨天发给患者的问卷提交了吗？', '体验问卷什么时候下发的', '请确认派发的体验问卷进度',
                  '派发体验问卷的时间', '派发体验问卷了吗', '下发的体验问卷选了什么']:
            with self.subTest(q=q):
                self.assertIsNone(chat.intent(q))
                _, context = self.send(self.doc, self.ds, q, selector=select)
                self.assertEqual(context['channel'], 'model')
                self.assertNotIn('confirm', context)
                self.assertEqual(chosen[-1], q)
                facts = json.loads(self.calls[-1][-1]['content'])['当前资料']['系统记录']
                if '几份' in q:
                    self.assertEqual(facts['派发问卷数'], 2)
                if '选了' in q:
                    self.assertEqual(facts['最近填答记录'][0]['作答'][0]['选择'], '需要更大字体')
                if '完成了吗' in q:
                    self.assertEqual(facts['任务统计']['已完成总数'], 1)
        self.assertEqual(self.total('action_request'), 0)
        self.assertEqual(self.total(), 2)
        self.assertEqual(self.total('notice'), 2)

    def test_ambiguous_or_capability_requests_do_not_authorize_dispatch(self):
        self.send(self.doc, self.ds, '核对这次入组的任务')
        for q in ['能否派发一份体验问卷？', '我可以下发问卷吗？', '如何给当前患者派发问卷？']:
            self.send(self.doc, self.ds, q, selector=lambda *_: self.fail('功能咨询不选工具'))
            self.assertEqual(len(self.calls[-1]), 2)
            self.assertNotIn('当前项目', self.calls[-1][-1]['content'])
        for q in ['考虑派发体验问卷', '派发体验问卷？', '已派发体验问卷', '体验问卷派发', '需要派发体验问卷吗',
                  '派发给患者的体验问卷', '发给患者的体验问卷', '请派发一份体验问卷还是不发', '如果派发体验问卷']:
            with self.subTest(q=q):
                _, ctx = self.send(self.doc, self.ds, q)
                self.assertNotIn('confirm', ctx)
        self.assertEqual(self.total('action_request'), 0)
        self.assertEqual(self.total(), 0)

    def test_questions_inside_explicit_survey_are_not_commands(self):
        for q in ['请帮我给当前患者下发一份单题体验问卷', '请将体验问卷派发给当前患者', '创建一份示例问卷',
                  '请派发问卷。标题：睡眠反馈。题目：昨晚睡得如何？选项：好、一般。']:
            with self.subTest(q=q):
                _, ctx = self.send(self.doc, self.ds, q)
                self.assertEqual(ctx['channel'], 'draft')
        self.assertEqual(self.total(), 0)
