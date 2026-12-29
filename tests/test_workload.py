"""W01、W03、W04、A01。按同一份处理记录和任务核对下一步。"""
import json
from contextlib import closing

import evidence
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_drafts import DraftCase
from test_gateway import start_model
from test_m2_m3 import PDF


class Workload(DraftCase):
    question = '今日工作台有多少待办、待反馈和应发事项？患者待交多少？'

    def facts(self, q=None, eid=None):
        with closing(connect(self.path)) as db:
            messages, _ = evidence.prepare(Scope(db, DOCTOR), eid, q or self.question)
            return json.loads(messages[-1]['content'])['当前资料']['系统记录']

    def ask(self):
        t = self.doctor('thread-create', dict(eid=None))
        self.doctor('chat', dict(t, request='one', content=self.question))
        return self.doctor(f"thread?id={t['id']}")['messages'][-1]

    def seed(self):
        self.consult('handoff', confirmed=True, question='甲的材料原话')
        self.act('schedule_next', due=day(), content='甲的个别安排')
        self.act('public_reply', content='甲的个人答复')
        self.create(title='尚未转发的问卷')
        future = self.create(title='明日需提交', due=day(1))
        self.doctor('link-mark', dict(id=future['link_id'], action='forwarded'))
        other, other_cookie = self.patient('小宁')
        self.call('/api/consult/handoff', dict(eid=other, round='other', confirmed=True,
                    question='小宁自己的一件事'), other_cookie)
        self.create(eid=other, title='待办之外的乙问卷', due=day(2))
        overdue = self.create(eid=other, title='乙的旧任务')
        self.sql('UPDATE task SET due=? WHERE id=?', day(-2), overdue['id'])
        return future, other

    def test_common_and_per_case_counts_include_later_jobs_without_leaking_individual_facts(self):
        future, other = self.seed()
        b = self.doctor('workbench')
        self.assertEqual({x['title'] for x in b['upcoming']}, {'明日需提交', '待办之外的乙问卷'})
        totals = {'医生待处理数': 2, '患者待提交数': 4, '今日应发数': 2, '已逾期数': 1,
                  '已转发待交数': 1, '待反馈数': 1, '应跟进数': 0}
        self.assertEqual(b['counts'], totals)
        for q in [None, '还有几项需要处理？', '现在有几份没交？', '给我今天的工作台汇总']:
            data = self.facts(q)
            self.assertEqual({k: data[k] for k in totals}, totals)
            for key in ('小桥', '小宁', '甲的', '乙的', '明日需提交', '患者作答', '知识目录', '管理方案'):
                self.assertNotIn(key, j(data))
        case = self.facts(eid=1)
        self.assertEqual(case['医生待处理数'], 1)
        self.assertEqual(case['患者待提交数'], 2)
        self.assertNotIn('乙问卷', j(case))
        self.assertNotIn('待办之外', j(case))
        self.assertEqual(self.facts(eid=other)['今日应发数'], 0)
        personal = self.consult('chat', content='还有哪些任务没交？')
        self.assertIn('还有 2 项待提交', personal['answer'])
        self.assertNotIn('乙问卷', j(personal))
        self.write(future, {'answers': {'q1': 0}}, 400)
        self.assertEqual(self.facts()['患者待提交数'], 4)
        self.sql('UPDATE task SET due=? WHERE id=?', day(), future['id'])
        self.write(future, {'answers': {'q1': 0}})
        self.doctor('end', dict(eid=other, state='已完成'))
        # 结束入组不清除已交待办，未提交的任务终止。
        for source in [self.doctor('workbench')['counts'], self.facts()]:
            self.assertEqual(source['医生待处理数'], 3)
            self.assertEqual(source['患者待提交数'], 1)
            self.assertEqual(source['已逾期数'], 0)

    def test_general_http_prompts_have_only_counts_without_names_or_questions(self):
        self.seed()
        reply = self.ask()
        self.assertIn('医生待处理数 2 项', reply['content'])
        self.assertIn('患者待提交数 4 项', reply['content'])
        self.assertIn('今日应发', reply['content'])
        for mode in ['private', 'cloud']:
            server, _ = start_model(self, mode)
            self.ask()
            self.assertEqual(len(server.requests), 2)
            traffic = j(server.requests)
            for term in ['小宁', '小桥', '明日需提交', '甲的材料原话', '甲的个别安排', '乙的旧任务']:
                self.assertNotIn(term, traffic)
            prompt = json.loads(server.requests[1]['messages'][-1]['content'])
            if mode == 'private':
                self.assertEqual(prompt['当前资料']['系统记录']['患者待提交数'], 4)
            else:
                self.assertNotIn('数量', prompt)
                self.assertNotIn('医生待处理数', j(prompt))

    def test_patient_can_distinguish_task_dates_broken_links_and_empty_dates(self):
        today = self.create(title='第一份清单')
        future = self.create(title='第二份清单', due=day(1), kind='report')
        for q in ['今天要交什么？', '今日还有哪些任务没提交？', day() + ' 待交的任务']:
            result = self.consult('chat', content=q)['answer']
            self.assertIn('今日待办 1 项', result)
            self.assertIn('第一份清单', result)
            self.assertNotIn('第二份清单', result)
        for q in ['明天要交什么？', '明天的任务有哪些？', day(1) + ' 有什么任务没交']:
            result = self.consult('chat', content=q)['answer']
            self.assertIn('第二份清单', result)
            self.assertIn(day(1), result)
            self.assertNotIn('第一份清单', result)
        self.assertIn('0 项', self.consult('chat', content='后天有哪些任务？')['answer'])
        self.doctor('link-revoke', dict(id=today['link_id']))
        self.assertIn('请联系医生', self.consult('chat', content='今天的待办？')['answer'])
        self.assertNotIn('请联系医生', self.consult('chat', content='明天的待办？')['answer'])
        self.assertEqual(self.facts()['患者待提交数'], 2)
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)
        self.write(future, PDF, 400, upload=True)
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)

    def test_contact_without_closing_and_new_reply_restart_review_wait(self):
        self.consult('handoff', confirmed=True, question='需要核对的回执')
        self.act('public_reply', content='第一次回复')
        self.act('contact_log', method='电话')
        self.act('internal_note', content='内部另有待办')
        self.assertEqual(self.doctor('todo?id=1')['state'], '待办结')
        self.assertEqual(self.facts()['待反馈数'], 0)
        self.assertEqual(self.facts()['医生待处理数'], 1)
        self.assertEqual(self.generate()['facts']['本次待办']['处理状态'], '待办结')
        self.act('public_reply', content='第二次回复')
        self.assertEqual(self.doctor('todo?id=1')['state'], '待反馈')
        self.assertEqual(self.facts()['待反馈数'], 1)
        self.act('complete', 400)
        self.act('contact_log', method='电话', complete=True)
        self.assertEqual(self.facts()['医生待处理数'], 0)
        self.assertEqual(self.facts()['待反馈数'], 0)

    def test_explicit_work_hours_rule_and_calendar_dates_do_not_create_automated_actions(self):
        self.consult('handoff', confirmed=True, question='第一件事')
        self.consult('handoff', confirmed=True, question='第二件事')
        self.consult('handoff', confirmed=True, question='第三件事')
        self.sql('UPDATE todo SET created=?', day(-2) + ' 12:00:00')
        self.act('read')
        self.act('internal_note', content='记个说明')
        self.act('complete', id=2, state='待补充', next_due=day(1))
        self.act('public_reply', id=3, content='今天刚回复')
        self.assertEqual(self.facts()['应跟进数'], 0)
        self.assertIsNone(self.doctor('home')['reminder_hours'])
        for value in [-1, 0, True, 1.2, '']:
            self.doctor('reminder-settings', dict(hours=value, confirmed=True, request_id='invalid'), 400)
        self.doctor('reminder-settings', dict(hours=24, confirmed=False, request_id='bad'), 400)
        data = dict(hours=24, confirmed=True, request_id='settings')
        self.doctor('reminder-settings', data)
        self.doctor('reminder-settings', data)
        self.doctor('reminder-settings', dict(data, hours=48), 409)
        self.assertNotIn('reminder_hours', j(self.session(self.cookie)))
        self.assertNotIn('reminder_hours', j(self.doctor('home')['doctor']))
        self.assertEqual(self.doctor('home')['reminder_hours'], 24)
        self.assertEqual(self.facts()['应跟进数'], 1)
        bench = self.doctor('workbench')
        self.assertEqual([(x['id'], x.get('reminder')) for x in bench['todos'] if x.get('reminder')],
                         [(1, '处理超时')])
        self.act('complete', id=2, state='待补充', next_due=day())
        self.sql("UPDATE todo_action SET created=? WHERE todo=3 AND kind='public_reply'", day(-2) + ' 11:00:00')
        self.act('internal_note', id=3, content='只作备注')
        self.assertEqual(self.facts()['应跟进数'], 3)
        self.assertEqual(self.doctor('todo?id=3')['reminder'], '反馈超时')
        self.assertEqual(self.doctor('todo?id=2')['reminder'], '今日跟进')
        self.doctor('reminder-settings', dict(data, hours=None, request_id='stop'))
        self.assertEqual(self.facts()['应跟进数'], 1)
        self.assertEqual(self.sql('SELECT count(*) FROM task'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM todo'), 3)
        self.assertEqual(self.sql('SELECT count(*) FROM followup_plan'), 0)
        self.doctor('end', dict(eid=1, state='已退出'))
        self.assertEqual(self.facts()['应跟进数'], 0)
        self.assertEqual(self.facts()['医生待处理数'], 3)

    def test_supplement_due_survives_another_reply_and_an_intermediate_contact(self):
        self.consult('handoff', confirmed=True, question='还需要补交吗？')
        self.act('complete', state='待补充', next_due=day(), content='跟进材料')
        self.act('public_reply', content='第二页材料还请您确认')
        item = self.doctor('todo?id=1')
        self.assertEqual((item['state'], item['next_due']), ('待反馈', day()))
        self.assertEqual(self.facts()['应跟进数'], 1)
        self.assertEqual(self.facts()['待反馈数'], 1)
        self.assertEqual(self.generate()['facts']['本次待办']['医生跟进日期'], day())
        self.assertFalse(self.session(self.cookie)['plans'])
        item = self.act('contact_log', method='微信已回复')
        self.assertEqual((item['state'], item['next_due']), ('待补充', day()))
        self.assertEqual(self.facts()['应跟进数'], 1)
        self.assertEqual(self.facts()['待反馈数'], 0)
        self.act('complete')
        self.assertEqual(self.facts()['应跟进数'], 0)
