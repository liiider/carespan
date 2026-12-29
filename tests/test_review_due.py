"""按安排关联的任务核对到期证据，不能拿同一人的其他回执或联系记录补全。"""
import json
import tempfile
import unittest
from unittest.mock import patch

import concepts
import evidence
import gateway
import model
import workload
from catalog import j
from core import Fault, Scope, day
from m5_baseline import setup


class ReviewDue(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.c, self.doc = setup(folder.name)
        self.addCleanup(self.c.close)

    def facts(self, eid=1):
        messages, _ = evidence.prepare(self.doc, eid, '请分开核对到期未复查的情况')
        return json.loads(messages[-1]['content'])['当前资料']['系统记录']['到期复查核对']

    def test_counts_only_due_confirmed_matches_and_doctor_scope(self):
        self.assertEqual(self.facts()['到期安排'], 0)
        self.c.execute('UPDATE followup_plan SET due=?', (day(),))
        before = self.facts()['依据'][0]
        self.assertEqual(before['派发'], '未发起')
        self.assertEqual(before['对应资料'], '未查到')
        self.assertEqual(before['医生核实'], '未知')
        self.assertEqual(before['微信联系'], '未知')
        self.assertEqual(self.facts(None)['到期待核对'], 1)
        self.assertNotIn('依据', self.facts(None))
        self.c.execute("UPDATE followup_plan SET task=1,state='已发起' WHERE eid=1")
        row = self.facts()['依据'][0]
        self.assertEqual(row['提交'], '已提交')
        self.assertEqual(row['对应资料'], '已收到')
        self.assertIn('有确认记录', row['医生核实'])
        self.assertEqual(row['微信联系'], '未知')
        self.assertEqual(row['回执'], 1)
        self.assertEqual(self.facts(None)['到期待核对'], 0)
        self.c.execute("UPDATE todo_action SET content='微信已联系' WHERE todo=1 AND kind='contact_log'")
        self.assertEqual(self.facts()['依据'][0]['微信联系'], '已登记')
        self.c.execute("UPDATE followup_plan SET state='已取消'")
        self.assertEqual(self.facts()['到期安排'], 0)
        self.c.execute("UPDATE followup_plan SET state='已发起' WHERE eid=1")
        self.c.execute("UPDATE enrollment SET state='已完成' WHERE id=1")
        self.assertEqual(self.facts(None)['到期安排'], 0)
        with self.assertRaises(Fault):
            workload.review_due(Scope(self.c, None, bound_member=2), 2)

    def test_do_not_conflate_forwarding_and_contact_or_handling_and_confirmation(self):
        self.c.execute("UPDATE followup_plan SET task=1,state='已发起',due=? WHERE eid=1", (day(-1),))
        self.c.execute("UPDATE task_link SET forwarded_at=? WHERE task=1", (day(-1),))
        self.c.execute("UPDATE document_detail SET source_document=NULL WHERE source_document=1")
        evidence_row = self.facts()['依据'][0]
        self.assertEqual(evidence_row['微信联系'], '未知')
        self.assertEqual(evidence_row['转发'], '已标记')
        self.assertEqual(evidence_row['医生核实'], '未知')
        self.assertEqual(self.facts()['到期待核对'], 1)
        self.c.execute("UPDATE followup_plan SET task=2 WHERE eid=1")
        row = self.facts()['依据'][0]
        self.assertEqual(row['对应资料'], '未查到')
        self.assertNotIn('回执', row)
        self.assertNotIn('小宁', j(row))

    def test_factual_output_on_both_model_modes(self):
        self.c.execute("UPDATE followup_plan SET due=? WHERE eid=1", (day(-1),))
        for q in concepts.REVIEW_DUE.aliases:
            messages, _ = evidence.prepare(self.doc, 1, q)
            for cfg in (model.disabled('private'), model.disabled('cloud')):
                with patch.object(model, 'complete', side_effect=AssertionError):
                    body, metrics = gateway.answer(messages, lambda _: None, cfg, allow_records=True)
                for text in (day(-1), '到期待核对 1', '微信联系', '未知', '医生核实', '对应资料', '提交'):
                    self.assertIn(text, body)
                self.assertNotIn('小宁', body)
                self.assertEqual(metrics['channel'], 'records')
