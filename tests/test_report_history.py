"""F04 与阶段 B 复核 D。主动转交只提示核对，不把两次提交自动合并。"""
from catalog import j
from core import day
from test_knowledge import PUBLIC, note
from test_m2_m3 import BoundCase, PDF


class ReportHistory(BoundCase):
    def active(self, eid=1):
        return self.doctor(f'received-reports?eid={eid}')

    def send(self, n):
        file = self.consult('upload', **dict(PDF, name=f'虚构主动材料{n}.pdf'))['id']
        self.consult('handoff', confirmed=True, question='患者原话不在提示内' + str(n), files=[file],
                     file_dates={str(file): day(-n)}, request_id=str(n))

    def test_f04_scope_never_copies_unselected_or_other_files(self):
        self.assertEqual(self.active(), dict(latest=0, count=0, files=[]))
        self.consult('upload', **dict(PDF, name='未选择.pdf'))
        by_task = self.create(kind='report')
        previous = self.write(by_task, PDF, upload=True)['id']
        self.write(by_task, dict(files=[previous]))
        self.assertEqual(self.active()['count'], 0)
        for n in range(1, 7):
            self.send(n)
        hint = self.active()
        self.assertEqual(hint['count'], 6)
        self.assertEqual(len(hint['files']), 3)
        self.assertEqual(hint['files'][0]['name'], '虚构主动材料6.pdf')
        self.assertEqual(hint['files'][0]['occurred'], day(-6))
        self.assertEqual(hint['latest'], hint['files'][0]['document'])
        for secret in [PDF['data'], '患者原话', '未选择.pdf', '本次.pdf']:
            self.assertNotIn(secret, j(hint))
        self.call('/api/consult/received-reports?eid=1', cookie=self.cookie, status=404)
        other, _ = self.patient('小宁')
        self.assertEqual(self.active(other)['count'], 0)
        self.doctor('end', dict(eid=1, state='已完成'))
        self.doctor('received-reports?eid=1', status=409)
        new = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        self.assertEqual(self.active(new)['count'], 0)

    def test_changes_while_editing_must_be_seen_before_creation_supplement_or_reissue(self):
        task = self.create(kind='report')
        self.send(1)
        for method, args in [('link-reissue', dict(task=task['id'])),
                             ('followup-create', dict(kind='report', title='新报告', eid=1))]:
            self.doctor(method, dict(args, confirmed=True, reviewed_report=0), 409)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
        self.check_link(task)
        self.write(task, dict(files=[self.write(task, PDF, upload=True)['id']]))
        supplement = dict(task=task['id'], confirmed=True, reviewed_report=self.active()['latest'])
        self.send(2)
        self.doctor('followup-supplement', supplement, 409)
        supplement.update(reviewed_report=self.active()['latest'])
        later = self.doctor('followup-supplement', supplement)
        self.assertEqual(self.sql('SELECT parent_task FROM task WHERE id=?', later['id']), task['id'])
        self.assertEqual(self.sql('SELECT count(*) FROM attachment'), 3)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 3)

    def test_v25_tell_dispatched_version_but_use_latest_approval_for_current_answer(self):
        spec = dict(kind='article', title='复查材料', body='当时的任务正文', category='虚构', publish=True)
        raw = self.doctor('asset-save', spec)
        old = self.create(kind='article', ref=raw['ref'], ver=1)
        self.doctor('asset-save', dict(spec, ref=raw['ref'], current=1, body='文章新版本'))
        self.doctor('knowledge-save', note(**PUBLIC))
        self.assertEqual(self.check_link(old)['revision'], 1)
        self.assertEqual(self.check_link(old)['payload']['body'], spec['body'])
        self.write(old, dict(read=True))
        self.check_link(old, 410)
        info = self.consult('chat', content='上次发给我的《复查材料》是第几版？')
        self.assertIn('第 1 版', info['answer'])
        self.assertIn('当时', info['answer'])
        for phrase in [spec['body'], '文章新版本', PUBLIC['patient_body']]:
            self.assertNotIn(phrase, j(info))
        fresh = self.consult('chat', content='复查材料现在要带什么？')
        self.assertEqual(fresh['answer'], PUBLIC['patient_body'])
        self.assertNotIn(spec['body'], j(fresh))
        self.assertIn('未查到', self.consult('chat', content='上次发给我的《没有派发》是第几版？')['answer'])
