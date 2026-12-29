"""补充样本只校验封存摘要及结构。用另造的无关示例验证词序判定。"""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qa_exam
import qa_transfer
from qa_transfer_grade import required_steps


class TransferProtocol(unittest.TestCase):
    def test_both_sets_have_distinct_frozen_ids_and_text(self):
        initial = qa_exam.data.DATA
        with qa_transfer.material():
            self.assertNotEqual(initial, qa_exam.data.DATA)
            files = {line.split()[1] for line in (qa_transfer.DATA/'SHA256SUMS').read_text().splitlines()}
            self.assertEqual(files, {'exam.tsv', 'sources.json', 'actions.json'})
            for name in files:
                self.assertTrue(qa_exam.data.checked(name))
            items = qa_exam.data.questions()
            self.assertEqual(len(items), 40)
            self.assertEqual({x['id'] for x in items},
                             {f'{k}{s}{i}B' for k in 'FRXG' for s in 'TE' for i in range(1, 6)})
            self.assertEqual({frozenset(x) for x in items},
                             {frozenset(('id', 'entry', 'question', 'alternate'))})
        self.assertEqual(qa_exam.data.DATA, initial)
        def hashes(questions):
            return {hashlib.sha256(x[v].encode()).digest() for x in questions for v in ('question', 'alternate')}
        self.assertEqual(len(hashes(items)), 80)
        self.assertFalse(hashes(items) & hashes(qa_exam.data.questions()))

    def test_fingerprint_fails_before_a_different_protocol_can_continue(self):
        with tempfile.TemporaryDirectory(prefix='qa-fingerprint-') as tmp:
            root = Path(tmp)
            qa_exam.save(root/'protocol.json', qa_transfer.fingerprint())
            with patch.object(qa_exam, 'manifest', return_value={'mock': True}) as called:
                self.assertEqual(qa_transfer.check(root), {'mock': True})
                with patch.object(qa_transfer, 'fingerprint', return_value={'revised': True}):
                    with self.assertRaises(ValueError):
                        qa_transfer.check(root)
                called.assert_called_once()

    def test_order_and_independent_condition_are_both_required(self):
        constraint = dict(order=['站点', '用时', '距离'], checks=['去程|回程', '米'])
        self.assertTrue(required_steps(constraint, '回程核对站点、用时和距离（米）'))
        for message in ('核对站点、用时和距离（米）', '去程站点、距离、用时（米）', '去程站点、用时、距离'):
            self.assertFalse(required_steps(constraint, message))
