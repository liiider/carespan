"""V23。正式内容仅来自医生逐项确认。"""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import gateway
import model
from catalog import j
from core import day
from test_gateway import start_model
from test_knowledge import note, PUBLIC
from test_m2_m3 import BoundCase, PDF


def generated(**changes):
    result = dict(summary='已收到材料，内容仍需核对。', reply='您提到的材料已收到，核对后再联系。', plan='后续核对原件。')
    return j({**result, **changes}), {'model': 'qa-model', 'end': 'stop'}


class DraftCase(BoundCase):
    def generate(self, status=200, **params):
        d = dict(eid=self.eid, todo=1, request_id='draft', confirmed=True)
        return self.doctor('case-draft', {**d, **params}, status)

    def change(self, d, op='draft-edit', status=200, **data):
        p = dict(id=d['id'], eid=d['eid'], version=d['version'], request_id=op, confirmed=True)
        return self.doctor(op, {**p, **data}, status)

    def act_on(self, d, part, status=200, **data):
        payload = dict(part=part, request_id='use-' + part, visible_to_patient=True)
        return self.change(d, 'draft-apply', status, **{**payload, **data})

    def prepare_case(self):
        self.consult('handoff', question='上次随访问题', confirmed=True)
        self.act('public_reply', content='不要混入另一事项的答复', visible_to_patient=True)
        self.act('complete', reason='已记录')
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', question='复查要带哪些材料？', files=[fid], file_dates={str(fid): day(-2)},
                     occurred=day(-1), confirmed=True)
        self.act('internal_note', id=2, content='内部标记不可带入')
        self.act('public_reply', id=2, content='尚未公开的回复')
        self.act('public_reply', id=2, content='本次先核对清单', visible_to_patient=True)
        self.act('schedule_next', id=2, due=day(1), content='原定核对资料')
        self.doctor('course-note', dict(eid=1, content='医生确认的上次记录', confirmed=True, request_id='doc'))
        self.doctor('knowledge-save', note(**PUBLIC))


class Drafts(DraftCase):
    def test_v23_actual_prompt_immutable_sources_and_apply(self):
        self.prepare_case()
        engine, _ = start_model(self)
        engine.generate = lambda _: generated()[0]
        draft = self.generate(todo=2)
        self.assertEqual(self.generate(todo=2), draft)
        self.assertEqual(len(engine.requests), 1)
        messages = j(engine.requests[0]['messages'])
        self.assertEqual(draft['mode'], 'private')
        for fragment in ['复查要带哪些材料', '本次先核对清单', '原定核对资料', '医生确认的上次记录',
                         '医生专用甲', '未解析', day(-2), '不能']:
            self.assertIn(fragment, messages)
        for fragment in ['小桥', '内部标记不可带入', '尚未公开的回复', '不要混入另一事项的答复',
                         'RAW-PRIVATE', PDF['name']]:
            self.assertNotIn(fragment, messages)
        self.assertEqual(draft['knowledge'][0]['version'], 1)
        self.assertIn('本次先核对清单', j(draft['facts']))
        self.assertNotIn(draft['reply'], j(self.session(self.cookie)))
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 2)
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)
        self.act_on(draft, 'reply', 400, confirmed=False)
        edited = self.change(draft, reply='已收到。请核对带来的清单。', plan='核对新增资料', due=day(5))
        self.assertEqual(edited['version'], 2)
        self.change(draft, status=409, reply='上个窗口覆盖', request_id='late')
        self.act_on(draft, 'reply', 409, request_id='stale')
        used = self.act_on(edited, 'reply')
        self.assertEqual(used, self.act_on(edited, 'reply'))
        self.act_on(edited, 'reply', 409, request_id='duplicate')
        self.act_on(edited, 'reply', 409, visible_to_patient=False)
        self.assertIn(edited['reply'], j(self.session(self.cookie)))
        self.assertNotIn(edited['plan'], j(self.session(self.cookie)))
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)
        self.act_on(edited, 'plan', 400, visible_to_patient=False)
        self.act_on(edited, 'plan')
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 2)
        self.assertIn(edited['plan'], j(self.session(self.cookie)))
        self.assertEqual(self.sql('SELECT count(*) FROM knowledge_item'), 1)
        saved = self.doctor('draft-detail?id=1&eid=1')
        self.assertEqual([v['reply'] for v in saved['versions']], [edited['reply'], draft['reply']])
        self.assertEqual({x['part'] for x in saved['uses']}, {'plan','reply'})
        self.assertEqual(self.doctor('todo?id=2')['actions'][0]['meta']['draft'], draft['id'])
        self.assertEqual(self.sql('SELECT count(*) FROM message'), 0)

    def test_stale_knowledge_revisions_and_lost_case_ownership(self):
        self.prepare_case()
        d = self.generate(todo=2)
        self.assertEqual(d['mode'], 'records')
        self.assertIn(PUBLIC['patient_body'], d['reply'])
        self.assertNotIn('医生专用甲', d['reply'])
        self.doctor('knowledge-disable', dict(id=1, revision=1, confirmed=True, reason='复核', request_id='stop'))
        self.act_on(d, 'reply', 409)
        self.assertTrue(self.doctor('draft-detail?id=1&eid=1')['stale'])
        second, cookie = self.patient('小宁')
        self.generate(404, eid=second, request_id='foreign')
        self.doctor(f'draft-detail?id=1&eid={second}', status=404)
        self.call('/api/consult/draft-detail?id=1&eid=1', cookie=cookie, status=404)
        fresh = self.generate(todo=2, request_id='again')
        self.doctor('course-note', dict(eid=1, content='产生新记录', confirmed=True, request_id='doc-next'))
        self.act_on(fresh, 'reply', 409)
        self.doctor('end', dict(eid=1, state='已完成'))
        self.act_on(fresh, 'reply', 409)
        self.assertTrue(self.doctor('draft-detail?id=1&eid=1')['stale'])
        eid = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        self.assertFalse(self.doctor('draft-list?eid=' + str(eid)))
        self.assertNotIn('医生确认的上次记录', j(self.generate(todo=None, eid=eid, request_id='third')))

    def test_generation_rechecks_changes_and_not_holding_database_lock(self):
        self.consult('handoff', question='第一次', confirmed=True)
        def change(*args, **kw):
            self.consult('handoff', question='补充资料', confirmed=True)
            return generated()
        with patch.object(model, 'complete', side_effect=change):
            self.generate(409)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 2)

    def test_repeat_concurrent_advancement_only_once(self):
        self.consult('handoff', question='第一次', confirmed=True)
        with patch.object(model, 'complete', return_value=generated()) as engine, ThreadPoolExecutor(5) as workers:
            drafts = list(workers.map(lambda _: self.generate(), range(5)))
            self.assertEqual(engine.call_count, 1)
            self.assertEqual({d['id'] for d in drafts}, {1})
            used = list(workers.map(lambda _: self.act_on(drafts[0], 'reply'), range(5)))
            self.assertEqual([used[0]]*5, used)
        self.assertEqual(self.sql("SELECT count(*) FROM todo_action WHERE kind='public_reply'"), 1)
        self.assertIsNone(self.sql('SELECT read_at FROM todo'))

    def test_empty_case_no_invented_feedback_discard_and_schedule(self):
        d = self.generate(todo=None)
        self.assertIn('暂无', j(d['facts']))
        self.act_on(d, 'reply', 409)
        self.act_on(d, 'plan', 400)
        edited = self.change(d, plan='确认下次沟通渠道', due=day(3))
        self.act_on(edited, 'plan')
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        self.assertIn(edited['plan'], j(self.session(self.cookie)))
        other = self.generate(todo=None, request_id='more')
        self.change(other, 'draft-discard')
        self.act_on(other, 'plan', 409, request_id='use-other')
        self.assertTrue(self.doctor('draft-detail?id=2&eid=1')['discarded'])
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)

    def test_plan_first_cannot_reuse_old_no_plan_reply(self):
        self.consult('handoff', question='复查材料', confirmed=True)
        self.doctor('knowledge-save', note(when='no_plan', **PUBLIC))
        draft = self.generate()
        self.assertIn(PUBLIC['patient_body'], draft['reply'])
        edited = self.change(draft, due=day(5))
        self.act_on(edited, 'plan')
        self.act_on(edited, 'reply', 409)
        self.assertNotIn(PUBLIC['patient_body'], self.generate(request_id='fresh')['reply'])

    def test_cloud_layout_and_model_output_never_executes(self):
        self.prepare_case()
        with patch.object(model, 'complete', return_value=generated(reply='已开药，每天服用两片。')):
            draft = self.generate(todo=2)
        self.assertEqual(draft['mode'], 'records')
        self.assertNotIn('已开药', j(draft))
        service, _ = start_model(self, 'cloud')
        service.generate = lambda _: j({'顺序': list(gateway.DRAFT_LAYOUT)})
        cloud = self.generate(todo=2, request_id='cloud')
        self.assertEqual(cloud['mode'], 'cloud')
        self.assertIn(PUBLIC['patient_body'], cloud['reply'])
        self.assertEqual(len(service.requests), 1)
        for fragment in ['小桥','医生专用甲',PUBLIC['patient_body'],'上次记录','原定核对资料','患者转交']:
            self.assertNotIn(fragment, j(service.requests))
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
