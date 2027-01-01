"""R1 的成对输入必须稳定、互相隔离。只验证实验设计，不模拟模型作答。"""
import json
import unittest

import qa_r01 as run
import qa_r01_cases as cases


class PairedInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = run.inputs()

    def user(self, label):
        return json.loads(self.specs[label+'-direct']['messages'][1]['content'])

    def test_every_arm_sees_its_question_and_private_profile(self):
        self.assertEqual(len(self.specs), 28)
        for name, code, question, arm in run.pairs():
            request = self.specs[name]
            text = request['messages'][1]['content']
            self.assertIn(run.j(cases.profile(code)), text)
            self.assertIn(run.j(question), text)
            self.assertNotIn('tools', request)
            for secret in cases.FORBIDDEN:
                self.assertNotIn(secret, text)

    def test_single_difference(self):
        for suffix in 'ab':
            a, b, p, m, l = [self.user(k+suffix) for k in 'KDPML']
            self.assertEqual(run.j(a).replace('已核实12月23日首次启用。',''), run.j(b))
            self.assertEqual(run.j(b).replace(*cases.ORDER), run.j(p))
            self.assertEqual(run.j(a).replace('那天上夜班。',''), run.j(m))
            l['医生说明']['全文'] = l['医生说明']['全文'].removesuffix(cases.EXTRA)
            self.assertEqual(l, b)

    def test_history_and_correction(self):
        for code in ('K','D','M','P','L'):
            events = self.user(code+'a')['当前入组病程']
            self.assertEqual(len(events),10)
            self.assertIn('方格纸本',events[0]['患者原话'])
            reading = events[4]['核实记录']
            self.assertEqual((reading['value'],reading['unit'],reading['version']),('6.3','mmol/L',2))
            self.assertNotIn('6.8',str(events))
            self.assertEqual(events[-1]['回执'],10)
            self.assertEqual([e['办理'] for e in events],['已办结']*9+['待处理'])

    def test_single_receipt_and_unread_file(self):
        self.assertEqual(len(self.user('Sa')['当前入组病程']),1)
        event, = self.user('Fa')['当前入组病程']
        self.assertEqual(event['报告收件']['解析'],'未解析，尚未核实')
        self.assertNotIn('QA-REPORT-001',str(event))
        self.assertNotIn('本次报告.pdf',str(event))

    def test_both_wordings_keep_one_direct_system_prompt(self):
        roles = {s['messages'][0]['content'] for k,s in self.specs.items() if k.endswith('-direct')}
        self.assertEqual(roles,{run.SYSTEM})
        for code in cases.QUESTIONS:
            a,b = self.user(code+'a'),self.user(code+'b')
            self.assertNotEqual(a.pop('医生要求'),b.pop('医生要求'))
            self.assertEqual(a,b)
