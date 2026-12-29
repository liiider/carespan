import json
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import chat
import evidence
import model
import workspace
from catalog import CATALOG, PRIVATE, j, read, scalar
from care import dispatch, overview, submission
from core import Fault


class ContextCase(unittest.TestCase):
    def setUp(self):
        self.c = workspace.memory()
        self.addCleanup(self.c.close)
        self.doc, self.patient = workspace.demo_scopes(self.c)

    def turn(self, actor, question, prior=()):
        items = [{'who': 'user', 'content': q} for q in prior]
        messages, refs = evidence.prepare(actor, 1, question, items)
        data = json.loads(messages[-1]['content'])['当前资料']
        return data['系统记录'], j(data['参考摘录']), refs


class Tools(ContextCase):
    def test_survey_context_is_scoped_to_role_and_submission(self):
        q = '仅核对体验问卷的档案，提交了几次，选了什么？'
        doctor, _, _ = self.turn(self.doc, q)
        patient, _, links = self.turn(self.patient, q)
        for data in (doctor, patient):
            self.assertEqual(data['提交次数'], 1)
            self.assertEqual(len(data['档案摘要']), 2)
            self.assertEqual(data['最近填答记录'][0]['作答'][0]['选择'], '能看清')
        self.assertEqual({d['来源类型'] for d in doctor['档案详情']}, {'questionnaire', 'task_record'})
        self.assertIn('需要更大字体', j(doctor))
        self.assertNotIn('档案详情', patient)
        self.assertNotIn('需要更大字体', j(patient))
        self.assertFalse(links)

    def test_general_assistant_only_offers_shared_sources(self):
        def select(q, previous, tools):
            self.assertEqual(set(tools), {'get_program_guideline', 'search_health_articles', 'search_knowledge_base'})
            return {'names': []}
        self.assertEqual(chat.plan_reads(self.doc, None, '有哪些管理方案？', [], select), {'names': []})

    def test_tool_events_are_real_scoped_and_replay_does_not_read_again(self):
        def select(q, previous, names):
            self.assertNotIn('虚构成员小桥', q)
            self.assertIn('get_record_entry', names)
            return {'names': ['get_record_entry']}

        def reply(messages, write):
            self.assertNotIn('虚构成员小桥', j(messages))
            write('已核对')
            return '已核对', {'end': 'stop'}
        with self.c:
            conv = chat.new_thread(self.doc, {'eid': 1})
        req = {**conv, 'content': '虚构成员小桥，请核对体验问卷的档案和选择', 'request': 'r1'}
        events = []
        chat.respond(self.doc, req, lambda k, v: events.append((k, v)), reply, select)
        tools = events[-1][1]['context']['tools']
        self.assertEqual([v['name'] for k, v in events if k == 'tool_start'],
                         ['get_patient_profile', 'get_record_entry', 'get_record_entry'])
        self.assertEqual([v for k, v in events if k == 'tool_end'], tools)
        self.assertEqual([v['seq'] for v in tools], [1, 2, 3])
        self.assertTrue(all('duration_ms' in t and not t['error'] for t in tools))
        seen = []
        chat.respond(self.doc, req, lambda k, v: seen.append(k), reply, lambda *a: self.fail('重复查询'))
        self.assertEqual(seen, ['delta', 'done'])
        saved = chat.thread(self.doc, conv)
        self.assertEqual(saved['messages'][-1]['context']['tools'], tools)
        with self.assertRaises(Fault):
            chat.thread(self.patient, conv)
        with self.c:
            other = chat.new_thread(self.patient, {'eid': 1})
        events.clear()
        chat.respond(self.patient, {**other, 'content': '这份问卷选了什么？', 'request': 'p1'},
                     lambda k, v: events.append((k, v)), reply, lambda *a: self.fail('患者不调用医生工具'))
        self.assertEqual([k for k, v in events], ['delta', 'done'])
        self.assertNotIn('tools', events[-1][1]['context'])

    def test_model_cannot_pick_another_patient_or_execute_an_operation(self):
        def tool(name, arguments='{}'):
            return {'function': {'name': name, 'arguments': arguments}}

        class Response:
            @staticmethod
            def read():
                return j({'choices': [{'message': {'tool_calls': [
                    tool('get_patient_profile', '{"patient_id":999}'), tool('dispatch'), tool('read'),
                    tool('get_patient_profile', []), tool('get_patient_profile', None),
                    tool('get_program_guideline'), tool('get_program_guideline')
                ]}}]})

        @contextmanager
        def safe(cfg, spec, timeout):
            self.assertFalse(spec['stream'])
            self.assertEqual(len(spec['tools']), 2)
            yield Response()

        with patch.object(model, 'connection', safe):
            output = model.select_tools('只核对', [], {'get_patient_profile': '查档案',
                                                     'get_program_guideline': '查本次方案'}, cfg={'model': 'test'})
        self.assertEqual(output['names'], ['get_program_guideline'])
        self.assertNotIn('999', j(output))
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM task'), 1)


class ExtendedContext(ContextCase):
    @classmethod
    def setUpClass(cls):
        questions = PRIVATE / 'context-20261222' / 'questions.json'
        if not CATALOG.is_file() or not questions.is_file():
            raise unittest.SkipTest('需要扩展资料库及其问题集')
        cls.q = read(questions)

    def test_patient_stage_projection_and_history(self):
        facts, src, links = self.turn(self.patient, self.q['P1'])
        self.assertNotIn('方案阶段顺序', facts)
        self.assertNotIn('不可手术局部晚期', src)
        self.assertFalse(links)
        facts, src, _ = self.turn(self.patient, self.q['P2'], [self.q['P1']])
        self.assertIn('LDCT 早诊早治', src)
        self.assertIn('间隔 1 年', src)
        self.assertNotIn('降低肺癌死亡率', src)
        self.assertNotIn('进入条件', src)
        self.assertNotIn('转换条件与预期结局', src)
        self.assertNotIn('术后辅助治疗', src)
        self.assertNotIn('随访与长期管理', src)
        self.c.execute('UPDATE enrollment SET stage=6')
        facts, src, _ = self.turn(self.patient, self.q['P5'])
        self.assertIn('术后辅助治疗', src)
        self.assertEqual(len(json.loads(src)), 1)
        self.assertIn('阶段 6', json.loads(src)[0]['来源'])
        self.assertEqual(facts['任务统计']['已完成总数'], 1)
        self.c.execute('UPDATE enrollment SET stage=NULL')
        _, src, _ = self.turn(self.patient, self.q['P5'])
        for key in ('随访与长期管理', '随访安排', '评估与监测'):
            self.assertIn(key, src)

    def test_missing_section_is_distinct_from_personal_status_and_stage_title(self):
        history = [{'who': 'user', 'content': self.q['P1']}]

        def details():
            msgs, _ = evidence.prepare(self.patient, 1, self.q['P2'], history)
            return json.loads(msgs[-1]['content'])['当前资料']

        self.assertEqual(set(details()['缺失的方案栏目']), {'进入条件', '转换条件与预期结局'})
        self.c.execute("UPDATE stage SET body='',sections='[]' WHERE ref='P05' AND ver=1 AND position=1")
        projected = details()
        self.assertEqual(projected['上轮用户点名的阶段序号'], [2, 7, 11])
        self.assertEqual(projected['参考摘录'], '未提供')
        self.assertEqual(projected['缺失的方案栏目'], {h: '未查到' for h in
                         ['阶段目标', '进入条件', '随访安排', '转换条件与预期结局']})
        self.assertIn('高危人群筛查', projected['系统记录']['当前阶段'])
        self.assertIn('个人随访安排', projected['系统记录'])

    def test_records_are_scoped_and_deduplicated(self):
        facts, _, _ = self.turn(self.patient, self.q['P3'])
        self.assertEqual(len(facts['档案摘要']), 2)
        self.assertEqual(facts['提交次数'], 1)
        for word in ('能看清', '填答记录'):
            self.assertIn(word, j(facts))
        self.assertEqual(facts['最近填答记录'][0]['任务类型'], 'questionnaire')
        self.assertEqual(facts['最近填答记录'][0]['任务状态'], 'completed')
        self.assertEqual(facts['档案摘要说明']['正式文档类型'], '未查到')
        self.assertNotIn('来源类型', j(facts))
        for word in ('task_record', '需要更大字体', '旅程版本', '推荐条数'):
            self.assertNotIn(word, j(facts))
        facts, _, _ = self.turn(self.patient, self.q['P6'])
        for word in ('需要更大字体', '旅程版本', '推荐条数'):
            self.assertNotIn(word, j(facts))
        facts, _, _ = self.turn(self.doc, self.q['D2'])
        self.assertIn('需要更大字体', j(facts))
        self.assertIn('questionnaire', j(facts))
        self.assertIn('task_record', j(facts))
        self.assertEqual(facts['提交次数'], 1)
        self.assertNotIn('旅程版本', facts)
        facts, _, _ = self.turn(self.doc, self.q['D1'])
        self.assertEqual((facts['旅程版本'], facts['方案版本'], facts['推荐条数']), ('v7', 'v1', 3))
        self.assertNotIn('需要更大字体', j(facts))
        self.assertNotIn('最近填答记录', facts)
        before = overview(self.doc, {'eid': 1})
        task = dispatch(self.doc, dict(eid=1, kind='survey', title='睡眠反馈', question='睡得好吗？',
                                       options=['好', '一般'], confirmed=True))
        submission(self.patient, dict(id=task['id'], answers={'q1': 0}))
        after = overview(self.doc, {'eid': 1})
        self.assertEqual(after['journey'], before['journey'])
        self.assertEqual(after['enrollment']['stage'], before['enrollment']['stage'])
        self.assertEqual(self.turn(self.doc, self.q['D1'])[0]['旅程版本'], 'v7')
        self.c.execute("DELETE FROM job WHERE kind='旅程更新'")
        self.assertEqual(self.turn(self.doc, self.q['D1'])[0].get('旅程版本'), 'v7')
        self.c.execute('DELETE FROM journey_state WHERE eid=1')
        self.assertEqual(self.turn(self.doc, self.q['D1'])[0]['旅程版本'], '未查到')

    def test_source_selection_by_role_and_revision(self):
        self.assertEqual(self.turn(self.patient, self.q['P4'])[1], j('未提供'))
        _, src, refs = self.turn(self.doc, self.q['D3'])
        self.assertIn('本文内容依据本项目', src)
        self.assertIn('糖尿病医学营养治疗', src)
        self.assertEqual({(x['ref'], str(x['place'])) for x in refs if x['kind'] == 'literature'},
                         {('L01', '2'), ('L01', '17')})
        self.assertEqual({r['kind'] for r in refs}, {'article', 'literature'})
        dispatch(self.doc, dict(eid=1, kind='article', confirmed=True, ref='A01', ver=1))
        self.c.execute("UPDATE edition SET content='不应使用新正文' WHERE ref='A01'")
        data = self.turn(self.patient, self.q['P4'])[1]
        self.assertIn('本文内容依据本项目', data)
        self.assertNotIn('不应使用新正文', data)

    def test_many_stages_referral_and_changed_ordinals(self):
        _, src, refs = self.turn(self.doc, self.q['D4'])
        self.assertEqual([int(r['place']) for r in refs], [1, 2, 7, 11])
        self.assertIn('进入条件', src)
        for pos in [2, 7, 11]:
            parts = scalar(self.c, "SELECT sections FROM stage WHERE ref='P05' AND ver=1 AND position=?", pos)
            self.assertIn(json.loads(parts)[0]['text'], src)
        for mid, expect in [(7, [5, 6]), (10, [8, 9])]:
            previous = self.q['D4'].replace('第7', f'第{mid}')
            _, src, refs = self.turn(self.doc, self.q['D5'], [previous])
            self.assertEqual([int(r['place']) for r in refs], expect)
            self.assertIn('阶段目标', src)
        self.assertFalse(self.turn(self.doc, self.q['D5'])[2])

    def test_new_version_does_not_replace_this_local_enrollment(self):
        self.c.execute("INSERT INTO version(ref,ver,label,title) VALUES('P05',2,'v2','新名称')")
        self.c.execute("INSERT INTO stage VALUES('P05',2,1,'新阶段','新版正文',?)",
                       (j([dict(heading='随访安排', text='新版正文')]),))
        self.c.execute("UPDATE program SET current=2 WHERE ref='P05'")
        for actor in (self.doc, self.patient):
            facts, src, _ = self.turn(actor, '核对当前阶段的随访安排原文')
            self.assertEqual(facts['方案版本'], 'v1')
            self.assertIn('间隔 1 年', src)
            self.assertNotIn('新版正文', src)
