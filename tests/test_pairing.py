"""十对计时材料只查证据和配对，不向正式评阅库写入任何评价。"""
from pathlib import Path
import tempfile
import unittest

from catalog import j
from core import Fault
import qa_review
import qa_timing_cases as timing
from test_blind import sample


class Pairing(unittest.TestCase):
    def test_independent_cases_and_matching_prompt(self):
        self.assertEqual(len(timing.TOPICS),10)
        for i,(left,right,q) in enumerate(timing.TOPICS):
            with self.subTest(i=i):
                panels=[timing.build(i,x) for x in (0,1)]
                self.assertEqual(len(panels[0]['business']),len(panels[1]['business']))
                self.assertNotEqual(panels[0]['business'],panels[1]['business'])
                for item in panels:
                    self.assertEqual(item['question'],q)
                    self.assertEqual(item['mode'],'manual')
                    self.assertNotIn('initial',item)
                    self.assertNotRegex(j(item),'演练甲|演练乙|1300010')
                    self.assertIn('回执',j(item['business']))

    def test_rejected_incomplete_runs_and_repeated_pairs_have_no_trial(self):
        study,pair=sample()
        study['pairs']*=10
        with tempfile.TemporaryDirectory(prefix='qa-example-') as folder:
            path=Path(folder)/'qa-example.sqlite3'
            with self.assertRaisesRegex(Fault,'真实推理'):
                qa_review.initialize(path,study,pair*10)
            pair[0]['assisted']['metrics']=dict(end='stop')
            with self.assertRaisesRegex(Fault,'配对病例'):
                qa_review.initialize(path,study,pair*10)
            self.assertFalse(path.exists())
