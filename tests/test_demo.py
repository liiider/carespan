"""体验库必须全新。样本不是一次真实的临床审核或医生评阅。"""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import care
import consulting
import drafts
import model
import qa_demo
import workspace
from catalog import connect, j, scalar
from core import DOCTOR, Fault, Scope, day


class VirtualDemo(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='qa-build-test-')
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / 'qa-sample.sqlite3'

    def test_never_overwrite_and_no_link_before_manual_approval(self):
        users = qa_demo.create(self.target)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        before = self.target.read_bytes()
        with self.assertRaises(FileExistsError):
            qa_demo.create(self.target)
        self.assertEqual(self.target.read_bytes(), before)
        with self.assertRaises(ValueError):
            qa_demo.create(self.target.with_name('main.sqlite3'))
        with self.assertRaises(ValueError):
            qa_demo.seed(self.target)
        with closing(connect(self.target)) as c:
            workspace.check_database(c)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM device_binding WHERE revoked IS NULL'), 0)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM comparison_review'), 0)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM sessions'), 0)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM knowledge_version'), 4)
            for user in users:
                token = user['path'].split('/')[-1]
                self.assertNotIn(token.encode(), before)
                item = care.public_invite(c, token, '')
                self.assertEqual(item['kind'], 'rebind')
                with self.assertRaises(Fault):
                    care.invite_claim(c, item)
                self.assertNotIn(user['name'], j(care.public_status(c, item)))

    def test_abort_leaves_no_partial_workspace_or_access_grant(self):
        with patch.object(qa_demo, 'materials', side_effect=ValueError('模拟故障')):
            with self.assertRaises(ValueError):
                qa_demo.create(self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.target.parent.iterdir()), [])
        self.target.with_suffix('.config').mkdir()
        with self.assertRaises(FileExistsError):
            qa_demo.create(self.target)
        self.assertFalse(self.target.exists())

    def test_original_pdf_and_two_independent_cases_when_model_is_off(self):
        users = qa_demo.create(self.target)
        with closing(connect(self.target)) as c:
            doc = Scope(c, DOCTOR)
            self.assertEqual(scalar(c, 'SELECT body FROM attachment'), qa_demo.sample_pdf(day(-3)))
            self.assertEqual(scalar(c, 'SELECT count(*) FROM task_link WHERE consumed_at IS NOT NULL'), 2)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM todo WHERE resolved_at IS NULL'), 1)
            for user, tid, question, title, expected in [
                (users[0], 2, '复查要带哪些材料？', '已交材料不重复催收', '无需重复上传'),
                (users[1], None, '居家监测怎么补？', '自测日记缺项核对', '不必补填一个估计值')]:
                eid = user['eid']
                case = care.overview(doc, dict(eid=eid))['course']
                self.assertEqual(case['open_count'], int(tid is not None))
                self.assertEqual(case['pending'], [])
                draft = drafts.create(doc, dict(eid=eid, todo=tid, question=question, confirmed=True,
                                      request_id='initial-' + str(eid)), model.disabled('private'))
                self.assertEqual(draft['mode'], 'records')
                self.assertIn(title, j(draft['knowledge']))
                if tid:
                    self.assertIn('清单', j(draft['facts']))
                    self.assertNotIn('5.8', j(draft['facts']))
                    self.assertIn(expected, draft['reply'])
                else:
                    self.assertIn('5.8', draft['summary'])
                    self.assertNotIn('5.9', draft['summary'])
                    self.assertNotIn('清单', draft['summary'])
                member = doc.enrollment(eid)['member']
                patient = Scope(c, None, bound_member=member)
                _, prepared = consulting.prepare(patient, eid, question, [])
                response = consulting.reply(prepared, model.disabled('private'))
                self.assertIn(expected, response['answer'])
                self.assertNotIn(title, j(response))
                self.assertNotIn('5.8', j(response))
                self.assertNotIn('先说已核实的内容', j(response))
            self.assertEqual(scalar(c, 'SELECT count(*) FROM task'), 2)
