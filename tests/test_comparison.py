"""场景 D。检查本机兼容服务实际收到的两份请求。程序化回显只演练取材差异。"""
import json
from concurrent.futures import ThreadPoolExecutor

import gateway
from catalog import j
from test_gateway import start_model
from test_knowledge import note
from test_m2_m3 import BoundCase, PDF

QUESTION = '准备材料时，之前发过的这份还需要再传吗？'
GUIDE = '请核对材料是否齐全。'
EXTRA = '已上传的材料请保留原件，不必重复提交。'
UPDATED = '已经交过的资料请留存备查。'
PREFERENCE = '先写已收，再写需核对项。'


def echo(spec):
    """不作质量评分，使用本次请求中的状态、说明和顺序来核对两组真实输入差异。"""
    p = json.loads(spec['messages'][-1]['content'])
    records = p['业务事实']
    documents = [x for x in records['原始资料'] if x['回执'] == records['本次待办']['回执']]
    private = [x['正文'] for x in p['专业依据'] if x['类别'] == '工作偏好']
    notes = [x['正文'] for x in p['专业依据'] if x['类别'] == '个人笔记']
    steps = [x['正文'] for x in p['患者可读说明']]
    if documents:
        steps.insert(0 if PREFERENCE in private else len(steps), f"已收到{len(documents)}份报告，内容还需核对。")
    if any(v['报告日期'] == '待补充' for v in documents) and notes:
        steps.append('请补充报告日期。')
    return j(dict(summary='、'.join(x['来源'] for x in p['专业依据']), reply=''.join(steps), plan='下次核对原件。'))


class Comparison(BoundCase):
    def setUp(self):
        super().setUp()
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', question='这份我已经交过了。', files=[fid], confirmed=True)
        self.act('internal_note', content='不发送的内部备注')
        self.doctor('course-note', dict(confirmed=True, eid=1, content='已核对上次自述', request_id='note'))
        self.guide = note(kind='standard', title='虚构材料规范', body='按清单核对材料。', approved=True,
                          patient_body=GUIDE, patient_title='一般要求', patient_source='材料核对手册', source='虚构标准')
        self.experience = note(request_id='extra', title='避免重复催交', body='核对已经收到的资料。', when='report',
                               approved=True, patient_body=EXTRA, patient_title='已交材料', patient_source='门诊流程')
        self.preference = note(kind='preference', keywords='', title='表达次序', body=PREFERENCE, request_id='pref')
        self.notes = note(kind='note', title='日期核对', body='登记原件的日期，缺日期时请补充。', request_id='notes')
        self.params = dict(confirmed=True, eid=1, todo=1, question=QUESTION, request_id='run')

    def configure(self):
        for source in (self.guide, self.experience, self.preference, self.notes):
            self.doctor('knowledge-save', source)

    def compare(self, status=200, **data):
        return self.doctor('compare-create', {**self.params, **data}, status)

    def test_d_real_requests_difference_sources_replacement_and_no_pregrading(self):
        self.configure()
        http, _ = start_model(self)
        http.generate = echo
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda _: self.compare(), range(3)))
        self.assertEqual([r['id'] for r in results], [1, 1, 1])
        r = results[0]
        self.assertEqual(r['reviews'], [])
        self.assertTrue(r['comparable'])
        self.assertEqual(len(http.requests), 2)
        a, b = http.requests
        self.assertEqual(a['messages'][0], b['messages'][0])
        self.assertEqual({**a, 'messages': []}, {**b, 'messages': []})
        first, second = [json.loads(x['messages'][-1]['content']) for x in http.requests]
        self.assertEqual(first['起草要求'], QUESTION)
        self.assertEqual(first['起草要求'], second['起草要求'])
        self.assertEqual(first['业务事实'], second['业务事实'])
        self.assertIn('已核对上次自述', j(first))
        for token in ['小桥','不发送的内部备注', 'RAW-PRIVATE', PDF['name']]:
            self.assertNotIn(token, j(http.requests))
        for token in [EXTRA, PREFERENCE, self.notes['body'], self.experience['body']]:
            self.assertNotIn(token, j(first))
            self.assertIn(token, j(second))
        self.assertEqual(first['专业依据'][0], second['专业依据'][0])
        self.assertEqual(r['variants']['professional']['reply'], GUIDE + '已收到1份报告，内容还需核对。')
        self.assertEqual(r['variants']['personal']['reply'], '已收到1份报告，内容还需核对。' + GUIDE + EXTRA + '请补充报告日期。')
        self.assertEqual(len(r['variants']['professional']['knowledge']), 1)
        self.assertEqual(len(r['variants']['personal']['knowledge']), 4)
        self.assertEqual(self.doctor('compare-list?eid=1')[0]['reviews'], 0)
        self.assertEqual(len(self.session(self.cookie)['replies']), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'), 0)
        self.doctor('knowledge-save', dict(self.experience, id=2, revision=1, request_id='replace', patient_body=UPDATED))
        again = self.compare(request_id='second')
        self.assertEqual(again['variants']['professional']['reply'], r['variants']['professional']['reply'])
        self.assertIn(UPDATED, again['variants']['personal']['reply'])
        self.assertNotIn(EXTRA, j(http.requests[-1]))
        self.assertIn('避免重复催交 v2', again['variants']['personal']['summary'])
        self.assertEqual(self.doctor('compare-detail?eid=1&id=1'), r)
        self.assertEqual(self.sql('SELECT count(*) FROM comparison_review'), 0)

    def test_reviews_only_by_explicit_submission_and_never_patient(self):
        self.configure()
        http, _ = start_model(self)
        http.generate = echo
        self.compare(400, confirmed=False)
        self.compare()
        self.compare(409, question='另一个内容')
        self.call('/api/consult/compare-detail?eid=1&id=1', cookie=self.cookie, status=404)
        other, _ = self.patient('小宁')
        self.doctor(f'compare-detail?eid={other}&id=1', status=404)
        self.compare(404, eid=other, request_id='other')
        self.assertFalse(self.doctor(f'compare-list?eid={other}'))
        dummy = dict(facts='无法核实', sources='缺少依据', coverage='无法判断', boundary='需要复核',
                     changes='测试表单校验，无医生评分')
        args = dict(eid=1, id=1, request_id='review', ratings={'professional': dummy}, confirmed=True)
        self.doctor('compare-review', args, 400)
        args['ratings']['personal'] = dummy
        self.doctor('compare-review', {**args, 'confirmed': False}, 400)
        self.doctor('compare-review', {**args, 'eid': other}, 404)
        self.assertEqual(self.sql('SELECT count(*) FROM comparison_review'), 0)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _: self.doctor('compare-review', args), range(3)))
        self.assertEqual(self.sql('SELECT count(*) FROM comparison_review'), 1)
        self.assertEqual(self.doctor('compare-detail?eid=1&id=1')['reviews'][0]['ratings']['personal'], dummy)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 1)

    def test_d_unavailable_model_cloud_missing_or_revoked_basis(self):
        self.compare(400)
        self.doctor('knowledge-save', self.guide)
        self.compare(400)
        self.doctor('knowledge-save', self.experience)
        dry = self.compare()
        self.assertFalse(dry['comparable'])
        self.doctor('compare-review', dict(id=1, eid=1, request_id='dry', confirmed=True), 409)
        http, _ = start_model(self, 'cloud')
        http.generate = lambda _: j({'顺序': gateway.DRAFT_LAYOUT})
        self.assertFalse(self.compare(request_id='cloud')['comparable'])
        for token in (QUESTION, GUIDE, EXTRA, self.experience['body'], '已核对上次自述'):
            self.assertNotIn(token, j(http.requests))
        private, _ = start_model(self)
        def stop(spec):
            self.doctor('knowledge-disable', dict(id=2, revision=1, reason='复核', confirmed=True, request_id='stop'))
            return echo(spec)
        private.generate = stop
        self.compare(409, request_id='revoke')
        self.assertEqual(len(private.requests), 1)
        self.assertNotIn(EXTRA, j(private.requests))
        self.assertEqual(self.sql('SELECT count(*) FROM comparison'), 2)

    def test_matched_evidence_excludes_prior_reply_and_does_not_offer_personal_patient_copy_as_gain(self):
        self.configure()
        canned='之前的清单不需要再次询问，请原样发出。'
        self.doctor('knowledge-save', note(kind='reply',title='整段常用回复', body=canned, request_id='ready'))
        self.act('public_reply',content='当次回信不得进入评阅',visible_to_patient=True)
        http, _ = start_model(self)
        http.generate = echo
        self.compare(400,protocol='other')
        result=self.compare(protocol='fixed')
        self.assertTrue(result['comparable'])
        self.assertEqual(result,self.compare(protocol='fixed'))
        self.assertEqual(len(http.requests),2)
        first,second=[json.loads(x['messages'][-1]['content']) for x in http.requests]
        self.assertEqual(first['业务事实'],second['业务事实'])
        self.assertEqual(first['患者可读说明'],second['患者可读说明'])
        self.assertIn(EXTRA,j(first['患者可读说明']))
        for token in [canned,'当次回信不得进入评阅','不发送的内部备注','小桥']:
            self.assertNotIn(token,j([result,http.requests]))
        for key in (PREFERENCE,self.experience['body'],self.notes['body']):
            self.assertNotIn(key,j(first))
            self.assertIn(key,j(second))
        self.assertEqual(result['variants']['professional']['protocol'],'fixed')
        self.assertEqual(self.sql('SELECT count(*) FROM comparison_review'),0)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'),0)
        self.assertEqual(len(self.session(self.cookie)['replies']),1)

    def test_revalidate_both_approval_sets_between_paired_reads(self):
        self.configure()
        http, _ = start_model(self)
        def revoke(req):
            self.doctor('knowledge-disable',dict(id=2,revision=1,reason='复核',confirmed=True,request_id='revoke'))
            return echo(req)
        http.generate=revoke
        self.compare(409,protocol='fixed')
        self.assertEqual(len(http.requests),1)
        self.assertEqual(self.sql('SELECT count(*) FROM comparison'),0)
        self.assertEqual(self.sql('SELECT count(*) FROM comparison_review'),0)
