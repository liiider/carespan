"""冻结的 M4.3 观察只在原提交上断言。改造后的结果用同一组输入独立验收。"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import budgets
from catalog import connect, scalar
from core import DOCTOR, Scope
import m5_baseline as baseline
import workspace

ROOT = baseline.ROOT
EXAM = ROOT / 'tests/acceptance'


class Baseline(unittest.TestCase):
    def test_snapshot_and_budgets(self):
        self.assertEqual(baseline.check_samples(), 'b6adc8c54c878d406a05a47aef2f0b4b1045f105013b4df79aa96f347f434d24')
        self.assertEqual([tuple(vars(x).values()) for x in budgets.TASKS.values()],
                         [(15, (2000, 3500, 1500), 12000), (90, (5000, 9000, 6000), 24000),
                          (75, (4000, 7000, 5000), 24000)])

    def test_original_v9_four_paths(self):
        if not (ROOT / '.git').exists() or subprocess.run(
                ['git', 'cat-file', '-e', baseline.BASE + '^{commit}'], cwd=ROOT, capture_output=True).returncode:
            self.skipTest('需要含 94e7be2 的 Git 历史才能重放 v9，当前代码的测试仍执行')
        result = json.loads(subprocess.check_output([sys.executable, '-B', str(ROOT / 'tests/m5_baseline.py'),
                                                     '--json'], cwd=ROOT))
        self.assertEqual(result['schema'], '9')
        items = result['rows']
        self.assertEqual([x['note'] for x in items[:3] + items[-1:]], [True, True, False, True])
        self.assertEqual([x['read'][0]['摘录字符数'] for x in items[3:6]], [440, 178, 558])
        self.assertEqual([(x['rule'], x['exception']) for x in items[3:6]],
                         [(True, False), (False, True), (True, True)])
        self.assertNotIn(baseline.TITLE, [r[0] for r in items[9]['source']])
        patient = [x for x in items if x['label'] == '患者']
        self.assertIn('无需重复上传', patient[0]['answer'])
        self.assertIn('电话核对', patient[1]['answer'])
        self.assertNotIn('电话核对', patient[2]['answer'])
        self.assertEqual([x['transfer'] for x in patient[3:5]], [True, False])
        self.assertIn('填写的题目', patient[5]['answer'])

    def test_empty_and_independent_library(self):
        with tempfile.TemporaryDirectory(prefix='qa-baseline-') as folder, patch.object(
                workspace, 'CATALOG', Path(folder) / 'absent.sqlite3'):
            paths = [workspace.initialize(Path(folder) / ('qa-' + name + '.sqlite3'), 'empty')
                     for name in ('alpha', 'beta')]
            with closing(connect(paths[0])) as first, closing(connect(paths[1])) as second:
                with first:
                    baseline.upload(Scope(first, DOCTOR), baseline.NOTE_TITLE, baseline.NOTE)
                self.assertEqual(scalar(first, 'SELECT count(*) FROM asset'), 1)
                for table in ('member', 'task', 'enrollment', 'todo', 'asset', 'page'):
                    self.assertFalse(scalar(second, 'SELECT count(*) FROM ' + table))
                # 旧 empty 仍自带体验方案及阶段索引，不能误判为甲库的文献。
                self.assertEqual(scalar(second, 'SELECT count(*) FROM program'), 1)
                self.assertEqual(scalar(second, "SELECT count(*) FROM chunks WHERE kind!='stage'"), 0)
                self.assertFalse(scalar(second, "SELECT count(*) FROM chunks WHERE instr(body,'青栎签')"))
                for c in (first, second):
                    workspace.check_database(c)

    def test_reserved_set_is_frozen_and_balanced(self):
        # 只核对分布与文件摘要。应用和开发回归均不读取评阅题或评分键。
        for line in (EXAM / 'SHA256SUMS').read_text().splitlines():
            sha, file = line.split()
            self.assertEqual(hashlib.sha256((EXAM / file).read_bytes()).hexdigest(), sha)
        ids = [line.split('\t', 1)[0] for line in (EXAM / 'exam.tsv').read_text().splitlines()[1:]]
        self.assertCountEqual(ids, [group + specialty + str(i) for group in 'FRXG' for specialty in 'TE'
                                    for i in range(1, 6)])
