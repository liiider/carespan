"""C、V24。所有患者、改稿和经验均为虚构。"""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import model
from catalog import j
from core import day
from test_drafts import DraftCase, generated
from test_gateway import start_model
from test_knowledge import ASK, PUBLIC
from test_m2_m3 import PDF

RULE = '先列已收到的材料，再列还缺的材料。'


class ReuseCase(DraftCase):
    def setUp(self):
        super().setUp()
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', question='复查要带哪些材料？原件封套有紫色贴纸。', confirmed=True, files=[fid])
        self.act('schedule_next', due=day(3), content='西楼三层蓝色窗口等候')
        self.form = dict(kind='experience', title='复查清单核对顺序', body=RULE,
                         applies='有复查原件时核对清单', when='report', exceptions='异地另行确认',
                         exclude='异地、院外', keywords='复查材料、带哪些、清单', limits='不确定个人预约')
        with patch.object(model, 'complete', return_value=generated()):
            self.draft = self.generate()
        self.edited = self.change(self.draft, reply=RULE + '小桥请带本次.pdf。原件封套有紫色贴纸。' +
                                  day(3) + ' 到西楼三层蓝色窗口等候。电话 13000000001。')

    def preview(self, status=200, **data):
        params = dict(draft=self.edited['id'], eid=1, version=self.edited['version'], action='experience')
        return self.doctor('reuse-preview', {**params, **data}, status)

    def save(self, status=200, **data):
        params = dict(draft=self.edited['id'], eid=1, version=self.edited['version'], action='experience',
                      confirmed=True, reviewed=True, request_id='reuse', fields=self.form)
        return self.doctor('reuse-save', {**params, **data}, status)


class Reuse(ReuseCase):
    def test_v24_same_change_default_only_this_case(self):
        self.assertEqual(self.doctor('knowledge')['items'], [])
        self.preview(409, version=1)
        candidate = self.preview()
        self.assertEqual(candidate['body'], RULE)
        self.assertGreaterEqual(candidate['removed'], 3)
        self.assertNotIn('紫色贴纸', j(candidate))
        self.assertEqual(self.doctor('knowledge')['items'], [])
        self.save(400, reviewed=False)
        self.save(400, confirmed=False)
        for k, value in [('body','小桥'),('title','本次.pdf'),('keywords','蓝色窗口等候'),
                         ('applies','原件封套有紫色贴纸'),('limits','星期二上午到三楼'),
                         ('exceptions','已知住址'),('patient_body','请到西楼三层蓝色窗口等候')]:
            with self.subTest(key=k):
                self.save(400, fields={**self.form, **PUBLIC, k: value})
        with ThreadPoolExecutor(3) as pool:
            saved = list(pool.map(lambda _: self.save(), range(3)))
        self.assertEqual([x['version'] for x in saved], [1,1,1])
        self.assertFalse(self.doctor('knowledge')['items'][0]['approved'])
        self.assertEqual(self.sql('SELECT count(*) FROM reuse_event'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 1)
        source = self.doctor('draft-detail?id=1&eid=1')
        self.assertEqual(source['reused'][0]['item'], 1)
        self.assertFalse(source['stale'])
        self.assertEqual(self.doctor('knowledge-detail?id=1')['origins'],
                         [dict(version=1, draft=1, edit=2, eid=1)])
        self.act_on(self.edited, 'reply', visible_to_patient=False)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 2)
        for forbidden in ['小桥','紫色贴纸','蓝色窗口','本次.pdf',day(3)]:
            self.assertNotIn(forbidden, j(self.doctor('knowledge-detail?id=1')['versions']))

    def test_reply_and_preference_uses_do_not_publish_and_track_revisions(self):
        template = dict(self.form, kind='reply')
        self.assertEqual(self.preview(action='reply')['kind'], 'reply')
        self.save(action='reply', fields=template)
        self.save(409, action='reply', fields=template, request_id='duplicate')
        self.save(400, action='preference', fields=template, request_id='mismatch')
        pref = dict(self.form, kind='preference', body='短句分行，先核对再询问。', keywords='', when='all')
        self.save(400, action='preference', fields={**pref, **PUBLIC}, request_id='private')
        self.save(action='preference', fields=pref, request_id='preference')
        self.assertNotIn(RULE, j(self.consult('chat', content=ASK)))
        self.assertNotIn(pref['body'], j(self.consult('chat', content=ASK)))
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 1)
        second = self.generate(request_id='next')
        self.assertIn(pref['body'], j(second['knowledge']))
        edited = self.change(second, reply='先列已有材料。', request_id='next-edit')
        self.act_on(edited, 'reply')
        detail = self.doctor('knowledge-detail?id=1')
        self.assertEqual(detail['usage'], [dict(version=1, drafts=1, applied=1, revised=1)])
        params = dict(action='preference', draft=second['id'], version=2, item=2, revision=1)
        self.assertEqual(self.preview(**params)['previous']['body'], pref['body'])
        self.save(fields=dict(pref, body='先列已有材料。'), **params, request_id='pref2')
        self.assertEqual(self.doctor('knowledge-detail?id=2')['active'], 2)
        self.assertTrue(self.doctor('draft-detail?id=2&eid=1')['stale'])

    def test_v24_apply_exceptions_update_and_stop_in_second_case(self):
        self.save()
        other, cookie = self.patient('小宁')
        question = '想请教这回要带哪些资料？'
        def submit(content, with_file=False):
            files = []
            data = dict(eid=other, round='separate')
            if with_file:
                files.append(self.call('/api/consult/upload', dict(data, **PDF), cookie)[0]['id'])
            self.call('/api/consult/handoff', dict(data, confirmed=True, question=content, files=files), cookie)
            return self.sql('SELECT max(id) FROM todo')
        def generate(todo, req):
            draft = self.generate(eid=other, todo=todo, request_id=req)
            raw = j(service.requests[-1])
            self.assertEqual(draft['mode'], 'private')
            for secret in ['小桥', '蓝色窗口', '紫色贴纸', '本次.pdf', 'RAW-PRIVATE', '13000000001']:
                self.assertNotIn(secret, raw)
            return raw, draft
        service, _ = start_model(self)
        service.generate = lambda _: generated()[0]
        missing, _ = generate(submit(question), 'missing')
        self.assertNotIn(RULE, missing)
        eligible = submit(question + '已附第二份材料。', True)
        valid, d = generate(eligible, 'valid')
        self.assertIn(RULE, valid)
        self.assertIn('已附第二份材料', valid)
        self.assertEqual(d['knowledge'][0]['version'], 1)
        self.assertNotIn(RULE, j(self.call('/api/consult/chat', dict(eid=other, content=ASK), cookie)[0]))
        excluded, skipped = generate(submit('异地' + question), 'exception')
        self.assertNotIn(RULE, excluded)
        self.assertIn('例外', j(skipped['skipped']))
        self.change(d, status=409, request_id='old', reply='发生补交后不得直接使用旧稿')
        _, d = generate(eligible, 'latest')
        edited = self.change(d, request_id='revise', reply='先核对缺少的清单，再确认原件。')
        updated = dict(action='update', item=1, revision=1, eid=other, draft=edited['id'], version=edited['version'])
        self.preview(**updated)
        form = dict(self.form, body=edited['reply'], **PUBLIC)
        self.save(**updated, fields=form, request_id='new')
        self.save(409, **updated, fields=form, request_id='stale')
        newer, _ = generate(eligible, 'after')
        self.assertNotIn(RULE, newer)
        self.assertIn(form['body'], newer)
        self.assertIn(PUBLIC['patient_body'], j(self.call('/api/consult/chat', dict(eid=other, content=ASK), cookie)[0]))
        compound = '准备材料要带哪些？这份我已经交过了。'
        self.assertEqual(self.call('/api/consult/chat', dict(eid=other, content=compound), cookie)[0]['answer'],
                         PUBLIC['patient_body'])
        self.doctor('knowledge-disable', dict(id=1, revision=2, request_id='disable', confirmed=True, reason='核对'))
        self.assertNotIn(form['body'], generate(eligible, 'disabled')[0])
        self.assertIn(RULE, j(self.doctor(f"draft-detail?eid={other}&id={d['id']}")['knowledge']))
