"""V23 与阶段 B 复核。只使用新建的虚构病例和测试设备。"""
import json
from contextlib import closing

import care
import evidence
from catalog import connect, j
from core import DOCTOR, Scope, day
from test_m2_m3 import BoundCase, PDF, SURVEY


class Facts(BoundCase):
    def test_journey_keeps_receipt_and_plan_states_separate(self):
        self.write(self.create(), dict(answers={'q1': 0}))
        self.act('public_reply', content='资料已收到', visible_to_patient=True)
        self.act('schedule_next', due=day(2), content='核对原件')

        def check(receipt, plan):
            events = self.doctor('case-timeline?eid=' + str(self.eid))
            submission, = [e for e in events if e['kind'] == '随访提交']
            action, = [e for e in events if e['kind'] == '安排随访']
            self.assertEqual(submission['receipt_state'], receipt)
            self.assertEqual(action['status'], plan)
            self.assertNotIn('receipt_state', action)
            self.assertEqual(action['todo'], submission['todo'])

        check('待反馈', '待发起')
        self.act('contact_log', method='已电话联系')
        check('待办结', '待发起')
        self.act('complete')
        check('已办结', '待发起')
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        check('已办结', '已取消')

    def test_recent_submissions_follow_the_answer_and_explicit_handoff(self):
        self.write(self.create(), dict(answers={'q1': 0}))
        data = dict(question='请核对周一交来的原件', summary='资料问题', confirmed=True, request_id='repeat')
        self.consult('handoff', **data)
        self.consult('handoff', **data)
        handoff, answer = self.doctor('overview?eid=' + str(self.eid))['submissions']
        self.assertEqual((handoff['kind'], handoff['summary'], handoff['task']), ('handoff', data['question'], None))
        self.assertEqual((answer['kind'], answer['summary']), ('survey', '资料是否齐全？ · 齐全'))
        events = self.doctor('case-timeline?eid=' + str(self.eid))
        for fact, kind in [(handoff, '患者转交'), (answer, '随访提交')]:
            event, = [x for x in events if x['kind'] == kind]
            self.assertEqual((event['todo'], event['registered']), (fact['todo'], fact['at']))
            self.assertIn(fact['summary'], event['content'])

    def test_case_journey_is_scoped_to_the_selected_enrollment(self):
        other = self.doctor('program-save', dict(title='另一项目', disease='演练',
                            stages=[dict(title='第一阶段', body='另一版的阶段要求')]))
        parallel = self.doctor('join', dict(other, member=1))['eid']
        second, cookie = self.patient('小宁')
        url = 'case-timeline?eid='
        original = self.doctor('course-note', dict(eid=self.eid, content='当次确认',
                               request_id='original', confirmed=True))
        self.doctor('end', dict(eid=self.eid, state='已完成'))
        again = self.doctor('join', dict(member=1, ref=self.plan['ref'], ver=self.plan['current']))['eid']
        for eid, body in [(parallel, '另一项目记录'), (second, '另一人记录'), (again, '重入记录')]:
            fields = dict(eid=eid, content=body, confirmed=True, request_id='case-' + str(eid))
            self.doctor('course-note', dict(fields, source_document=original['id']), 404)
            self.doctor('course-note', fields)
            events = self.doctor(url + str(eid))
            self.assertEqual([x['kind'] for x in events], ['随访记录', '入组'])
            self.assertEqual(events[0]['content'], body)
            self.assertEqual({x['eid'] for x in events}, {eid})
        history = self.doctor(url + str(self.eid))
        self.assertEqual({x['kind'] for x in history}, {'入组', '结案', '随访记录'})
        self.assertEqual({x['eid'] for x in history}, {self.eid})
        self.assertIn('当次确认', j(history))
        self.assertEqual({x['eid'] for x in self.doctor('person?id=1')['timeline']},
                         {self.eid, parallel, again})
        self.call('/api/doctor/' + url + str(second), cookie=cookie, status=401)
        server, other_doctor = self.start('qa-second-workspace')
        self.call('/api/doctor/' + url + str(self.eid), cookie=self.doc, server=server, status=401)
        self.call('/api/doctor/' + url + str(self.eid), cookie=other_doctor, server=server, status=404)
        with closing(connect(server.db_path)) as c, c:
            doctor = Scope(c, DOCTOR)
            member = care.add_member(Scope(c, 'qa-family'), dict(name='小桥'))
            twin = care.join(doctor, dict(member=member['id'], ref=self.plan['ref'], ver=self.plan['current']))
            self.assertEqual(twin['eid'], self.eid)
            care.confirm_note(doctor, dict(twin, content='另一工作库记录', confirmed=True, request_id='same-id'))
        path = '/api/doctor/' + url + str(self.eid)
        self.call(path, cookie=self.doc, server=server, status=401)
        remote = self.call(path, cookie=other_doctor, server=server)[0]
        self.assertIn('另一工作库记录', j(remote))
        self.assertNotIn('当次确认', j(remote))
        self.assertEqual(history, self.doctor(url + str(self.eid)))

    def test_personal_notes_and_values_are_not_legacy_records(self):
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[
            dict(key='A', label='数值', unit='U', type='number', enabled=1, position=1)]))
        self.doctor('course-note', dict(eid=self.eid, content='数值：7 U', confirmed=True, request_id='secret'))
        with closing(connect(self.path)) as c, c:
            old = Scope(c, 'qa-family')
            c.execute('UPDATE member SET family=? WHERE id=1', (old.owner,))
            self.assertEqual(len(care.overview(Scope(c, DOCTOR), {'eid': self.eid})['observations']), 1)
            historical = care.overview(old, {'eid': self.eid})
            self.assertEqual(historical['documents'], [])
            self.assertEqual(historical['observations'], [])

    def test_lost_response_can_only_recover_a_receipt_for_this_request_and_device(self):
        item = self.create()
        url = '/api/public/task-receipt'
        request = dict(token=item['link'].split('/')[-1], request_id='recover')
        self.assertEqual(self.call(url, request, self.cookie)[0], {'state': 'unknown'})
        self.write(item, dict(answers={'q1': 0}, request_id='recover'))
        self.assertEqual(self.call(url, request, self.cookie)[0], {'state': 'submitted'})
        self.assertEqual(self.call(url, dict(request, request_id='wrong'), self.cookie)[0], {'state': 'unknown'})
        _, other = self.patient('小宁')
        self.assertEqual(self.call(url, request, other)[0], {'state': 'unknown'})
        self.check_link(item, 410)
        self.consult('unbind')
        self.call(url, request, self.cookie, 401)

    def context(self, question, tools=(), patient=False, eid=None):
        with closing(connect(self.path)) as c:
            actor = Scope(c, None, 1) if patient else Scope(c, DOCTOR)
            messages, _ = evidence.prepare(actor, eid or self.eid, question, tools=tools)
            return json.loads(messages[-1]['content'])['当前资料']['系统记录']

    def test_f_only_verified_patient_can_read_stage_or_submit(self):
        item = self.create(allow_upload=True)
        for result in [self.check_link(item, 401, ''),
                       self.write(item, PDF, 401, upload=True, cookie=''),
                       self.write(item, {'answers': {'q1': 0}}, 401, cookie='')]:
            self.assertNotIn(SURVEY['title'], j(result))
            self.assertNotIn(SURVEY['question'], j(result))
        self.assertEqual(self.sql('SELECT count(*) FROM staged_file'), 0)
        self.check_link(item)
        self.consult('unbind')
        self.check_link(item, 410)
        self.write(item, PDF, 410, upload=True)
        self.assertIsNone(self.sql('SELECT submitted FROM task'))

    def test_b_same_plan_despite_wording_and_doctor_vs_patient_counts(self):
        self.consult('handoff', confirmed=True, question='复查要带纸质材料吗？')
        self.act('schedule_next', content='核对两份原件', due=day(1))
        for word in ['安排', '计划']:
            q = '下次随访' + word + '是什么？'
            for tools in ([], ['get_patient_journey']):
                self.assertIn('核对两份原件', j(self.context(q, tools)['个人随访安排']))
            self.assertIn('核对两份原件', self.consult('chat', content=q)['answer'])
        self.sql("UPDATE journey_state SET plan='旧缓存'")
        self.assertNotIn('旧缓存', j(self.context('下一次怎么安排')))
        for expected, state in [(1, '待处理'), (0, '已办结')]:
            facts = self.context('今天有多少待办？患者还要提交什么？')
            self.assertEqual(facts['医生待处理数'], expected)
            self.assertEqual(facts['患者待提交数'], 0)
            self.assertEqual(facts['医生待处理数'], sum(
                not t['resolved_at'] for t in self.doctor('workbench')['todos']))
            self.assertEqual(self.doctor('todo?id=1')['state'], state)
            if expected:
                self.act('complete', reason='线下核对过')
        task = self.create()
        self.assertEqual(self.context('还有什么待办')['患者待提交数'], 1)
        self.doctor('link-mark', dict(id=task['link_id'], action='forwarded'))
        self.assertTrue(self.doctor('workbench')['tasks'][0]['forwarded_at'])

    def test_e_report_and_reply_share_one_receipt_even_across_midnight(self):
        self.consult('handoff', confirmed=True, question='另一件事')
        self.act('public_reply', content='不要串入这条答复', visible_to_patient=True)
        q = '昨天的报告交上去了吗？医生回复了什么？'
        self.assertNotIn('不要串入', self.consult('chat', content=q)['answer'])
        item = self.create(allow_upload=True)
        fid = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(answers={'q1': 0}, files=[fid]))
        self.sql('UPDATE todo SET created=? WHERE id=2', day(-1) + ' 23:59:59')
        self.act('public_reply', id=2, content='次日确认原件', visible_to_patient=True)
        for value in (self.consult('chat', content=q), self.context(q, patient=True), self.context(q)):
            self.assertIn('次日确认原件', j(value))
            self.assertNotIn('不要串入', j(value))
        fid = self.consult('upload', **PDF)['id']
        self.consult('handoff', confirmed=True, question='第二份', files=[fid])
        self.act('public_reply', id=3, content='第二个答复', visible_to_patient=True)
        many = self.consult('chat', content='报告回复了吗')['answer']
        self.assertIn('哪一', many)
        self.assertNotIn('第二个答复', many)
        self.assertNotIn('次日确认原件', many)
        chosen = self.consult('chat', content='回执 2 的回复')['answer']
        self.assertIn('次日确认原件', chosen)
        self.assertNotIn('第二个答复', chosen)
        self.assertNotIn('不要串入', chosen)

    def test_a_c_doctor_entry_sources_revisions_and_private_scope(self):
        item = self.create(kind='report', title='术后复查')
        file = self.write(item, PDF, upload=True)['id']
        self.write(item, dict(files=[file], file_dates={str(file): day(-4)}))
        self.consult('handoff', confirmed=True, question='下次要带哪些纸质材料？', occurred=day(-2))
        self.act('public_reply', content='另一事项答复', visible_to_patient=True)
        self.act('public_reply', id=2, content='这次先核对原件', visible_to_patient=True)
        self.act('schedule_next', id=2, content='核对原件第二页', due=day(2))
        data = dict(eid=self.eid, content='已核对出院小结', occurred=day(-1), confirmed=True,
                    request_id='visit', source_document=1, todo=2)
        self.doctor('course-note', dict(data, confirmed=False), 400)
        row = self.doctor('course-note', data)
        self.assertEqual(self.doctor('course-note', data), row)
        self.doctor('course-note', dict(data, content='尝试重复请求改写'), 409)
        timeline = self.doctor('person?id=1')['timeline']
        for kind, when, category in [('随访记录', day(-1), '医生确认'), ('患者转交', day(-2), '患者自述'),
                                     ('报告', day(-4), '原始资料')]:
            event = next(x for x in timeline if x['kind'] == kind)
            self.assertEqual(event['at'][:10], when)
            self.assertEqual(event['registered'][:10], day())
            self.assertEqual(event['category'], category)
        note = next(x for x in timeline if x['kind'] == '随访记录')
        self.assertEqual(note['document'], row['id'])
        self.assertEqual(note['content'], data['content'])
        self.assertIn('张医生', note['author'])
        with closing(connect(self.path)) as c, c:
            doc = Scope(c, DOCTOR)
            doc_id, _ = care.save_note(doc, self.eid, '助手经医生核对的记录')
        notes = self.doctor('person?id=1')['timeline']
        self.assertTrue(any(x.get('document') == doc_id for x in notes))
        facts = self.context('最近病程变化、转交问题、医生记录及原始资料')
        for word in ['纸质材料', '已核对出院小结', '助手经医生核对的记录', '核对原件第二页', '未解析']:
            self.assertIn(word, j(facts))
        detail = self.doctor('todo?id=2')['course']
        self.assertIn('这次先核对原件', j(detail))
        self.assertNotIn('另一事项答复', j(detail))
        self.assertNotIn('RAW-PRIVATE', j([facts, detail]))
        corrected = dict(data, request_id='rev', previous=row['id'], content='已核对出院资料与页码')
        self.assertEqual(self.doctor('course-note', corrected)['version'], 2)
        self.doctor('course-note', dict(corrected, request_id='stale'), 409)
        self.assertNotIn(data['content'], j(self.context('近期病程变化')))
        self.assertIn(data['content'], j(self.doctor('person?id=1')['timeline']))
        new_eid, _ = self.patient('小宁')
        self.doctor('course-note', dict(data, eid=new_eid, request_id='cross'), 404)
        self.assertNotIn('纸质材料', j(self.context('近期病程变化、转交问题', eid=new_eid)))
        self.assertNotIn('已核对出院', j(self.context('最近病程、指标和资料', patient=True)))

    def test_b_monitoring_snapshot_missing_comparison_and_review(self):
        metric = dict(key='before', label='晨间自测', unit='mmol/L', type='number', enabled=1, position=1)
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[metric]))
        config = self.doctor('monitor-fields?eid=' + str(self.eid))
        first = self.create(kind='monitor', title='居家记录', fields=config)
        self.doctor('metrics-save', dict(ref=self.plan['ref'], metrics=[dict(metric, unit='新单位')]))
        self.doctor('followup-create', dict(eid=self.eid, confirmed=True, kind='monitor', fields=config), 409)
        self.assertEqual(self.check_link(first)['payload']['fields'][0]['unit'], 'mmol/L')
        reading = dict(key='before', observed=day(-2) + 'T08:01', value='6.1')
        for bad in [dict(reading, key='unknown'), dict(reading, value='inf'),
                    dict(reading, observed=day(1)), dict(reading, value=''), dict(reading, unit='篡改')]:
            self.write(first, {'readings': [bad]}, 400)
        self.write(first, {'readings': [dict(reading, observed=day(-1) + 'T07:50', value='5.9'), reading,
                                       dict(reading, observed=day(-3) + 'T08:00', value='', missing='当日未测')]})
        overview = self.doctor('overview?eid=' + str(self.eid))
        readings = overview['course']['readings']
        self.assertEqual([r['value'] for r in readings], ['5.9', '6.1', None])
        self.assertTrue(all(r['unit'] == 'mmol/L' and r['category'] == '患者自述' for r in readings))
        self.assertEqual(overview['observations'], [])
        self.assertEqual(len(self.doctor('workbench')['todos']), 1)
        facts = j(self.context('监测数据最近有什么变化？缺什么？'))
        for term in ['6.1', '5.9', 'mmol/L', '当日未测', '患者自述', day(-2), day(-1)]:
            self.assertIn(term, facts)
        edit = dict(eid=self.eid, id=readings[0]['id'], value='5.8', basis='电话核对抄录', confirmed=True,
                    request_id='check-value')
        other, _ = self.patient('小宁')
        self.doctor('reading-review', dict(edit, eid=other), 404)
        self.doctor('reading-review', dict(edit, confirmed=False), 400)
        saved = self.doctor('reading-review', edit)
        self.assertEqual(self.doctor('reading-review', edit), saved)
        self.doctor('reading-review', dict(edit, request_id='another'), 409)
        course = self.doctor('todo?id=1')['course']
        self.assertEqual(course['readings'][0]['category'], '医生确认')
        self.assertEqual(course['readings'][0]['value'], '5.8')
        self.assertIn('电话核对抄录', j(course))
        self.assertEqual(self.sql('SELECT value FROM reading WHERE id=?', readings[0]['id']), '5.9')
        timeline = self.doctor('person?id=1')['timeline']
        self.assertIn('5.9', j(timeline))
        self.assertIn('5.8', j(timeline))
        self.assertNotIn('电话核对抄录', j(self.context('监测指标记录', patient=True)))
