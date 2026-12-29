"""E、V26。停止派发、清空咨询后，在同一合法关系和原工作库中重新启动。"""
import json
import threading

import app
from catalog import j
from core import day
from test_drafts import DraftCase
from test_gateway import start_model
from test_knowledge import note


class Continuity(DraftCase):
    def prepare_monitor(self):
        metric = dict(key='am', label='晨间自测', unit='mmol/L', type='number', position=1, enabled=1)
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[metric]))
        config = self.doctor('monitor-fields?eid=1')
        original = self.create(kind='monitor', title='居家监测', fields=config)
        self.write(original, dict(readings=[
            dict(key='am', observed=day(-3)+'T07:42', value='', missing='当天未带仪器'),
            dict(key='am', observed=day(-2)+'T07:52', value='6.1'),
            dict(key='am', observed=day(-1)+'T07:38', value='5.9')]))
        current = self.doctor('overview?eid=1')['course']['readings'][0]
        self.doctor('reading-review', dict(eid=1, id=current['id'], value='5.8', basis='医生电话核对',
                                          confirmed=True, request_id='check'))
        self.doctor('course-note', dict(eid=1, content='上次已核对仪器记录', request_id='note', confirmed=True))
        self.act('internal_note', content='内部专用本次备注')
        self.act('public_reply', content='上次提交的记录已经收到。', visible_to_patient=True)
        self.act('schedule_next', content='回顾缺测说明', due=day(5))
        self.act('contact_log', method='微信已回复')
        self.act('complete')
        self.approved = '请保留各次记录，未测时可以注明原因。'
        self.doctor('knowledge-save', note(keywords='晨间自测、居家监测、监测记录、怎么补', title='监测日记的缺项',
                    body='先按时刻对照同一单位的两个读数，再核对缺项。', patient_body=self.approved,
                    approved=True, patient_source='门诊记录说明', patient_title='监测记录', when='missing'))
        self.doctor('knowledge-save', note(kind='preference', title='列出变化再列缺项', keywords='',
                    body='核对时写明谁提供了读数。', request_id='pref'))

    def restart(self):
        old = self.server
        old.shutdown()
        old.server_close()
        # 使用相同端口，因此旧的同设备 Cookie 仍按服务端保存的有效期和绑定检查。
        self.server = app.make_server(self.path, old.server_port)
        w = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        w.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(w.join, 3)
        self.addCleanup(self.server.shutdown)

    def test_v26_still_useful_after_clearing_no_reissue_and_restart(self):
        self.prepare_monitor()
        mock, _ = start_model(self)
        def answer(req):
            payload = json.loads(req['messages'][-1]['content'])
            if '业务事实' not in payload:
                return '{"引用":[1]}'
            change = payload['业务事实']['上次以来的变化'][0]
            previous, current = change['previous'], change['current']
            summary = (change['label'] + ' · ' + previous['value'] + ' 至 ' + current['value'] + ' ' + change['unit']
                       + ' · ' + current['category'] + '，' + payload['业务事实']['待补充与待核实'][0]['text'])
            return j(dict(summary=summary, reply=payload['患者可读说明'][0]['正文'], plan='回顾记录和缺测情况。'))
        mock.generate = answer
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
        self.assertEqual(self.sql("SELECT count(*) FROM todo WHERE resolved_at IS NULL"), 0)
        self.assertIn(self.approved, self.consult('chat', content='居家监测怎么补？本轮专用问法')['answer'])
        self.assertTrue(self.server.rounds)
        self.consult('exit')
        self.assertFalse(self.server.rounds)
        self.restart()
        self.assertFalse(self.server.rounds)
        mock.requests.clear()
        # 无新任务、无新患者输入，个案仍能形成有来源的回顾，医生可以就此提出新问题。
        d = self.generate(todo=None, question='不用重新发任务，核对最近的晨间自测变化和未测原因')
        self.assertEqual(d['mode'], 'private')
        self.assertIn('6.1 至 5.8 mmol/L', d['summary'])
        self.assertIn('当天未带仪器', d['summary'])
        self.assertEqual(d['reply'], self.approved)
        self.assertEqual({x['category'] for x in d['knowledge']}, {'preference', 'experience'})
        self.assertEqual(d['facts']['患者待提交数'], 0)
        self.assertEqual(d['facts']['医生待处理数'], 0)
        request = j(mock.requests[0]['messages'])
        for value in ['上次已核对仪器记录', '回顾缺测说明', '先按时刻对照', '核对时写明谁', '未测',
                      '上次提交的记录已经收到', '医生电话核对', '6.1', '5.8', day(-1), day(-2)]:
            self.assertIn(value, request)
        for secret in ['本轮专用问法', '内部专用本次备注', '5.9', '小桥']:
            self.assertNotIn(secret, request)
        self.assertTrue(self.session(self.cookie)['plans'])
        for word in ('计划', '安排'):
            self.assertIn('回顾缺测说明', self.consult('chat', round='after', content='我的随访' + word)['answer'])
        self.assertIn('上次提交的记录已经收到', self.consult('chat', round='after', content='医生怎么回复的')['answer'])
        result = self.consult('chat', round='after', content='我的监测记录怎么补？')
        self.assertEqual(result['answer'], self.approved)
        self.assertEqual(result['sources'][0]['source'], '门诊记录说明')
        self.assertEqual(len(mock.requests), 2)
        patient_request = j(mock.requests[1])
        for forbidden in ['本轮专用问法', '内部专用本次备注', '先按时刻对照', '核对时写明谁',
                          '医生电话核对', '上次已核对仪器记录', '小桥', '5.8']:
            self.assertNotIn(forbidden, patient_request)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)

    def test_no_model_record_based_review_preserves_gaps_and_source(self):
        self.prepare_monitor()
        result = self.generate(todo=None, question='回顾居家监测')
        self.assertEqual(result['mode'], 'records')
        for text in ('6.1', '5.8', 'mmol/L', '医生确认', '当天未带仪器', '上次已核对仪器记录', '回顾缺测说明'):
            self.assertIn(text, result['summary'])
        self.assertIn('核对时写明谁', j(result['knowledge']))
        self.assertNotIn('核对时写明谁', result['reply'])
        self.assertEqual(self.consult('chat', content='监测记录怎么补？')['answer'], self.approved)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
