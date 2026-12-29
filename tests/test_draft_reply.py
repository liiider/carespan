"""用独立的材料角标、扫码与计时记录检查起草，不预置评阅题。"""
from copy import deepcopy
import json
import tempfile
import unittest
from unittest.mock import patch

from catalog import j
import care
import comparison
from core import day
import draft_context as context
import draft_reply
import knowledge
from m5_baseline import NOTE, NOTE_TITLE, POINTED, setup, upload
import model

LOCAL = dict(provider='local', deployment_mode='private', model='clinical-qa', max_tokens=768)
QUESTION = '按我的扫码习惯向新患者补问两件事，写一条回复。'
RULE = '先询问能否辨认扫码角标，然后单独请对方确认联络方式。'
REQUEST = '请问扫码的角标能看清吗？\n方便确认您的联络方式吗？'


class DraftReply(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='qa-communication-')
        self.addCleanup(folder.cleanup)
        self.c, self.doc = setup(folder.name)
        self.addCleanup(self.c.close)
        with self.c:
            knowledge.save(self.doc, dict(request_id='check-scan', kind='experience', title='扫码核对', body=RULE,
                keywords='扫码、角标', source='日常记录', applies='与本人核对收到的凭据', exceptions='无',
                limits='不要求补交', confirmed=True, review=True))
            upload(self.doc, '旧扫码教材', '归档之前需要人工核对。扫码角标仅作参考。')
        self.meta = dict(end='stop', first_ms=200, prompt_tokens=600, completion_tokens=100)

    def generate(self, view, reply=REQUEST, eid=1, **edits):
        content = dict(reply=reply, summary='联系对方，先核对是否可辨认。', plan='下次核对凭据的清晰程度。')
        with patch.object(model, 'complete', return_value=(j(dict(content, **edits)), self.meta)) as api:
            result = context.generate(self.doc, eid, view, LOCAL)
        return result, api

    def test_automatic_receipt_uses_current_submission_not_other_records(self):
        for eid, todo in [(1, 1), (2, 3)]:
            with self.subTest(eid=eid):
                view = context.collect(self.doc, eid, todo, QUESTION)
                original = deepcopy(view)
                reply, api = self.generate(view, eid=eid)
                payload = j(api.call_args.args[0])
                self.assertEqual(api.call_count, 1)
                self.assertNotIn('旧扫码教材', payload)
                self.assertNotIn('旧扫码教材', j(view['sources']))
                self.assertIn(RULE, payload)
                self.assertNotIn('小桥', payload)
                self.assertNotIn('先说已核实的内容。', reply['reply'])
                self.assertNotIn(RULE, reply['reply'])
                self.assertNotIn('5.9', payload)
                self.assertEqual(reply['mode'], 'private')
                self.assertIn('已收到', reply['reply'])
                self.assertIn(REQUEST, reply['reply'])
                self.assertEqual(view, original)
                if eid == 1:
                    self.assertIn('1 份报告', reply['reply'])
                else:
                    self.assertIn('晨间自测记录', reply['reply'])
                    self.assertNotIn('报告', reply['reply'])
                self.assertIn('_format', api.call_args.kwargs['cfg'])
                self.assertNotIn('_format', LOCAL)

    def test_controlled_comparison_keeps_the_same_prefix_and_prompts(self):
        views = comparison.controlled(self.doc, 2, 3, QUESTION)
        results = []
        for view in views.values():
            reply, api = self.generate(view, eid=2)
            results.append((reply, api.call_args.args[0], api.call_args.kwargs['cfg']))
        b, c = results
        self.assertEqual(b[0]['reply'], c[0]['reply'])
        self.assertEqual(b[1][0], c[1][0])
        self.assertEqual(b[2], c[2])
        self.assertNotIn(RULE, j(b))
        self.assertIn(RULE, j(c))
        self.assertEqual(b[0]['mode'], 'private')
        for name in ('业务事实', '患者可读说明'):
            self.assertEqual(json.loads(b[1][-1]['content'])[name], json.loads(c[1][-1]['content'])[name])

    def test_focused_message_excludes_another_open_question_but_allows_deliberate_history(self):
        view = context.collect(self.doc, 1, 1, QUESTION)
        actual, api = self.generate(view)
        self.assertEqual(actual['mode'], 'private')
        payload = j(api.call_args.args[0])
        self.assertNotIn('还需要再交一遍', payload)
        self.assertFalse(view['facts']['未解决事项'])
        self.assertNotIn(2, [x['id'] for x in view['sources'] if x['kind'] == 'todo'])
        self.assertIn('复查资料核对', payload)
        self.assertIn('请保留原件', payload)
        prior = context.collect(self.doc, 1, 1, '请结合未解决事项和近期病程起草回复。')
        _, api = self.generate(prior)
        self.assertIn('还需要再交一遍', j(api.call_args.args[0]))
        current = context.collect(self.doc, 1, 2, QUESTION)
        self.assertTrue(current['facts']['本次关联的历史报告'])
        self.assertIn('还需要再交一遍', j(current['facts']['本次待办']))

    def test_review_note_continues_through_the_last_limitation(self):
        limit = '末条说明：两种凭据不可相互替代。'
        with self.c:
            care.confirm_note(self.doc, dict(eid=1, todo=1, occurred=day(), confirmed=True,
                  content='仔细核对。'*330+limit, basis='核对两张凭据', request_id='read-end'))
        view = context.collect(self.doc, 1, 1, QUESTION)
        _, api = self.generate(view)
        self.assertIn(limit, j(api.call_args.args[0]))
        self.assertIn(limit, j(view['sources']))

    def test_doctors_explicit_follow_up_has_priority_over_background_topics(self):
        view = context.collect(self.doc, 1, 2, QUESTION)
        actual, api = self.generate(view)
        prompt = json.loads(api.call_args.args[0][-1]['content'])
        self.assertEqual(actual['mode'], 'private')
        self.assertEqual([x['正文'] for x in prompt['本次沟通做法']], [RULE])
        self.assertIn('已交材料不重复催收', j(prompt['其他参考']))
        self.assertIn('上次的清单', j(prompt['业务事实']))
        self.assertIn('已收到您的问题', actual['reply'])
        self.assertNotIn('已收到您提交的 1 份报告', actual['reply'])

    def test_ordered_steps_dont_detach_the_action_from_its_condition(self):
        view = context.collect(self.doc, 1, 1, QUESTION)
        method = next(x for x in view['knowledge'] if x['body'] == RULE)
        def actions(body):
            method['body'] = body
            _, api = self.generate(view)
            prompt = json.loads(api.call_args.args[0][-1]['content'])
            self.assertIn(body, j(prompt['本次沟通做法']))
            return prompt['需要逐项表达的动作（不照抄）']
        self.assertEqual(actions(RULE), [[1, '先询问能否辨认扫码角标，'], [2, '然后单独请对方确认联络方式。']])
        for condition in ('若对方刚刚领到凭据，', '只有在角标不全时，', '当凭据有两份时，'):
            body = condition+RULE
            self.assertEqual(actions(body), [[1, body]])

    def test_unit_review_keeps_patient_and_corrected_readings_distinct(self):
        view = context.collect(self.doc, 2, 3, '请给患者拟一段监测读数单位的核对问题。')
        reply, api = self.generate(view, '请再看一下数值和单位，和记录本一致吗？', eid=2)
        self.assertEqual(reply['mode'], 'private')
        prompt = json.loads(api.call_args.args[0][-1]['content'])
        self.assertIn('未测原因', prompt['已经核实，不再追问或写进计划'])
        self.assertIn('外出未带仪器', j(prompt['业务事实']))
        self.assertIn('计量单位及来源', prompt['已经放在回复开头，不再重复'])
        for value in ('6.1 mmol/L', '5.8 mmol/L', '订正', '单位来源'):
            self.assertIn(value, reply['reply'])
        for value in ('5.9', '未测 · 0', '外出未带仪器', '档案 3', '内部'):
            self.assertNotIn(value, reply['reply'])
        deliberate = context.collect(self.doc, 2, 3, '请向对方追问漏测那天的具体情况。')
        _, api = self.generate(deliberate, '那天的情况您方便再说一下吗？', eid=2)
        self.assertNotIn('已经核实，不再追问或写进计划', j(api.call_args.args[0]))
        for message in ('您上次为什么没有测量？', '方便确认未测原因吗？', '您是否注明了未测量的原因？',
                        '6.1 mmol/L 与 5.8 mmol/L 是否一致？'):
            self.assertEqual(self.generate(view, message, eid=2)[0]['mode'], 'records')
        self.assertEqual(self.generate(view, '6.1 mmol/L 和 5.8 mmol/L 与记录本是否一致？', eid=2)[0]['mode'], 'private')
        self.assertEqual(self.generate(deliberate, '方便确认未测原因吗？', eid=2)[0]['mode'], 'private')

    def test_draft_is_not_a_publication_and_invalid_facts_are_not_silently_repaired(self):
        view = context.collect(self.doc, 1, 1, QUESTION)
        for unsafe in (RULE, '已收到 3 份报告，所以齐全了。', '建议您停药。', '请明天挂号。', '已核对完毕，可以不用带了。',
                       '请再上传。', '麻烦您携带原件来门诊。', '需要您提供报告原件。', '请前往门诊。',
                       '通常通过超声检查来确认。', '建议您咨询专科并确认检查方法。'):
            with self.subTest(unsafe=unsafe):
                result, _ = self.generate(view, unsafe)
                self.assertEqual(result['mode'], 'records')
                self.assertNotIn(unsafe, result['reply'])
        self.assertEqual(self.c.execute('SELECT count(*) FROM assist_draft').fetchone()[0], 0)

    def test_named_files_still_use_independent_patient_wording(self):
        with self.c:
            upload(self.doc, NOTE_TITLE, NOTE)
        view = context.collect(self.doc, 1, 2, POINTED+'请按我的习惯起草。')
        self.assertIn(NOTE, j(view['sources']))
        with patch.object(model, 'complete', return_value=(j(dict(summary='只核对原件。', reference=1,
                                plan='下次核对清单。')), self.meta)) as api:
            result = context.generate(self.doc, 1, view, LOCAL)
        self.assertIn(NOTE, j(api.call_args.args[0]))
        self.assertEqual(result['mode'], 'private')
        self.assertIn(view['patient'][0]['body'], result['reply'])
        self.assertNotIn('青栎签', result['reply']+result['plan'])

    def test_transferred_request_without_an_approved_list_cannot_invent_items(self):
        view = context.collect(self.doc, 1, 2)
        view['patient'] = []
        view['facts']['本次待办']['患者转交原话'] = '其他医院做的，去之前需要准备什么材料？'
        reply = '已收到您的问题，具体要求还需向医生核实。'
        result, api = self.generate(view, reply)
        self.assertEqual(result['mode'], 'private')
        self.assertIn('没有可直接答复的适用清单', api.call_args.args[0][0]['content'])
        self.assertIn('具体材料要求还需医生核对', context.fallback(view)['reply'])
        gap = '关于复查需要携带的材料，具体要求还需医生进一步核实。'
        self.assertEqual(self.generate(view, gap)[0]['mode'], 'private')
        for message in ('需要带身份证。', '请提供病历本。', '不必再交原件。', '请您准备好所有化验单。',
                        '举例如下：报告、证明。', '建议带上相关证明。', '请您补交材料。',
                        '关于复查需要携带的材料，请带上报告。', gap+'请携带材料。', gap+'请耐心等待。',
                        '我们会尽快给您回复。', '医生稍后联系您。', '我会马上回电。'):
            with self.subTest(message=message):
                self.assertEqual(self.generate(view, message)[0]['mode'], 'records')
                self.assertEqual(self.generate(view, reply, plan=message)[0]['mode'], 'records')

    def test_measurement_values_must_match_unit_and_receipt_in_both_visible_fields(self):
        view = context.collect(self.doc, 2, 3, '请给患者拟一段监测读数单位的核对问题。')
        for value in ('6.1 mg/dL', '6 mmol/L', '6.1 mmol/kg', '5.9', '220 mmHg', '5.8%'):
            with self.subTest(value=value):
                reply, _ = self.generate(view, '本次读数为'+value+'。', eid=2)
                self.assertEqual(reply['mode'], 'records')
                plan, _ = self.generate(view, eid=2, plan='下次核对'+value+'的读数。')
                self.assertEqual(plan['mode'], 'records')
        for text in ('请再核实读数 6.1 mmol/L。', '1. 请您核对时间。\n2. 再看看计量单位。'):
            self.assertEqual(self.generate(view, text, eid=2)[0]['mode'], 'private')
        for text in ('您测得 999 吗？', '数值为200。', '请核对读数：7', '后一次已订正为 9。', '读数分别为6.1、999。'):
            self.assertEqual(self.generate(view, text, eid=2)[0]['mode'], 'records')

    def test_no_list_and_only_tone_cannot_author_material_requirements(self):
        view = context.collect(self.doc, 1, 2)
        view['knowledge'] = [x for x in view['knowledge'] if x['category'] == 'preference']
        view['patient'] = []
        view['sources'] = [x for x in view['sources'] if x['kind'] not in ('literature', 'personal')]
        view['facts']['本次待办']['患者转交原话'] = '别家提交的材料如何准备？'
        def check(data):
            with patch.object(model, 'complete', return_value=(j(data),self.meta)) as fn:
                output = context.generate(self.doc, 1, view, LOCAL)
            self.assertEqual(fn.call_args.kwargs['cfg']['_format']['json_schema']['name'], 'draft_check')
            return output
        for action, (reply, plan) in draft_reply.CHECKS.items():
            result = check(dict(summary='需要核实适用要求。', check=action))
            self.assertEqual((result['mode'], result['reply'], result['plan']), ('private', reply, plan))
            self.assertTrue(result['metrics']['check_only'])
        for extra in ({'check': '自定要求'}, {'check': 1}, {'check':'核实清单','reply':'请带报告。'},
                      {'reply': '已收到。', 'plan': '其他计划'}):
            result = check(dict(summary='待核实。', **extra))
            self.assertEqual(result['mode'], 'records')
            self.assertNotIn('请带报告', result['reply'])
        self.assertFalse(draft_reply.check_only(dict(view, question=QUESTION), LOCAL))
        self.assertFalse(draft_reply.check_only(dict(view, patient=[{}]), LOCAL))
        self.assertFalse(draft_reply.check_only(dict(view, conflict=True), LOCAL))

    def test_opening_deduplicates_only_identical_receipt_meanings(self):
        view = context.collect(self.doc, 1, 1, QUESTION)
        for message in ['已收到您提交的 1 份报告。', '您好，已收到您提交的报告。', '您好！我们已经收到您的报告。']:
            result, _ = self.generate(view, message+REQUEST)
            self.assertEqual(result['mode'], 'private')
            self.assertEqual(result['reply'].count('收到'), 1)
            self.assertIn('1 份报告', result['reply'])
            self.assertIn(REQUEST, result['reply'])
        result, _ = self.generate(view, '目前只收到了登记表，其他内容还需核对。'+REQUEST)
        self.assertIn('目前只收到了登记表', result['reply'])
        for salutation in ('您好！', '您，', '您。'):
            result, _ = self.generate(view, salutation+REQUEST)
            self.assertTrue(result['reply'].endswith('\n'+REQUEST))
        specific = '您昨天留存的凭据现在还在吗？'
        self.assertIn(specific, self.generate(view, specific)[0]['reply'])
        result, _ = self.generate(view, '已收到您提交的 1 份报告。')
        self.assertEqual(result['mode'], 'records')

    def test_values_not_summarized_for_an_ambiguous_or_incomplete_series(self):
        view = context.collect(self.doc, 2, 3, '给患者拟一段读数核对问题。')
        for condition in ('precision', 'unit', 'ambiguous', 'missing', 'overflow'):
            facts = deepcopy(view['facts'])
            a, b = (x for x in draft_reply.current_readings(facts) if x['记录'] is not None)
            if condition == 'precision':
                a['测量时间'] = b['测量时间'][:10]
            if condition == 'unit':
                a['单位'] = b['单位'] = '不可展示\n停药'
            if condition == 'ambiguous':
                a['测量时间'] = b['测量时间']
            if condition == 'missing':
                skipped = next(x for x in draft_reply.current_readings(facts) if x['未测原因'])
                skipped['测量时间'] = b['测量时间']
            if condition == 'overflow':
                facts['监测序列'].extend([dict(a, 回执=999)]*24)
            lead = draft_reply.opening(facts, view['question'])
            self.assertNotIn('不可展示', lead)
            self.assertNotIn('6.1', lead)
            if condition in ('ambiguous', 'precision', 'missing', 'overflow'):
                reply, api = self.generate(dict(view, facts=facts), '请您确认记录是否为 6.1 mmol/L。', eid=2)
                self.assertEqual(reply['mode'], 'records')
                self.assertIn('监测缺口', j(api.call_args.args[0]))
                self.assertNotIn('6.1', j(api.call_args.args[0]))
