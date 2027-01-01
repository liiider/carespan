"""只检查 R1 对照设计，不读取个人工作库，不需要本地推理服务或上一轮的输出。"""
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest

import qa_r1_factors as trial
from catalog import j

PDF_READY = (Path('/System/Library/Fonts/STHeiti Light.ttc').is_file() and
             all(importlib.util.find_spec(x) for x in ('reportlab', 'fitz')))


class Protocol(unittest.TestCase):
    def test_identifiers_preserve_the_original(self):
        import qa_r1_factor_review as view
        raw = '2026-12-09，结果 6.5，见 [R4.2, R4N]。另写 [3, D2]，仍保留 3。'
        self.assertEqual(view.listed(raw), ['R4.2', 'R4N', '3', 'D2'])
        self.assertEqual(''.join(x + y for x, y in view.pieces(raw)), raw)

    def test_pair_times_ignore_incomplete_answers(self):
        import qa_r1_factor_review as view
        def row(t):
            return {'met': None if not t else dict(first_ms=2, total_ms=t,
                    prompt_tokens=99, completion_tokens=18)}
        rows = {str(i): {'arms': {'C': row(v), 'D': row(w)}}
                for i, (v, w) in enumerate([(100, 61), (0, 1), (83, 92)])}
        r = view.pairwise(rows, 'C', 'D')
        self.assertEqual((r['n'], r['faster'], r['median']['total_ms']), (2, 1, -15))

    def test_each_request_once(self):
        expected = {k + '-' + g for k in trial.SCENES for g in 'BCDE'}
        self.assertCountEqual(trial.schedule(), expected)
        self.assertEqual(len(expected), 24)

    def test_preserve_requested_records(self):
        for k in trial.SCENES:
            for item in ('P1', 'P10', 'D1', 'U1', 'M8', 'Z', 'F1'):
                self.assertTrue(trial.visible(item, k))
            for item in trial.old.checks.CHECKS[k][0].split():
                self.assertTrue(trial.visible(item, k))
        self.assertFalse(trial.visible('R8.1', '01'))
        self.assertTrue(trial.visible('R8.1', '08'))


@unittest.skipUnless(PDF_READY, '虚构原件使用 ReportLab、PyMuPDF 与演练机字体')
class FreezeInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(prefix='qa-check-factors-') as tmp:
            cls.sub = {k: trial.old.snapshot(trial.old.cases.task(k), tmp) for k in trial.SCENES}
        cls.arms = {k: {g: trial.build(v['requests']['direct'], k, g) for g in 'ABCDE'}
                    for k, v in cls.sub.items()}

    def test_full_protocol(self):
        for key, arms in self.arms.items():
            trial.check_design(key, arms, self.sub[key], trial.old.checks.CHECKS[key])
            for group, packet in arms.items():
                self.assertNotIn('tools', packet)
                self.assertEqual(packet['model'], trial.legacy.MODEL)
                self.assertNotIn(trial.old.checks.CHECKS[key][1], j(packet))
                self.assertEqual(packet['messages'][0]['content'].count(trial.CITE),
                                 int(group in 'CDE'))

    def test_citation_is_the_only_difference(self):
        for arms in self.arms.values():
            b = copy.deepcopy(arms['B'])
            b['messages'][0]['content'] += '\n' + trial.CITE
            self.assertEqual(b, arms['C'])

    def test_no_change_to_time_or_text(self):
        for key, arms in self.arms.items():
            self.assertEqual(trial.triples(arms['C']), trial.triples(arms['D']))
            for group in 'DE':
                body = trial.unpack(arms[group])[1]
                heads = body['资料']['本次事项']
                current = body['当前回执']
                self.assertIn('Z', [row[0] for row in heads])
                self.assertIn('P' + str(current), [row[0] for row in heads])
                for row in heads:
                    self.assertTrue(row[0] in {'Z', 'U1'} or '回执' + str(current) + ' · ' in row[1])
                for i in trial.triples(arms[group]):
                    self.assertEqual(trial.triples(arms['A'])[i], trial.triples(arms[group])[i])
            miss = set(trial.triples(arms['D'])) - set(trial.triples(arms['E']))
            self.assertTrue(miss)
            self.assertTrue(all(s.startswith(('K', 'R', 'X')) for s in miss))

    def test_unplanned_edit_fails(self):
        arms = copy.deepcopy(self.arms['03'])
        arms['E']['messages'][1]['content'] = arms['E']['messages'][1]['content'].replace(
            '复核用药', '替换后的测试文字')
        with self.assertRaises(AssertionError):
            trial.check_design('03', arms, self.sub['03'], trial.old.checks.CHECKS['03'])


if __name__ == '__main__':
    unittest.main()
