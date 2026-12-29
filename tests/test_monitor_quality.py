"""长期监测数据质量。保留原件，不将缺测或重复时点算作数值变化。"""
from catalog import j
from core import day
from test_drafts import DraftCase


class MonitorQuality(DraftCase):
    def setUp(self):
        super().setUp()
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[
            dict(key='am', label='晨间自测', unit='U', type='number', position=1, enabled=1)]))
        self.fields = self.doctor('monitor-fields?eid=1')

    def submit_readings(self, title, rows):
        task = self.create(kind='monitor', fields=self.fields, title=title)
        self.write(task, dict(readings=[dict(key='am', observed=day(ago)+'T07:45',
                             value=value, missing='' if value else '未带仪器') for ago, value in rows]))

    def read(self):
        return self.doctor('overview?eid=1')['course']

    def test_doctor_can_verify_missing_without_filling_a_number_and_later_correct_it(self):
        self.submit_readings('第一次', [(-2, '11'), (-1, '')])
        before = self.read()
        previous = before['readings'][0]
        self.assertIsNone(previous['value'])
        self.assertIn('未带仪器', j(before['missing']))
        review = dict(id=previous['id'], eid=1, basis='医生已电话核对', missing='外出未带仪器',
                      confirmed=True, request_id='missing')
        for extra in [dict(value='0'), dict(basis=''), dict(missing='')]:
            self.doctor('reading-review', {**review, **extra}, 400)
        saved = self.doctor('reading-review', review)
        self.assertEqual(self.doctor('reading-review', review), saved)
        after = self.read()
        self.assertIsNone(after['changes'][0]['current']['value'])
        self.assertEqual(after['changes'][0]['current']['missing'], '外出未带仪器')
        self.assertEqual(after['changes'][0]['current']['category'], '医生确认')
        self.assertEqual(after['missing'], [])
        draft = self.generate()
        self.assertIn('外出未带仪器', j(draft['facts']['监测序列']))
        self.assertNotIn('请补充', draft['reply'])
        self.assertEqual(draft['facts']['待补充与待核实'], [])
        self.doctor('reading-review', dict(id=saved['id'], eid=1, value='12', basis='补交记录后再次核对',
                                          confirmed=True, request_id='later'))
        self.assertEqual(self.read()['changes'][0]['current']['value'], '12')
        self.assertEqual(self.sql('SELECT count(*) FROM reading'), 4)
        timeline = j(self.doctor('person?id=1')['timeline'])
        self.assertIn('外出未带仪器', timeline)
        self.assertIn('医生已电话核对', timeline)
        self.assertIn('补交记录后再次核对', timeline)

    def test_two_submissions_for_one_instant_do_not_imply_a_change(self):
        self.submit_readings('居家记录', [(-3, '11'), (-2, '10')])
        self.submit_readings('再次填报', [(-2, '10.0')])
        data = self.read()
        self.assertEqual(len(data['readings']), 3)
        self.assertEqual(data['changes'][0]['previous']['value'], '11')
        self.assertFalse(data['missing'])
        self.submit_readings('另一份', [(-2, '12')])
        current = self.read()
        self.assertIn('同一时点', j(current['missing']))
        self.assertEqual(current['changes'], [])
        draft = self.generate(todo=3)
        self.assertIn('同一时点', draft['summary'])
        self.assertNotIn('→', draft['summary'])
        self.doctor('reading-review', dict(id=current['readings'][0]['id'], eid=1, value='12',
            observed=day(-1)+'T07:45', basis='核对后是次日', confirmed=True, request_id='check'))
        corrected = self.read()
        self.assertFalse(corrected['missing'])
        self.assertEqual(corrected['changes'][0]['current']['value'], '12')
        self.assertEqual(corrected['changes'][0]['previous']['observed'][:10], day(-2))
