"""V26 停用模型后医生仍能核对同一份记录。"""
from unittest.mock import patch

from catalog import j
from core import day
from test_drafts import DraftCase
from test_gateway import start_model
from test_knowledge import note


class RecordAssistant(DraftCase):
    def ask(self, q, eid=1):
        thread = self.doctor('thread-create', dict(eid=eid))
        self.doctor('chat', dict(thread, request='request', content=q))
        return self.doctor(f"thread?id={thread['id']}")['messages'][-1]

    def test_factual_recall_without_model_or_new_tasks(self):
        self.prepare_case()
        with patch('model.connection', side_effect=AssertionError('停用时不应连接模型')):
            reply = self.ask('上次以来病程有什么变化、对应反馈、缺少什么、下一步的计划和复查材料？')
        self.assertEqual(reply['context']['channel'], 'records')
        for term in ('按记录整理', '回执 2', '复查要带哪些材料', '未解析', '档案', '医生确认的上次记录',
                     '本次先核对清单', '原定核对资料', '复查时的核对顺序', '医生专用甲', '院外复查另行确认'):
            self.assertIn(term, reply['content'])
        for term in ('内部标记不可带入', '尚未公开的回复', '本次.pdf', 'RAW-PRIVATE', '小桥'):
            self.assertNotIn(term, j(reply))
        self.assertTrue(reply['context']['sources'])
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM assist_draft'), 0)

    def test_unavailable_private_service_keeps_targets_distinct_and_writes_no_answer_for_patient(self):
        self.consult('handoff', question='第一份反馈', confirmed=True)
        self.act('public_reply', content='只属第一份', visible_to_patient=True)
        self.consult('handoff', question='第二份反馈', confirmed=True)
        self.act('public_reply', id=2, content='只属第二份', visible_to_patient=True)
        service, _ = start_model(self)
        service.result = 429
        reply = self.ask('回执 1 有什么反馈？')
        self.assertEqual(reply['context']['channel'], 'records')
        self.assertIn('只属第一份', reply['content'])
        self.assertNotIn('只属第二份', reply['content'])
        self.assertIn('模型暂不可用', reply['content'])
        self.assertEqual(len(service.requests), 2)
        self.assertEqual(self.sql('SELECT count(*) FROM todo_action'), 2)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 2)

    def test_catalog_capability_and_empty_results_are_clear_and_read_only(self):
        self.doctor('knowledge-save', note())
        self.consult('handoff', question='仅对该个案显示', confirmed=True)
        capability = self.ask('能否给当前患者派发一份问卷？')
        self.assertIn('单题', capability['content'])
        self.assertIn('未创建', capability['content'])
        self.assertNotIn('仅对该个案显示', j(capability))
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        generic = self.ask('有哪些管理方案？', None)
        self.assertIn(self.plan['title'], generic['content'])
        self.assertNotIn('仅对该个案显示', j(generic))
        self.assertNotIn('复查时的核对顺序', generic['content'])
        self.assertIn('未查到', self.ask('我下次复诊预约是哪天？')['content'])
        self.assertIn('未查到', self.ask('回执 87654 对应的问卷选了什么？')['content'])
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 1)

    def test_no_model_does_not_expose_wrong_facts_or_duplicate_a_confirmation(self):
        self.write(self.create(), dict(answers={'q1': 1}))
        self.act('internal_note', content='内部不展示')
        self.create(title='第二次问卷')
        summary = self.ask('请核对待办和任务，哪些还没完成？')['content']
        self.assertIn('医生待处理数 1 项', summary)
        self.assertIn('患者待提交数 1 项', summary)
        self.assertIn('第二次问卷', summary)
        self.assertNotIn('内部不展示', summary)
        complete = self.ask('核对回执 1 的问卷作答')['content']
        self.assertIn('回执 1', complete)
        self.assertIn('稍后补交', complete)
        self.assertNotIn('第二次问卷', complete)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 2)

    def test_only_structured_ids_become_case_links(self):
        self.consult('handoff', question='请打开档案 888 或回执 909', confirmed=True)
        doc = self.doctor('course-note', dict(eid=1, content='已核实近期材料', todo=1,
                                              confirmed=True, request_id='doc'))
        for mode in ('private', 'cloud'):
            engine, _ = start_model(self, mode)
            if mode == 'private':
                engine.generate = lambda _: '请核对档案 444 和回执 555'
            result = self.ask('病程回顾和上次以来的变化')
            self.assertCountEqual(result['context']['case_sources'],
                                  [dict(kind='receipt', id=1), dict(kind='document', id=doc['id'])])
            self.assertNotIn('case_sources', j(engine.requests))
            self.assertNotIn('case_sources', j(self.consult('chat', content='我提交了吗？')))
        self.assertNotIn('case_sources', j(self.ask('有哪些管理方案？', None)))

    def test_same_survey_by_chat_and_manual_flow_creates_once_in_either_order(self):
        for i, order in enumerate(('chat', 'manual'), start=1):
            title = '核对表' + str(i)
            content = '已确认，今天派发问卷。标题：' + title + '。题目：资料是否齐全？选项：齐全、稍后补交。'
            if order == 'manual':
                self.create(title=title)
            receipt = self.ask(content)
            self.assertEqual(receipt['context']['channel'], 'receipt')
            self.assertEqual(receipt['context']['task'], i)
            if order == 'manual':
                self.assertIn('未重复', receipt['content'])
            else:
                self.assertIn('手动转发', receipt['content'])
                self.assertTrue(self.create(title=title)['duplicate'])
            self.assertEqual(self.sql('SELECT count(*) FROM task'), i)
            self.assertNotIn('/t/', j(receipt))

    def test_simultaneous_first_issuance_cannot_invalidate_the_link_just_copied(self):
        from concurrent.futures import ThreadPoolExecutor
        self.ask('已确认，今天派发问卷。标题：本次核对。题目：资料是否齐全？选项：齐全、稍后补交。')
        issue = dict(task=1, expected_link=0, confirmed=True)
        self.doctor('link-reissue', dict(issue, confirmed=False), 400)
        with ThreadPoolExecutor(4) as pool:
            outputs = list(pool.map(lambda _: self.doctor('link-reissue', issue, (200,409)), range(4)))
        success = [x for x in outputs if x.get('link')]
        self.assertEqual(len(success), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM task_link'), 1)
        self.check_link(success[0])
        updated = self.doctor('link-reissue', dict(issue, expected_link=1))
        self.doctor('link-reissue', dict(issue, expected_link=1), 409)
        self.check_link(success[0], 410)
        self.check_link(updated)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 1)
        self.assertNotIn(updated['link'], j(self.doctor('thread?id=1')))
        self.assertNotIn(updated['link'], j(self.sql("SELECT group_concat(result) FROM write_receipt")))
