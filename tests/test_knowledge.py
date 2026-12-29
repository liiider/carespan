"""K10–13。线上入口用短期绑定，所有内容和问题均为虚构。"""
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

import evidence
import model
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_m2_m3 import BoundCase, PDF


def note(**changes):
    source = dict(kind='experience', title='复查时的核对顺序', body='先检查材料再回顾标记，医生专用甲。',
                  keywords='复查材料、准备材料、带哪些、要带什么', applies='复查前核对一般材料',
                  exceptions='院外复查另行确认', exclude='院外、异地', limits='不推断个人安排',
                  source='个人复盘', confirmed=True, request_id='create', review=True)
    return {**source, **changes}


PUBLIC = dict(approved=True, patient_title='复查材料说明', patient_body='可按清单核对已有材料。', patient_source='门诊说明')
ASK = '复查要带哪些材料？'


class Knowledge(BoundCase):
    def evidence(self, question=ASK, patient=False, history=(), eid=1):
        with closing(connect(self.path)) as c:
            actor = Scope(c, None, 1) if patient else Scope(c, DOCTOR)
            messages, refs = evidence.prepare(actor, eid, question, history)
            return j(messages), refs

    def test_v25_assignment_is_not_a_permanent_grant(self):
        data = dict(kind='article', title='复查材料说明', body='派发原文旧标记', category='QA', publish=True)
        initial = self.doctor('asset-save', data)
        item = self.create(kind='article', ref=initial['ref'], ver=1)
        q = '《复查材料说明》这篇文章写了什么'
        self.assertIn(data['body'], j(self.check_link(item)))
        self.assertNotIn(data['body'], self.evidence(q, True)[0])
        req = note(origin={'ref': initial['ref'], 'version': 1, 'page': 1}, kind='article',
                   keywords='复查材料', **PUBLIC)
        saved = self.doctor('knowledge-save', req)
        self.assertIn(PUBLIC['patient_body'], self.evidence(q, True)[0])
        self.doctor('asset-save', dict(data, ref=initial['ref'], current=1, body='新说明未批准'))
        self.assertIn(data['body'], j(self.check_link(item)))
        messages = self.evidence(q, True, [{'who': 'assistant', 'content': PUBLIC['patient_body']}])[0]
        for secret in [PUBLIC['patient_body'], '新说明未批准', data['body']]:
            self.assertNotIn(secret, messages)
        detail = self.doctor('knowledge-detail?id=1')
        self.assertIsNone(detail['active'])
        self.assertEqual(detail['versions'][0]['origin']['excerpt'], data['body'])
        stale = dict(req, id=saved['id'], revision=saved['revision'], request_id='old')
        self.doctor('knowledge-save', stale, 409)
        self.doctor('knowledge-save', dict(stale, revision=detail['revision']), 409)

    def test_review_revision_disable_and_conflict(self):
        req = note(review=False)
        with ThreadPoolExecutor(4) as pool:
            result = list(pool.map(lambda _: self.doctor('knowledge-save', req), range(4)))
        self.assertEqual([r['version'] for r in result], [1]*4)
        self.assertNotIn(req['body'], self.evidence()[0])
        self.doctor('knowledge-save', dict(req, body='不同内容'), 409)
        saved = self.doctor('knowledge-save', note(id=1, revision=1, request_id='review', **PUBLIC))
        self.assertEqual(saved['version'], 2)
        self.assertIn(req['body'], self.evidence()[0])
        messages, refs = self.evidence(patient=True)
        for secret in (req['body'], req['source'], req['title'], req['exceptions'], req['limits']):
            self.assertNotIn(secret, j([messages, refs]))
        self.assertIn(PUBLIC['patient_body'], messages)
        self.assertEqual(refs[0]['version'], 2)
        self.assertNotIn(req['body'], self.evidence('在院外复查要带哪些材料？')[0])
        self.assertNotIn(PUBLIC['patient_body'], self.evidence('异地复查材料', True)[0])
        self.assertNotIn(req['body'], self.evidence('询问完全无关的记录')[0])
        self.doctor('knowledge-save', note(id=1, revision=1, request_id='stale'), 409)
        self.doctor('knowledge-save', note(id=1, revision=2, request_id='draft', review=False, body='待核对的下一版'))
        self.assertIn(PUBLIC['patient_body'], self.evidence(patient=True)[0])
        self.doctor('knowledge-disable', dict(id=1, revision=3, request_id='end', confirmed=True, reason='重新核对'))
        self.assertNotIn(req['body'], self.evidence()[0])
        self.assertNotIn(PUBLIC['patient_body'], self.evidence(patient=True)[0])
        detail = self.doctor('knowledge-detail?id=1')
        self.assertEqual([x['version'] for x in detail['versions']], [3, 2, 1])
        self.assertEqual(detail['versions'][1]['reviewer'], '张医生')
        self.assertEqual(detail['actions'][0]['reason'], '重新核对')
        self.assertEqual(self.sql("SELECT count(*) FROM chunks WHERE kind='personal'"), 0)

    def test_patient_public_excerpts_only_and_mid_generation_revocation(self):
        self.doctor('knowledge-save', note(**PUBLIC))
        question = '下次复查需要带哪些报告？'
        with patch.object(model, 'complete', return_value=('{"引用":[1],"追加":"模型擅加"}', {})) as engine:
            result = self.consult('chat', content=question)
            prompt = j(engine.call_args.args[0])
            self.assertIn(PUBLIC['patient_body'], prompt)
            self.assertEqual(PUBLIC['patient_body'], result['answer'])
            self.assertEqual(PUBLIC['patient_source'], result['sources'][0]['source'])
            for secret in ['模型擅加', '医生专用甲', '个人复盘', '院外复查']:
                self.assertNotIn(secret, j(result))
                if secret != '模型擅加':
                    self.assertNotIn(secret, prompt)
            def stop(*args, **kwargs):
                self.doctor('knowledge-disable', dict(id=1, revision=1, request_id='end', confirmed=True, reason='撤回'))
                return '{"引用":[1]}', {}
            engine.side_effect = stop
            self.consult('chat', 409, content=question)
            self.assertNotIn(PUBLIC['patient_body'], j(self.consult('chat', content=question)))
            self.assertEqual(engine.call_count, 2)
        self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM document'), 0)

    def test_kind_access_conditions_and_expiry(self):
        for n, change in enumerate([dict(body='给小桥自己的安排'), dict(when='report', unless='report'),
                                     dict(expires=day(-1)), dict(kind='preference', **PUBLIC),
                                     dict(source='特例 13000000004'), dict(title='复查时携带原件.pdf'),
                                     dict(approved=True), dict(exclude=''), dict(program='unknown'),
                                     dict(review='yes'), dict(keywords=''), dict(kind='unknown'), dict(origin='wrong')]):
            with self.subTest(change=change):
                self.doctor('knowledge-save', note(request_id=str(n), **change), 400)
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_item'), 0)
        self.doctor('knowledge-save', note(when='report', unless='plan', program=self.plan['ref'],
                                           expires=day(), **PUBLIC))
        self.assertNotIn('医生专用甲', self.evidence()[0])
        self.assertNotIn('医生专用甲', self.evidence(eid=None)[0])
        file = self.consult('upload', **PDF)['id']
        self.consult('handoff', question='几份', files=[file], confirmed=True)
        self.assertIn('医生专用甲', self.evidence()[0])
        self.assertIn(PUBLIC['patient_body'], self.evidence(patient=True)[0])
        other, _ = self.patient('小宁')
        self.assertNotIn('医生专用甲', self.evidence(eid=other)[0])
        self.act('schedule_next', due=day(4), content='再核对一下')
        self.assertNotIn('医生专用甲', self.evidence()[0])
        self.sql("UPDATE followup_plan SET state='已取消'")
        with patch('knowledge.day', return_value=day(1)):
            self.assertNotIn('医生专用甲', self.evidence()[0])
            self.assertNotIn(PUBLIC['patient_body'], self.evidence(patient=True)[0])
            self.assertTrue(self.doctor('knowledge')['items'][0]['expired'])

    def test_conflict_requires_review_and_does_not_leak_reasons(self):
        self.doctor('knowledge-save', note(group='清单', **PUBLIC))
        self.doctor('knowledge-save', note(body='改用另一份材料。', group='清单', request_id='second',
                                          **dict(PUBLIC, patient_body='另一种说明')))
        doctor, refs = self.evidence()
        self.assertEqual(len(refs), 2)
        for word in ['同一主题', '改用另一份材料', '医生专用甲']:
            self.assertIn(word, doctor)
        with patch.object(model, 'complete', side_effect=AssertionError):
            result = self.consult('chat', content=ASK)
            self.assertIn('不一致', result['answer'])
            self.assertNotIn(PUBLIC['patient_body'], j(result))
        preview = self.doctor('knowledge-preview', dict(question=ASK, audience='patient', eid=1))
        self.assertEqual(preview, {'refs': [], 'skipped': [], 'conflict': True})

    def test_capture_literature_and_stop_on_reparse(self):
        data = dict(name='说明.txt', data=base64.b64encode('模拟课件核对原文'.encode()).decode())
        ref = self.doctor('asset-upload', data)['ref']
        for page in [0, 2]:
            self.doctor('knowledge-save', note(origin=dict(ref=ref, page=page, version=1)), 400)
        self.doctor('knowledge-save', note(kind='slides', origin=dict(ref=ref, version=1)))
        meta = self.doctor('knowledge-detail?id=1')['versions'][0]
        self.assertEqual(meta['origin']['excerpt'], '模拟课件核对原文')
        self.assertIn('第 1 页区', self.evidence()[0])
        self.doctor('asset-state', dict(ref=ref, action='delete'), 409)
        self.doctor('asset-state', dict(ref=ref, action='retry'))
        self.assertIsNone(self.doctor('knowledge-detail?id=1')['active'])
        self.assertNotIn('医生专用甲', self.evidence()[0])

    def test_trace_new_questions_do_not_replay_past_recommendations(self):
        self.doctor('knowledge-save', note())
        thread = self.doctor('thread-create', {'eid': self.eid})
        prompt = dict(**thread, content=ASK)
        def answer(messages, emit, cfg):
            reply = '答复包含旧的观点' if '医生专用甲' in j(messages) else '新观点'
            emit(reply)
            return reply, {'end': 'stop', 'model': '测试模型'}
        with patch.object(model, 'complete', side_effect=answer) as engine:
            response = self.doctor('chat', dict(prompt, request='one'))
            self.assertIn('答复包含旧的观点', response)
            self.assertIn('本人已审核的适用版本', response)
            self.doctor('knowledge-save', note(id=1, revision=1, body='医生专用乙', request_id='edit'))
            self.doctor('chat', dict(prompt, request='two'))
            current = j(engine.call_args.args[0])
            self.assertIn('医生专用乙', current)
            self.assertNotIn('医生专用甲', current)
            self.assertNotIn('答复包含旧的观点', current)
        replies = [m for m in self.doctor('thread?id=1')['messages'] if m['who'] == 'assistant']
        self.assertEqual([m['context']['sources'][0]['version'] for m in replies], [1, 2])
        self.assertEqual(replies[0]['content'], '答复包含旧的观点')

    def test_workspace_and_patient_are_not_doctor(self):
        self.doctor('knowledge-save', note())
        server, cookie = self.start('qa-other')
        self.assertEqual(self.call('/api/doctor/knowledge', cookie=cookie, server=server)[0]['items'], [])
        self.call('/api/doctor/knowledge-detail?id=1', cookie=cookie, status=404, server=server)
        self.call('/api/doctor/knowledge', cookie=self.cookie, status=401)
        self.call('/api/consult/knowledge', cookie=self.cookie, status=404)
        self.call('/api/consult/knowledge-save', note(), self.cookie, status=404)
