"""V13、V17、V19 的本机演练。只使用临时的虚构库，副本不带模型配置与旧会话权限。"""
import base64
import sqlite3
from contextlib import closing
from unittest.mock import patch

import model
import qa_recovery
import workspace
from catalog import checksum, connect, j, scalar, search
from test_drafts import DraftCase, generated
from test_gateway import start_model
from test_knowledge import ASK, PUBLIC
from test_m2_m3 import PDF


class Recovery(DraftCase):
    def test_online_snapshot_and_independent_recovery(self):
        self.prepare_case()
        service, _ = start_model(self)
        service.generate = lambda _: generated()[0]
        draft = self.generate(todo=2)
        self.change(draft, reply='保留之前的原件。')
        thread = self.doctor('thread-create', {'eid': 1})
        self.doctor('chat', dict(thread, content='复查材料有哪些？', request='stored'))
        active = self.create(kind='report', title='等待提交的原件')
        link = active['link'].split('/')[-1]
        self.write(active, dict(PDF, name='仅暂存.pdf'), upload=True)
        self.consult('upload', **dict(PDF, name='未转交.pdf'))
        _, pending = self.invite()
        _, submitted = self.invite()
        receipt = self.submit(submitted)
        approved_id, approved = self.invite()
        unclaimed = self.submit(approved, name='待领取')
        self.review(approved_id)
        snapshot = self.root / 'qa-frozen.sqlite3'
        restored = self.root / 'qa-restored.sqlite3'
        with closing(connect(self.path)) as live:
            live.execute('PRAGMA wal_autocheckpoint=0')
            with live:
                live.execute("INSERT INTO meta VALUES('wal_test','写入日志内')")
            self.assertTrue(self.path.with_name(self.path.name + '-wal').stat().st_size > 0)
            counts = qa_recovery.copy_verified(self.path, snapshot)
            self.assertEqual(scalar(live, 'SELECT count(*) FROM staged_file WHERE consumed=0'), 2)
        self.assertEqual(counts, {'患者': 2, '入组': 1, '档案': 2, '原件': 1, '知识版本': 1, '草稿': 1, '安排': 1})
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
        self.assertFalse(snapshot.with_suffix('.config').exists())
        original = checksum(snapshot)
        with self.assertRaises(FileExistsError):
            qa_recovery.copy_verified(self.path, snapshot)
        # 备份完成后的写入只保留在当前工作的原库。
        self.act('internal_note', id=2, content='快照之后才补的记录')
        self.assertEqual(qa_recovery.copy_verified(snapshot, restored), counts)
        self.assertEqual(checksum(snapshot), original)
        self.assertFalse(restored.with_suffix('.config').exists())
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
        with closing(connect(restored)) as c:
            self.assertEqual(scalar(c, "SELECT value FROM meta WHERE key='wal_test'"), '写入日志内')
            for table in ('sessions', 'challenge', 'invite_receipt', 'staged_file'):
                self.assertEqual(scalar(c, 'SELECT count(*) FROM ' + table), 0)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM device_binding WHERE revoked IS NULL'), 0)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM task_link WHERE revoked_at IS NULL'), 0)
            self.assertEqual(scalar(c, 'SELECT body FROM attachment'), base64.b64decode(PDF['data']))
            self.assertEqual(scalar(c, 'SELECT count(*) FROM assist_edit'), 2)
            self.assertEqual(scalar(c, 'SELECT version FROM draft_reference'), 1)
            self.assertTrue(search(c, '复查', ['personal']))
            workspace.check_database(c)
        second, doctor = self.start(restored.stem)
        self.assertEqual(second.provider['provider'], 'disabled')
        self.assertEqual(model.demo_configuration(db_path=self.path)['provider'], 'custom')

        def call(path, data=None, cookie='', status=200):
            return self.call('/api/' + path, data, cookie, status, server=second)

        # 将凭证换成新端口的 Cookie 名，排除仅由端口差异挡住的情况。
        def moved(cookie):
            return cookie.replace(str(self.server.server_port), str(second.server_port), 1)

        call('doctor/home', cookie=moved(self.doc), status=401)
        call('consult/session', cookie=moved(self.cookie), status=401)
        for token, proof in [(pending, ''), (submitted, receipt), (approved, unclaimed)]:
            call('public/invite?token=' + token, cookie=moved(proof), status=410)
        self.assertNotIn('快照之后', j(call('doctor/todo?id=2', cookie=doctor)))
        self.assertIn('复查材料有哪些', j(call('doctor/thread?id=' + str(thread['id']), cookie=doctor)))
        restored_draft = call('doctor/draft-detail?id=1&eid=1', cookie=doctor)[0]
        self.assertEqual(restored_draft['reply'], '保留之前的原件。')
        self.assertEqual(restored_draft['knowledge'][0]['version'], 1)
        # 新邀请另行核实本人，旧任务只重发链接，不多建任务。
        invitation, _ = call('doctor/invite-create', {'kind': 'rebind', 'member': 1}, doctor)
        token = invitation['link'].split('/')[-1]
        _, proof = call('public/invite-submit', dict(token=token, name='小桥', phone='13000000001', consent=True))
        call('doctor/invite-review', dict(id=invitation['id'], action='approve'), doctor)
        _, device = call('public/invite-claim', dict(token=token), proof)
        call('public/task?token=' + link, cookie=device, status=410)
        response, _ = call('consult/chat', dict(eid=1, round='fresh', content=ASK), device)
        self.assertEqual(response['answer'], PUBLIC['patient_body'])
        new, _ = call('doctor/link-reissue', dict(task=active['id']), doctor)
        self.assertEqual(new['id'], active['id'])
        call('public/task?token=' + new['link'].split('/')[-1], cookie=device)
        self.check_link(active)
        self.call('/api/public/invite?token=' + pending)
        self.call('/api/public/invite?token=' + submitted, cookie=receipt)
        self.assertIn('快照之后', j(self.doctor('todo?id=2')))

    def test_rejects_old_names_link_aliases_and_existing_configuration(self):
        dst = self.root / 'qa-check.sqlite3'
        for name in ['main.sqlite3', 'qa-.sqlite3', 'qa-xx.txt']:
            with self.assertRaises(ValueError):
                qa_recovery.copy_verified(self.path, self.root / name)
        dst.symlink_to(self.path)
        with self.assertRaises(ValueError):
            qa_recovery.copy_verified(dst, self.root / 'qa-copy.sqlite3')
        target = self.root / 'qa-existing.sqlite3'
        target.with_suffix('.config').mkdir()
        with self.assertRaises(FileExistsError):
            qa_recovery.copy_verified(self.path, target)
        self.assertFalse(target.exists())
        stale = self.root / 'qa-stale.sqlite3'
        stale.with_name(stale.name + '-wal').touch()
        with self.assertRaises(FileExistsError):
            qa_recovery.copy_verified(self.path, stale)
        self.assertFalse(stale.exists())

    def test_failure_before_publication_keeps_target_absent_and_source_open(self):
        target = self.root / 'qa-failure.sqlite3'
        with patch.object(qa_recovery, 'revoke_copy', side_effect=sqlite3.OperationalError('虚构故障')):
            with self.assertRaises(sqlite3.OperationalError):
                qa_recovery.copy_verified(self.path, target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob('qa-restore-*')), [])
        self.session(self.cookie)
        self.assertTrue(self.doctor('people'))
