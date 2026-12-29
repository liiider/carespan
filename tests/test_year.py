"""用同一虚构医生的一年资料检查边界和历史取材，不作为生产容量承诺。"""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import care
import draft_context
import drafts
import inbox
import model
import reuse
import workspace
from catalog import connect, j, scalar
from core import DOCTOR, Scope, day
from year_sample import populate_year


class Year(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix='qa-year-')
        cls.addClassCleanup(cls.folder.cleanup)
        cls.path = workspace.initialize(Path(cls.folder.name) / 'qa-annual.sqlite3', 'empty')
        populate_year(cls.path)

    def test_workbench_does_not_transmit_all_closed_records(self):
        with closing(connect(self.path)) as c:
            s = Scope(c, DOCTOR)
            self.assertEqual(len(care.people(s, {})), 300)
            self.assertEqual(scalar(c, 'SELECT count(*) FROM todo'), 3600)
            bench = care.workbench(s, {})
            self.assertEqual(len(bench['todos']), 30)
            self.assertEqual(sum(x['resolved_at'] is None for x in bench['todos']), 30)
            self.assertNotIn('Y299', j(bench))
            self.assertEqual(len(care.overview(s, {'eid': 299})['todos']), 12)
            self.assertIn('Y299', j(care.person(s, {'id': 299})['timeline']))
            self.assertIn('Y299', j(inbox.detail(s, {'id': 3588})))
            # 同一个工作台还应保留最近七天办结的原有分组。未处理事项不受提交日期限制。
            c.execute('UPDATE todo SET resolved_at=? WHERE id=1', (day(-6)+' 09:00:00',))
            c.execute('UPDATE todo SET resolved_at=? WHERE id=2', (day(-7)+' 23:59:59',))
            c.execute('UPDATE todo SET created=? WHERE id=3600', (day(-90)+' 12:00:00',))
            selected = {x['id'] for x in care.workbench(s, {})['todos']}
            self.assertEqual(len(selected), 31)
            self.assertIn(3600, selected)
            self.assertIn(1, selected)
            self.assertNotIn(2, selected)

    def test_yearly_record_keeps_the_complete_history_but_limits_current_model_input(self):
        with closing(connect(self.path)) as c:
            s = Scope(c, DOCTOR)
            timeline = care.person(s, {'id': 300})['timeline']
            self.assertEqual(len([x for x in timeline if x['kind'] == '监测记录']), 360)
            self.assertEqual(len([x for x in timeline if '仪器暂时未带' in x['content']]), 2)
            view = draft_context.collect(s, 300, 3600)
            sent = j(draft_context.messages(s, 300, view))
            self.assertEqual(len(view['facts']['监测序列']), 24)
            self.assertEqual(len(view['facts']['待补充与待核实']), 2)
            self.assertIn('年度自测核对顺序', sent)
            self.assertIn('仪器暂时未带', sent)
            self.assertNotIn('Y299', sent)
            self.assertNotIn('虚构患者', sent)
            self.assertEqual(view['facts']['医生待处理数'], 1)
            for gap in view['facts']['待补充与待核实']:
                self.assertTrue(any(x['kind']=='reading' and x['id']==gap['reading'] for x in view['sources']))

    def test_reuse_rechecks_all_patient_identifiers_once_per_preview(self):
        with closing(connect(self.path)) as c:
            s = Scope(c, DOCTOR)
            draft = drafts.create(s, dict(eid=300, todo=3600, confirmed=True, request_id='year'), model.disabled('private'))
            c.execute("UPDATE member SET name='虚构患者阿天' WHERE id=99")
            edited = drafts.edit(s, dict(id=draft['id'], eid=300, version=1, request_id='year-edit',
                reply=('按时间核对原始记录。' * 25) + '不要复用虚构患者099的情况。虚构患者阿天来过。', confirmed=True))
            traces = []
            c.set_trace_callback(traces.append)
            safe = reuse.preview(s, dict(eid=300, draft=draft['id'], version=edited['version'], action='experience'))
            self.assertNotIn('患者099', safe['body'])
            self.assertNotIn('虚构患者阿天', safe['body'])
            self.assertIn('按时间核对原始记录', safe['body'])
            self.assertLessEqual(sum('SELECT name,phone,mrn,code FROM member' in q for q in traces), 1)
