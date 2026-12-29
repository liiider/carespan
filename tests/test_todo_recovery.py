"""处理待办时多个窗口及重复请求的语义。"""
from concurrent.futures import ThreadPoolExecutor

from core import day
from test_drafts import DraftCase


class TodoRecovery(DraftCase):
    def setUp(self):
        super().setUp()
        self.consult('handoff', question='请核对清单', confirmed=True)

    def test_retry_binds_operation_target_content_and_visibility(self):
        data = dict(content='清单收到', request_id='reply', visible_to_patient=False, expected_action=0)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.act('public_reply', **data), range(4)))
        self.assertEqual([len(x['actions']) for x in results], [1]*4)
        for changes in [dict(content='已核对'), dict(visible_to_patient=True)]:
            self.act('public_reply', 409, **{**data, **changes})
        self.act('internal_note', 409, **data)
        self.consult('handoff', question='这是另一个问题', confirmed=True)
        self.act('public_reply', 409, id=2, **data)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 1)
        self.assertFalse(self.session(self.cookie)['replies'])

    def test_new_reply_needs_new_contact_even_after_closure(self):
        self.act('public_reply', content='之前的答复', visible_to_patient=True)
        closed = self.act('contact_log', method='电话', complete=True)
        self.assertEqual(closed['state'], '已办结')
        self.sql("UPDATE todo SET resolved_at=? WHERE id=1", day(-8) + ' 10:00:00')
        self.act('internal_note', content='仅医生保存')
        self.assertFalse(self.doctor('workbench')['todos'])
        saved = self.act('public_reply', content='后续补充', visible_to_patient=True)
        self.assertEqual(saved['state'], '待反馈')
        self.assertIsNone(saved['resolved_at'])
        self.assertEqual(len(self.doctor('workbench')['todos']), 1)
        self.act('complete', 400)
        self.assertEqual(self.session(self.cookie)['replies'][0]['content'], '后续补充')
        self.assertTrue(self.act('contact_log', method='已另行告知', complete=True)['resolved_at'])

    def test_apply_revised_draft_requires_followup_on_previously_closed_receipt(self):
        self.act('complete', reason='此前仅需归档')
        draft = self.generate()
        self.act_on(draft, 'reply')
        self.assertEqual(self.doctor('todo?id=1')['state'], '待反馈')
        self.assertIsNone(self.sql('SELECT resolved_at FROM todo'))

    def test_contact_cannot_close_an_unseen_reply_in_another_window(self):
        self.act('read')
        first = self.act('public_reply', content='回复一', expected_action=0)['actions'][0]['id']
        second = self.act('public_reply', content='回复二', expected_action=first)['actions'][0]['id']
        for method in ['contact_log', 'complete']:
            self.act(method, 409, expected_action=first, method='电话', reason='旧窗口', complete=True)
        self.assertEqual(self.doctor('todo?id=1')['state'], '待反馈')
        self.act('contact_log', 409, expected_action=second, reply=first, method='电话', complete=True)
        action = self.act('contact_log', expected_action=second, reply=second, method='电话', complete=True)
        self.assertEqual(action['actions'][0]['meta']['reply'], second)
        self.assertEqual(action['state'], '已办结')

    def test_duplicate_active_plan_is_not_created_on_browser_reload(self):
        plan = dict(content='核实新资料', due=day(1), request_id='order')
        self.act('schedule_next', **plan)
        self.act('schedule_next', **plan)
        self.act('schedule_next', 409, **dict(plan, request_id='another-window'))
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 1)
