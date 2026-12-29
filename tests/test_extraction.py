"""患者转交原话 → 待核对候选 → 医生核实。未核实与弃用均不参与正式指标。"""
from unittest.mock import patch

import model
from catalog import j
from core import day
from test_m2_m3 import BoundCase, PDF


class Extraction(BoundCase):
    def setUp(self):
        super().setUp()
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[
            dict(key='G', label='晨起血糖', type='number', unit='mmol/L', enabled=1, position=1),
            dict(key='P', label='时段', type='enum', options='早，晚', enabled=1, position=2)]))
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', question='小桥，晨起血糖 6.9 mmol/L，时段为早。', files=[fid], confirmed=True)
        self.d = dict(eid=1, todo=1, confirmed=True, request_id='qa')
        self.correct = dict(key='G', value='6.9', quote='晨起血糖 6.9 mmol/L')

    def test_unverified_rejected_and_edited(self):
        candidates = [self.correct, self.correct.copy(),
            dict(key='G', value='6', quote='晨起血糖 6'), dict(key='G', value='8', quote='晨起血糖 8 mmol/L'),
            dict(key='G', value='6.9', quote='晨起血糖 6.9 mg/dL'), dict(key='P', value='晚', quote='时段为早'),
            dict(key='P', value='早', quote='时段为早'), 'extra', {'key': 'invalid'}]
        with patch.object(model, 'complete', return_value=(j(candidates), {})) as engine:
            result = self.doctor('extract-readings', self.d)
            self.assertEqual(result, self.doctor('extract-readings', self.d))
            self.assertEqual(engine.call_count, 1)
            actual = j(engine.call_args.args[0])
            for f in ['小桥', PDF['name'], 'RAW-PRIVATE']:
                self.assertNotIn(f, actual)
        self.assertEqual(len(result['candidates']), 2)
        self.assertEqual(self.sql('SELECT count(*) FROM reading'), 0)
        self.assertEqual(self.doctor('overview?eid=1')['course']['changes'], [])
        self.assertIn('AI 提取待核对', j(self.doctor('person?id=1')))
        other, _ = self.patient('小宁')
        self.doctor('extract-readings', dict(self.d, eid=other), 404)
        read = dict(self.d, id=1, decision='已核实', value='6.8', basis='与记录本核对')
        self.doctor('candidate-review', dict(read, eid=other), 404)
        self.doctor('candidate-review', read, 400)
        self.doctor('candidate-review', dict(read, observed=day(1)), 400)
        self.doctor('candidate-review', dict(read, observed=day(-1), basis=''), 400)
        entry = dict(read, observed=day(-1) + 'T08:00')
        saved = self.doctor('candidate-review', entry)
        self.assertEqual(self.doctor('candidate-review', entry), saved)
        self.doctor('candidate-review', dict(entry, request_id='repeat'), 409)
        self.doctor('candidate-review', dict(self.d, id=2, decision='未采用', request_id='skip'))
        data = self.doctor('overview?eid=1')
        self.assertEqual(len(data['course']['readings']), 1)
        row = data['course']['readings'][0]
        self.assertEqual((row['todo'], row['value'], row['category']), (1, '6.8', '医生确认'))
        self.assertEqual(data['documents'][0]['content'], self.correct['quote'])
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)
        self.assertNotIn('6.8', j(self.session(self.cookie)))
        self.assertNotIn('6.9', j(self.session(self.cookie)))

    def test_cloud_or_unavailable_uses_explicit_rules_not_ai(self):
        self.server.deployment_mode = 'cloud'
        with patch.object(model, 'complete', side_effect=AssertionError):
            result = self.doctor('extract-readings', self.d)
        self.assertEqual({r['method'] for r in result['candidates']}, {'按原话匹配'})
        self.assertEqual(self.sql('SELECT count(*) FROM reading'), 0)
        self.assertNotIn('AI 提取', j(self.doctor('person?id=1')))
        self.doctor('end', dict(eid=1, state='已完成'))
        self.doctor('extract-readings', dict(self.d, request_id='again'), 409)
        self.doctor('candidate-review', dict(self.d, id=1, decision='未采用'), 409)
