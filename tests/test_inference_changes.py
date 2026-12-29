"""医生在另一个窗口变更病程、授权或登录时，不能继续发送失效结果。"""
from catalog import j
from test_drafts import DraftCase, generated
from test_gateway import start_model
from test_knowledge import note, ASK


class InferenceChanges(DraftCase):
    def setUp(self):
        super().setUp()
        self.service, _ = start_model(self)
        self.thread = self.doctor('thread-create', dict(eid=1))

    def ask(self, content, key='one'):
        return self.doctor('chat', dict(self.thread, content=content, request=key))

    def assert_stopped(self, raw):
        self.assertIn('event: tool_start', raw)
        self.assertIn('event: error', raw)
        for text in ('event: delta', 'event: done', '过期回答'):
            self.assertNotIn(text, raw)
        self.assertEqual(self.sql("SELECT count(*) FROM message WHERE who='assistant'"), 0)

    def test_disabled_knowledge_while_streaming_is_not_sent_or_recorded(self):
        self.doctor('knowledge-save', note())

        def revoke(req):
            self.doctor('knowledge-disable', dict(id=1, revision=1, request_id='stop', confirmed=True,
                                                  reason='需重新核实'))
            return '过期回答，不能引用原文。'

        self.service.generate = revoke
        result = self.ask(ASK)
        self.assertIn('医生专用甲', j(self.service.requests[-1]))
        self.assert_stopped(result)
        self.assertIn('已变化', result)
        self.service.generate = lambda _: '未查到已审核的说明。'
        self.assertIn('未查到已审核的说明', self.ask(ASK, 'two'))
        self.assertNotIn('医生专用甲', j(self.service.requests[-1]))
        self.assertEqual(len(self.service.requests), 4, '重新核对不应多调用一次模型')

    def test_new_record_during_inference_blocks_old_summary(self):
        self.consult('handoff', question='我有新问题', confirmed=True)

        def update(req):
            self.doctor('course-note', dict(eid=1, content='新核实的记录', confirmed=True, request_id='new'))
            return '过期回答，未查到。'

        self.service.generate = update
        self.assert_stopped(self.ask('整理近期病程及随访记录'))
        self.service.generate = lambda _: '已核对新增记录。'
        self.assertIn('新增记录', self.ask('整理近期病程及随访记录', 'next'))
        self.assertIn('新核实的记录', j(self.service.requests[-1]))

    def test_logout_while_model_is_generating_cancels_response(self):
        self.service.generate = lambda req: self.doctor('logout', {}) and '过期回答'
        result = self.ask('核对近期病程及随访记录')
        self.assert_stopped(result)
        self.assertIn('请重新登录', result)

    def test_logout_does_not_create_a_late_draft(self):
        self.consult('handoff', question='我有一个待核实问题', confirmed=True)
        self.service.generate = lambda req: self.doctor('logout', {}) and generated()[0]
        self.generate(401)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'), 0)

    def test_other_enrollment_does_not_invalidate_current_request(self):
        other, _ = self.patient('小沐')

        def change_elsewhere(req):
            self.doctor('course-note', dict(eid=other, content='另案不应该出现', confirmed=True, request_id='another'))
            return '已查本次入组'

        self.service.generate = change_elsewhere
        raw = self.ask('近期病程及随访记录')
        self.assertIn('event: done', raw)
        self.assertIn('已查本次入组', raw)
        self.assertNotIn('另案不应该出现', raw)
        self.assertNotIn('另案不应该出现', j(self.service.requests))
