"""临时库验证医患变更通知的事务边界和可见范围，不调用模型。"""
from contextlib import closing

import app
from catalog import connect, j, scalar
from test_m1 import LocalService


class CareSync(LocalService):
    def version(self):
        return self.doctor('care-revision')

    def test_only_committed_changes_are_visible(self):
        self.call('/api/doctor/care-revision', status=401)
        initial = self.version()
        self.assertEqual(initial, self.doctor('home')['care_revision'])
        with closing(connect(self.path)) as c:
            with self.assertRaises(RuntimeError), app.care_transaction(c, True):
                c.execute("INSERT INTO meta VALUES('qa_marker','not committed')")
                self.assertEqual(self.version(), initial)
                raise RuntimeError('模拟写入失败')
            self.assertIsNone(scalar(c, "SELECT value FROM meta WHERE key='qa_marker'"))
            with app.care_transaction(c, True):
                c.execute("DELETE FROM meta WHERE key='qa_marker'")
            self.assertEqual(self.version(), initial)
        _, token = self.invite()
        after = self.version()
        self.assertNotEqual(after, initial)
        self.assertEqual(after, self.doctor('home')['care_revision'])
        self.call('/api/public/invite?token=' + token)
        self.call('/api/public/invite-submit', {'token': token, 'consent': False}, status=400)
        self.assertEqual(self.version(), after)
        self.submit(token)
        self.assertNotEqual(self.version(), after)

    def test_bound_watch_is_read_only_and_patient_progress_is_scoped(self):
        iid, token = self.invite()
        receipt = self.submit(token)
        eid = self.review(iid, program=self.plan['ref'], ver=self.plan['current'])['eid']
        device = self.claim(token, receipt)
        url = '/api/consult/session?watch=1'
        self.call(url, status=401)
        self.call(url + '&eid=9999', cookie=device, status=409)
        self.call('/api/doctor/care-revision', cookie=device, status=401)
        original = self.session(device)
        version = self.version()
        with closing(connect(self.path)) as c:
            with c:
                c.execute("UPDATE device_binding SET last_seen='2020-01-01 12:00:00'")
            progress = self.call(url, cookie=device)[0]
            self.assertEqual(progress, original)
            self.assertNotIn('care_revision', progress)
            self.assertEqual(scalar(c, "SELECT last_seen FROM device_binding"), '2020-01-01 12:00:00')
        self.assertEqual(self.version(), version)
        data = dict(eid=eid, question='虚构的内部核对请求', request_id='one', round='first', confirmed=True)
        self.call('/api/consult/handoff', data, device)
        self.assertNotEqual(self.version(), version)
        self.call('/api/consult/handoff', data, device)
        item, = self.doctor('workbench')['todos']
        read = dict(id=item['id'], kind='read')
        self.doctor('todo-act', read)
        seen = self.version()
        self.doctor('todo-act', read)
        self.assertEqual(self.version(), seen)
        self.doctor('todo-act', dict(id=item['id'], kind='internal_note', content='仅本次核对可见'))
        updated = self.version()
        self.assertNotEqual(updated, seen)
        self.doctor('todo-act', dict(id=item['id'], kind='public_reply', expected_action=0,
                                     content='旧窗口提交', visible_to_patient=True), 409)
        self.assertEqual(self.version(), updated)
        current = self.call(url, cookie=device)[0]
        self.assertEqual(current['statuses'][0]['status'], '医生已阅')
        self.assertNotRegex(j(current), '仅本次核对可见|旧窗口提交|虚构的内部核对请求|care_revision')
        self.doctor('end', dict(eid=eid, state='已完成'))
        self.assertNotIn('projects', self.call(url, cookie=device)[0])
        self.call(url + '&eid=' + str(eid), cookie=device, status=409)
