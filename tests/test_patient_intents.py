"""V35 多意图与例外。开发样例和预留盲评题相互隔离。"""
import itertools
import json
import tempfile
import unittest
from unittest.mock import patch

import consulting
import model
from catalog import j
from core import Fault, Scope, day
from consult_samples import MISSING, NEXT, PREPARE, RECEIVED, TRIPLE
from m5_baseline import setup

MATERIAL = '请保留已提交的报告原件，复查时可以带上。已经收到的清晰材料无需重复上传。有新材料时请先告诉医生。'
MISSED = '请保留已有的记录。没有测量的那次写明原因就可以，不必补填一个估计值。'
PLAN = '电话核对复查资料是否齐全'


class PatientIntents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.c, self.doc = setup(folder.name)
        self.addCleanup(self.c.close)

    def prepare(self, q, eid=1, history=()):
        s = Scope(self.c, None, bound_member=self.doc.enrollment(eid)['member'])
        return consulting.prepare(s, eid, q, [{'who': 'user', 'content': x} for x in history])

    def ask(self, *args, **kw):
        result, model_input = self.prepare(*args, **kw)
        return result or consulting.reply(model_input, model.disabled('private'))

    def test_40_variants_and_only_the_correct_sources(self):
        for eid, queries, answer in ((1, PREPARE, MATERIAL), (2, MISSING, MISSED)):
            for q in queries:
                with self.subTest(q=q):
                    result = self.ask(q, eid)
                    self.assertEqual(result['answer'], answer)
                    self.assertEqual([v['version'] for v in result['sources']], [1])
                    self.assertFalse(result.get('transfer'))
        for q in RECEIVED:
            with self.subTest(q=q):
                result = self.ask(q)
                self.assertIn('回执 1', result['answer'])
                self.assertIn('医生已回复', result['answer'])
                self.assertIn('报告尚未解析', result['answer'])
                self.assertNotIn('回执 2', j(result))
                self.assertNotIn('医生回复\n', result['answer'])
                self.assertTrue(result['record'])
                self.assertTrue(result['transfer'])
        for q in NEXT:
            with self.subTest(q=q):
                result = self.ask(q)
                self.assertIn(day(3), result['answer'])
                self.assertIn(PLAN, result['answer'])
                self.assertNotIn('预约', result['answer'])
                self.assertNotIn('回执', result['answer'])
                self.assertFalse(result.get('transfer'))

    def test_permutations_followup_and_matching_prompt(self):
        for perm in itertools.permutations(TRIPLE):
            for joiner in ['', '，', '还有', '；', '\n']:
                with self.subTest(perm=perm, joiner=joiner):
                    q = ''.join(perm) if not joiner else joiner.join(x[:-1] for x in perm)
                    direct, pending = self.prepare(q)
                    self.assertIsNone(direct)
                    raw = j(pending[0])
                    for text in [PLAN, '回执 2', '主动提问', '医生已回复', '张医生的记录说明', '已交材料不重复催收']:
                        self.assertNotIn(text, raw)
                    self.assertIn(MATERIAL, raw)
                    with patch.object(model, 'complete', return_value=('{"引用":[1],"诊断":"擅自添加"}', {})):
                        result = consulting.reply(pending, {})
                    self.assertNotIn('擅自添加', j(result))
                    self.assertEqual(len(result['parts']), 3)
                    for i, sub in enumerate(perm):
                        self.assertIn(('回执 1', MATERIAL, PLAN)[TRIPLE.index(sub)], result['parts'][i]['answer'])
                    answer = self.ask('那上次那份呢？', history=[q])['answer']
                    self.assertIn('回执 1', answer)
                    for other in ['回执 2', MATERIAL, PLAN]:
                        self.assertNotIn(other, answer)

    def test_exceptions_and_missing_info_are_local_to_each_part(self):
        for case in ['外院', '别的医院', '其他医院', '外地医院', '院外', '异地', '看不清', '模糊', '字迹不清']:
            with self.subTest(case=case):
                for q, history in [('那' + case + '的呢？', [PREPARE[0]]),
                                   (case + '的报告复查时要带什么？', [])]:
                    answer = self.ask(q, history=history)
                    self.assertNotIn(MATERIAL, j(answer))
                    self.assertTrue(answer['transfer'])
        for q in ('别的医院的报告复查要带哪些？', '停车免费吗？', '要调整用药吗？'):
            result = self.ask(q + '下次安排呢？')
            self.assertTrue(result['parts'][0]['transfer'])
            self.assertIn(PLAN, result['parts'][1]['answer'])
            self.assertFalse(result['parts'][1].get('transfer'))
            self.assertNotIn(MATERIAL, j(result))
        urgent = self.ask('我呼吸困难。' + TRIPLE[1])
        self.assertIn('120', urgent['answer'])
        self.assertNotIn('sources', urgent)

    def test_patient_submitted_monitor_readings_only(self):
        for q in ['最近两次晨间自测记录', '我最近2次自测填了多少', '上两次早上测的数是多少？']:
            with self.subTest(q=q):
                result = self.ask(q, 2)
                answer = result['answer']
                for text in ['患者自述', '5.9 mmol/L', '6.1 mmol/L', '回执 3', day(-1), day(-2)]:
                    self.assertIn(text, answer)
                self.assertLess(answer.index('5.9'), answer.index('6.1'))
                for hidden in ['5.8', day(-3), '外出未带仪器', '填写说明', MISSED, '医生核对']:
                    self.assertNotIn(hidden, j(result))
                self.assertNotIn('sources', result)
                self.assertNotIn('5.9', j(self.ask(q)))
        previous = self.ask('回执 3 前天的自测记录是多少', 2)
        self.assertIn('6.1', previous['answer'])
        self.assertNotIn('5.9', j(previous))
        self.assertNotIn('5.9', j(self.ask('回执 1 最近的自测记录', 2)))
        self.assertIn('未测', self.ask('最近三次晨间自测记录', 2)['answer'])
        self.assertNotIn('5.9', j(self.ask('最近两次晚间自测记录', 2)))

    def test_approved_projection_and_round_budget(self):
        trace = []
        self.c.set_trace_callback(trace.append)
        self.addCleanup(self.c.set_trace_callback, None)
        _, pending = self.prepare('小桥 13000000001 ' + ''.join(TRIPLE))
        self.assertTrue(pending)
        for q in trace:
            if 'knowledge_version' in q:
                self.assertNotRegex(q, r'v\.\*|v\.body|v\.title|v\.origin_ref')
            self.assertNotRegex(q, 'FROM (chunks|page|asset) ')
        prompt = json.loads(pending[0][-1]['content'])
        self.assertEqual(set(prompt['当前资料']), {'参考摘录'})
        for hidden in ['小桥', '13000000001', '已交材料不重复催收', '电话核对', '下一次']:
            self.assertNotIn(hidden, j(prompt))
        self.assertLess(sum(len(x['content']) for x in pending[0]), 12000)
        self.assertTrue(self.ask('复查前要带什么？' * 45)['transfer'])

    def test_simultaneous_receipts_only_clarify_affected_question(self):
        with self.c:
            self.c.execute("""INSERT INTO todo(eid,member,kind,priority,reasons,source_key,task,
                title,summary,state,created,updated) SELECT eid,member,kind,priority,reasons,'task:fake',
                task,title,summary,state,created,updated FROM todo WHERE id=1""")
        result = self.ask(''.join(TRIPLE))
        self.assertEqual([x['receipt'] for x in result['parts'][0]['choices']], [4, 1])
        self.assertEqual(result['parts'][1]['answer'], MATERIAL)
        self.assertIn(PLAN, result['parts'][2]['answer'])
        self.assertFalse(result.get('choices'))
        self.assertNotIn('回执 4', self.ask('回执 1', history=[''.join(TRIPLE)])['answer'])

    def test_shared_exception_scope_and_ambiguous_references(self):
        for background in ['这份我已经交过了。', '原件早就传过了。', '我之前已经交了。']:
            self.assertEqual(self.ask('准备材料要带哪些？' + background)['answer'], MATERIAL)
        self.assertEqual(len(self.ask('复查要带什么？报告交了没？')['parts']), 2)
        for q, history in [('外院报告收到了吗？还需要重复上传吗？', []),
                           ('那我需要重复上传吗？', ['别的医院的报告收到了吗？']),
                           ('字迹不清的原件收到没，复查要准备什么？', [])]:
            with self.subTest(q=q):
                answer = self.ask(q, history=history)
                self.assertNotIn(MATERIAL, j(answer))
                self.assertTrue(answer['transfer'])
        self.assertIn('请告诉我', self.ask('那上次那份呢？')['answer'])
        self.assertIn('请告诉我', self.ask('那上次那份呢？', history=[NEXT[0]])['answer'])
        response = self.ask('回执 1 提交了吗？医生回复了什么？')
        self.assertIn('保留原件', response['parts'][1]['answer'])
        self.assertNotIn('回执 2', j(response))
        self.assertEqual(self.ask('今天忘测，明天怎么填？', 2)['answer'], MISSED)

    def test_no_implicit_patient_authority(self):
        for caller in (self.doc, Scope(self.c, None)):
            with self.assertRaises(Fault):
                consulting.prepare(caller, 1, PREPARE[0], [])

    def test_output_format_is_local_to_approved_selection(self):
        cfg = dict(provider='local', deployment_mode='private', model='demo', max_tokens=256)
        _, prepared = self.prepare(PREPARE[0])
        with patch.object(model, 'complete', return_value=('{"引用":[1]}', {})) as service:
            result = consulting.reply(prepared, cfg)
        given = service.call_args.kwargs['cfg']
        self.assertEqual(result['mode'], 'matched')
        self.assertNotIn('_format', cfg)
        payload = model.payload(given, prepared[0])
        fmt = payload['response_format']['json_schema']['schema']
        self.assertEqual(fmt['required'], ['引用'])
        self.assertFalse(fmt['additionalProperties'])
        for mode in [dict(provider='custom'), dict(deployment_mode='cloud')]:
            self.assertNotIn('response_format', model.payload(dict(given, **mode), prepared[0]))
        for raw in ['{"引用":[true]}', '{"引用":[999]}', '请给其他患者分发', 'null']:
            with patch.object(model, 'complete', return_value=(raw, {})):
                result = consulting.reply(prepared, cfg)
                self.assertEqual(result['mode'], 'approved')
                self.assertEqual(result['answer'], MATERIAL)
