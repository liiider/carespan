"""V38。个案库中的修订必须先剔除个人内容，确认动作才能创建通用版本。"""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import model
from catalog import j
from core import day
from test_gateway import start_model
from test_drafts import generated
from test_reuse import ReuseCase, RULE

SECRET = ('小桥','贴纸','蓝色窗口','本次.pdf','13000000001')
GOOD = j({'标题':'复查材料清单','类别':'工作偏好','适用':'核对复查材料时'})


class Memory(ReuseCase):
    def args(self, edit=None):
        d = edit or self.edited
        return dict(eid=d['eid'], draft=d['id'], version=d['version'])

    def suggest(self, edit=None, status=200):
        return self.doctor('memory-suggest', self.args(edit), status)

    def accept(self, card, status=200, **changes):
        body = {**self.args(), 'confirmed':True,'request_id':'remember-1','reviewed':True,
                'action':'adopt','fields':card['fields']}
        return self.doctor('memory-save', dict(body, **changes), status)

    def safe(self, data):
        for value in (*SECRET,day(3)):
            self.assertNotIn(value, j(data))

    def test_personal_details_removed_before_organizing_no_side_effect_and_explicit_review(self):
        service, cfg = start_model(self)
        service.generate = lambda _: GOOD
        card = self.suggest()
        self.assertEqual(card['mode'],'AI 整理')
        self.assertEqual(card['fields']['body'], RULE)
        self.assertEqual(card['fields']['kind'],'preference')
        self.assertIn(RULE, j(service.requests))
        self.safe(service.requests)
        self.safe(card)
        self.assertEqual(self.doctor('knowledge')['items'], [])
        self.assertEqual(self.doctor('proposals')['items'], [])
        self.accept(card,400,confirmed=False)
        self.accept(card,400,reviewed=False)
        for bad in (dict(approved=True),dict(patient_body='自行授权'),dict(expires='伪造'),
                    dict(body='小桥下周来'),dict(limits='蓝色窗口等候'),dict(kind='rule'),
                    dict(body='原件封套有紫色贴纸。')):
            self.accept(card,400,fields=dict(card['fields'], **bad))
        self.accept(card,409,version=1)
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda i: self.accept(card, request_id='same-' + str(i)), range(3)))
        self.assertTrue(all(r == results[0] for r in results))
        self.assertEqual(self.sql('SELECT count(*) FROM reuse_event'),1)
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_version'),1)
        item = self.doctor('knowledge-detail?id=1')
        self.assertEqual(item['active'],1)
        self.assertEqual(item['versions'][0]['body'],RULE)
        self.assertFalse(item['versions'][0]['approved'])
        self.safe(item['versions'])
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'),1)
        self.act_on(self.edited,'reply',visible_to_patient=False)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'),2)

    def test_no_content_no_call_and_stale_edit_during_model(self):
        with patch.object(model,'complete',side_effect=AssertionError):
            edited = self.change(self.edited, reply='小桥明天下午到门诊。', request_id='only-case')
            empty = self.suggest(edited)
            self.assertFalse(empty.get('fields'))
            self.assertIn('通用',empty['reason'])
            self.accept({'fields':self.form},400,**self.args(edited))
        later = self.change(edited,reply=RULE,request_id='add-again')
        start_model(self)
        def replace(*a,**kw):
            self.change(later,reply='先核对签发科室。',request_id='changed-during')
            return GOOD, {}
        with patch.object(model,'complete',side_effect=replace) as m:
            self.suggest(later,409)
            self.assertTrue(m.called)
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_proposal'),0)

    def test_defer_and_return_after_reply_with_exception_new_case_and_stop(self):
        service, _ = start_model(self)
        service.generate = lambda _: GOOD
        edited = self.change(self.edited, reply=self.edited['reply']+'外院资料除外，另行核对。',
                             request_id='with-limit')
        card = self.suggest(edited)
        fields = card['fields']
        self.assertIn('外院',fields['exceptions'])
        self.assertIn('外院',fields['exclude'])
        self.assertIn('外院',j(service.requests))
        self.safe(service.requests)
        later = self.accept(card, action='stage', reviewed=False, **self.args(edited))
        self.assertEqual(later['state'],'待审核')
        self.assertEqual(self.doctor('knowledge')['items'],[])
        self.assertEqual(self.sql('SELECT count(*) FROM chunks WHERE kind="personal"'),0)
        self.act_on(edited,'reply',visible_to_patient=False)
        pending = self.doctor('proposals')['items']
        self.assertEqual(len(pending),1)
        self.safe(pending)
        data = dict(id=later['id'],revision=later['revision'],action='adopt',request_id='resolve-1',
                    confirmed=True,reviewed=True,fields=dict(fields, keywords='', title='核对清单顺序'))
        self.doctor('proposal-review',dict(data,fields=dict(fields,body='小桥下周来')),400)
        self.doctor('proposal-review',dict(data,fields=dict(fields,exceptions='无',exclude='')),400)
        self.doctor('proposal-review',dict(data,revision=50),409)
        a = self.doctor('proposal-review',data)
        self.assertEqual(a,self.doctor('proposal-review',data))
        self.assertEqual(a['state'],'已采纳')
        self.assertEqual(self.doctor('proposals')['items'], [])
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_version'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 2)
        other, cookie = self.patient('小丙')
        def ask(text, number):
            self.call('/api/consult/handoff', dict(eid=other,round='same',confirmed=True,question=text),cookie)
            service.generate = lambda _: generated()[0]
            d = self.generate(eid=other,todo=self.sql('SELECT max(id) FROM todo'),request_id='other-'+str(number))
            self.safe(service.requests[-1])
            self.safe(d)
            return d
        q = '复查要带哪些材料？'
        self.assertIn(RULE,j(ask(q,1)['knowledge']))
        self.assertIn(RULE,j(service.requests[-1]))
        self.assertNotIn(RULE,j(ask('去别的医院的'+q,2)['knowledge']))
        self.assertNotIn(RULE,j(service.requests[-1]))
        self.assertNotIn(RULE,j(self.call('/api/consult/chat', dict(eid=other,content=q), cookie)[0]))
        self.doctor('knowledge-disable',dict(id=a['item'],revision=1,confirmed=True,request_id='stop',reason='试用结束'))
        self.assertNotIn(RULE,j(ask(q,3)['knowledge']))
        self.safe(self.doctor('knowledge-detail?id=1')['versions'])

    def test_restricted_cloud_never_receives_edit_reject_is_final(self):
        service, cfg = start_model(self,'cloud')
        card = self.suggest()
        self.assertEqual(service.requests, [])
        self.assertEqual(card['mode'],'原文整理')
        self.assertTrue(card['fields']['keywords'])
        r = self.accept(card,action='stage',reviewed=False)
        self.accept(card,409,request_id='bypass')
        data = dict(id=r['id'],revision=1,confirmed=True,request_id='reject',action='reject')
        self.assertEqual(self.doctor('proposal-review',data)['state'],'已拒绝')
        self.assertFalse(self.doctor('proposals')['items'])
        self.doctor('proposal-review', dict(data,action='adopt',request_id='old'),409)
        self.assertFalse(self.doctor('knowledge')['items'])

    def test_active_case_authorization_deferred_card_cannot_cross_reenrollment(self):
        with patch.object(model,'complete',return_value=(GOOD,{})):
            card = self.suggest()
        saved = self.accept(card, action='stage',reviewed=False)
        self.call('/api/consult/proposals',cookie=self.cookie,status=404)
        self.call('/api/consult/memory-suggest',self.args(),cookie=self.cookie,status=404)
        self.doctor('end', dict(eid=1,state='已完成'))
        eid = self.doctor('join', dict(member=1,ref=self.plan['ref'],ver=self.plan['current']))['eid']
        self.doctor('memory-suggest',dict(self.args(),eid=eid),404)
        self.assertNotIn(RULE,j(self.doctor('proposals')))
        self.assertNotIn(RULE,j(self.doctor('case-brief?eid='+str(eid))))
        params = dict(id=saved['id'],revision=saved['revision'],action='adopt',confirmed=True,reviewed=True,
                      fields=card['fields'], request_id='too-late')
        self.doctor('proposal-review',params,409)
        self.doctor('proposal-review',dict(params,action='reject',request_id='retire'))
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_item'),0)

    def test_advanced_case_scope_cannot_be_lost_on_deferred_review(self):
        card = self.suggest()
        fields = dict(card['fields'],program=self.plan['ref'],unless='no_report',exclude='异地')
        staged = self.accept(card,action='stage',reviewed=False,fields=fields)
        req = dict(id=staged['id'],revision=staged['revision'],action='adopt',
                   confirmed=True,reviewed=True,request_id='keep')
        for override in [dict(program=''),dict(unless='all'),dict(exclude='')]:
            self.doctor('proposal-review',dict(req,fields=dict(fields,**override)),400)
        self.doctor('proposal-review',dict(req,fields=fields))
        published = self.doctor('knowledge-detail?id=1')['versions'][0]
        for key in ('program','unless','exclude'):
            self.assertEqual(published[key],fields[key])
