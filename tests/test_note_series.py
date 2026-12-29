"""医师确认的随访原文只按明确测量时间参与对照。"""
from contextlib import closing

import evidence
import knowledge
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_drafts import DraftCase
from test_gateway import start_model


class NoteSeries(DraftCase):
    def setUp(self):
        super().setUp()
        self.metrics('U')

    def metrics(self, unit):
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[
            dict(key='am', label='晨间自测', unit=unit, type='number', position=1, enabled=1)]))

    def enter(self, status=200, **params):
        request = dict(eid=1, content='复核个人记录本\n晨间自测：12.5 U', measured_at=day(-3)+'T07:45',
                       occurred=day(-1), basis='电话核对', confirmed=True, request_id='a')
        return self.doctor('course-note', {**request, **params}, status)

    def checklist(self):
        with closing(connect(self.path)) as c:
            return knowledge.facts(c, Scope(c, DOCTOR).enrollment(1))

    def model(self, q):
        with closing(connect(self.path)) as c:
            return j(evidence.prepare(Scope(c, DOCTOR), 1, q, [])[0])

    def read(self):
        return self.doctor('overview?eid=1')['course']

    def self_report(self, time, value='10'):
        task = self.create(kind='monitor', fields=self.doctor('monitor-fields?eid=1'), title='自报' + time)
        self.write(task, dict(readings=[dict(key='am', observed=time, value=value)]))

    def test_measurement_precedes_later_patient_submission_and_preserves_both_versions(self):
        server, _ = start_model(self)
        self.assertNotIn('reading', self.checklist())
        first = self.enter()
        self.assertEqual(self.enter(), first)
        self.assertIn('reading', self.checklist())
        self.self_report(day(-2)+'T07:45')
        before = self.read()
        self.assertEqual(len(before['readings']), 2)
        diff = before['changes'][0]
        self.assertEqual(diff['previous']['value'], '12.5')
        self.assertEqual(diff['previous']['document'], first['id'])
        self.assertEqual(diff['current']['category'], '患者自述')
        self.assertEqual(diff['previous']['observed'], day(-3)+' 07:45:00')
        self.assertEqual(diff['previous']['category'], '医生确认')
        self.enter(409, content='晨间自测：19 U')
        second = self.enter(previous=first['id'], request_id='b', content='晨间自测：12.3 U')
        self.enter(409, previous=first['id'], request_id='outdated')
        self.assertEqual(len(self.read()['readings']), 2)
        draft = self.generate()
        verified = draft['facts']['监测序列'][1]
        self.assertEqual((verified['记录'], verified['版本'], verified['来源档案']), ('12.3', 2, second['id']))
        self.assertEqual(verified['依据'], '电话核对')
        self.assertIn('12.3', j(server.requests))
        self.assertNotIn('12.5', j(server.requests))
        self.assertNotIn('12.5', self.model('已登记的指标'))
        history = [x for x in self.doctor('person?id=1')['timeline'] if x['kind'] == '监测记录']
        self.assertEqual(len(history), 3)
        self.assertIn('12.5', j(history))
        self.assertEqual(self.doctor('reextract', dict(eid=1))['added'], 0)
        self.assertNotIn('12.3', j(self.consult('chat', content='我的提交状态')))

    def test_unknown_time_and_outdated_confirmation_stay_out_of_comparison(self):
        old = self.enter(measured_at='')
        self.assertEqual(self.read()['readings'], [])
        self.assertNotIn('reading', self.checklist())
        facts = self.model('已登记的指标')
        self.assertIn('测量时间未记录', facts)
        self.assertIn('12.5', facts)
        self.assertNotIn('个人记录本', facts)
        current = self.enter(request_id='b', previous=old['id'])
        self.assertIn('reading', self.checklist())
        self.enter(request_id='c', previous=current['id'], measured_at='', content='记录有误，撤回数值。')
        self.assertNotIn('reading', self.checklist())
        self.assertNotIn('12.5', self.model('已登记的指标'))
        self.assertEqual(self.read()['readings'], [])

    def test_time_without_unambiguous_and_valid_measurement_fails_as_one_write(self):
        for extra in [dict(measured_at=day(-2)), dict(measured_at=day(1)+'T00:00'), dict(content='晨间自测：12'),
                      dict(content='晨间自测：12 U\n晨间自测：20 U'), dict(content='晨间自测：12 m')]:
            self.enter(400, **extra)
        self.assertFalse(self.read()['notes'])
        self.assertEqual(self.sql('SELECT count(*) FROM observation'), 0)
        self.enter()
        self.metrics('m')
        self.self_report(day(-2)+'T07:45')
        self.assertEqual({x['unit'] for x in self.read()['changes']}, {'m', 'U'})
        self.assertFalse(any(x['previous'] for x in self.read()['changes']))

    def test_conflict_and_partial_date_do_not_invent_a_sequence(self):
        self.enter()
        self.self_report(day(-3)+'T07:45')
        self.assertFalse(self.read()['changes'])
        self.assertIn('同一时点', j(self.read()['missing']))
        self.self_report(day(-3))
        self.assertFalse(self.read()['changes'])
        self.assertIn('时间精度', j(self.read()['missing']))

    def test_receipt_filter_does_not_send_another_measurement(self):
        self.consult('handoff', question='请核对读数', confirmed=True)
        self.consult('handoff', question='下一次带什么', confirmed=True)
        self.enter(todo=1)
        self.assertEqual(self.read()['readings'][0]['todo'], 1)
        self.assertIn('12.5', self.model('请核对回执 1 的监测指标'))
        self.assertNotIn('12.5', self.model('请核对回执 2 的监测指标'))
