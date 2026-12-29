"""V37 每一项来源从文件版本出发，只能经本人审核产生一条可复用版本。"""
import tempfile
import unittest
from unittest.mock import patch

import consulting
import knowledge
import library
import model
import wiki
from catalog import j, scalar
from core import Fault, Scope
from m5_baseline import setup
from test_files import file_data

TOPIC = '复查凭据'
SAME = '核对清单的收件日期。'
ORIGINAL = '专科回单需要加盖门诊章。'
CHANGED = '专科回单无需加盖门诊章。'
ADDED = '附表应注明签发科室。'
OLD = f'# {TOPIC}\n\n{SAME}\n\n{ORIGINAL}'
NEW = f'# {TOPIC}\n\n{SAME}\n\n{CHANGED}\n\n{ADDED}'
ASK = '专科回单盖章有什么说明？'
VISIBLE = '请核对专科回单上的门诊章。'


class WikiCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='qa-wiki-')
        self.addCleanup(folder.cleanup)
        self.c, self.doc = setup(folder.name)
        self.addCleanup(self.c.close)
        self.patient = Scope(self.c, None, bound_member=self.doc.enrollment(1)['member'])

    def upload(self, value, name='收件.md', **kwargs):
        with self.c:
            return library.upload(self.doc, file_data(name, value, **kwargs))['ref']

    def changes(self, ref=None):
        return wiki.board(self.doc, {'ref': ref} if ref else {})['changes']

    def candidate(self, body, ref=None):
        return next(x for x in self.changes(ref) if x['body'] == body)

    def decide(self, row, action='adopt', **kwargs):
        req = dict(id=row['id'], revision=row['revision'], action=action, confirmed=True,
                   request_id=action + '-' + str(row['id']))
        with self.c:
            return wiki.review(self.doc, dict(req, **kwargs))

    def approved(self, ref):
        with self.c:
            return knowledge.save(self.doc, dict(
                request_id='original-approval', confirmed=True, review=True, kind='experience',
                title=TOPIC, body=ORIGINAL, applies='专科回单核对', exceptions='无', limits='指定门诊',
                keywords='专科回单、门诊章', source='复查凭据原文', origin=dict(ref=ref,version=1,page=1),
                approved=True, patient_title='回单提示', patient_body=VISIBLE, patient_source='门诊须知'))

    def consult(self):
        direct, pending = consulting.prepare(self.patient, 1, ASK, [])
        return direct or consulting.reply(pending, model.disabled('private'))


class TopicChanges(WikiCase):
    def test_incremental_added_duplicate_conflict_source_recheck_and_old_version(self):
        ref = self.upload(OLD)
        entry = self.approved(ref)
        self.assertEqual(self.consult()['answer'], VISIBLE)
        self.assertEqual(len(self.changes(ref)), 2)
        self.upload(NEW, replace=ref, head=1)
        rows_ = self.changes(ref)
        self.assertEqual({(r['kind'], r['body']) for r in rows_},
                         {('重复', SAME), ('冲突', CHANGED), ('新增', ADDED)})
        self.assertEqual({r['version'] for r in rows_}, {2})
        self.assertEqual(len({x['topic'] for x in rows_}), 1)
        self.assertEqual(scalar(self.c,'SELECT count(*) FROM wiki_topic'), 1)
        change = self.candidate(CHANGED)
        self.assertEqual(change['previous']['body'], ORIGINAL)
        self.assertEqual(change['previous']['version'], 1)
        self.assertEqual(change['impact'][0]['item'], entry['id'])
        self.assertIn('停用', change['impact'][0]['state'])
        self.assertNotIn(VISIBLE, j(self.consult()))
        self.assertNotIn(CHANGED, j(knowledge.select(self.doc, self.doc.enrollment(1), ASK)))
        self.assertTrue(self.consult()['transfer'])
        with self.assertRaises(Fault):
            self.decide(self.candidate(SAME))
        self.decide(change, 'reject')
        self.assertNotIn(VISIBLE, j(self.consult()))
        extra = self.candidate(ADDED)
        result = self.decide(extra, fields={'title':'复查附表', 'body': '附表需注明签发科室并核对日期。'})
        self.assertEqual(result, self.decide(extra, fields={'title':'复查附表', 'body':'附表需注明签发科室并核对日期。'}))
        with self.assertRaises(Fault):
            self.decide(extra, request_id='second-adoption')
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM knowledge_version WHERE item=?', result['item']), 1)
        version = knowledge.detail(self.doc, {'id':result['item']})['versions'][0]
        self.assertIsNone(version['patient'])
        self.assertEqual(version['origin']['ref'], ref)
        self.assertEqual(version['origin']['version'], 2)
        self.assertIn('签发科室', j(knowledge.select(self.doc, self.doc.enrollment(1), '复查附表需要什么？')))
        self.decide(self.candidate(ADDED), 'disable')
        history = wiki.history(self.doc, {})
        self.assertEqual([r['action'] for r in history],['已停用','已采纳','已拒绝'])
        self.assertTrue(all(r['ref'] == ref and r['version'] == 2 for r in history))
        with self.assertRaises(Fault):
            wiki.history(self.patient, {})
        self.assertNotIn('附表需注明', j(knowledge.select(self.doc, self.doc.enrollment(1), '复查附表')))
        self.assertIn(ORIGINAL, knowledge.detail(self.doc, entry)['versions'][0]['origin']['excerpt'])
        self.assertIn(VISIBLE, j(knowledge.detail(self.doc, entry)['versions'][0]))

    def test_cross_file_live_conflict_and_release_on_review(self):
        ref = self.upload(OLD)
        self.approved(ref)
        incoming = self.upload('# 复查凭据\n\n' + CHANGED, name='新版门诊.md')
        conflict = self.candidate(CHANGED, incoming)
        self.assertEqual(conflict['previous']['ref'], ref)
        self.assertEqual(conflict['kind'], '冲突')
        with patch.object(model, 'complete', side_effect=AssertionError):
            answer = self.consult()
            self.assertTrue(answer['transfer'])
            self.assertNotIn(VISIBLE, j(answer))
        self.assertEqual(knowledge.select(self.patient, self.doc.enrollment(1), ASK)['refs'], [])
        self.assertIn(ORIGINAL, j(knowledge.select(self.doc, self.doc.enrollment(1), ASK)))
        self.decide(conflict, 'reject')
        self.assertEqual(self.consult()['answer'], VISIBLE)

    def test_adoption_is_private_editable_and_cannot_smuggle_a_patient_grant(self):
        ref = self.upload(OLD)
        row = self.candidate(ORIGINAL)
        for changed in (dict(approved=True,patient_body=VISIBLE),dict(body='小桥的私人凭据'),dict(origin={'page':99})):
            with self.assertRaises(Fault):
                self.decide(row, fields=changed)
        approved = self.decide(row)
        self.assertTrue(approved['item'])
        self.assertIn(ORIGINAL, j(knowledge.select(self.doc, self.doc.enrollment(1), TOPIC)))
        self.assertNotIn(ORIGINAL, j(self.consult()))
        self.upload(NEW, replace=ref, head=1)
        self.assertIsNone(knowledge.detail(self.doc, {'id':approved['item']})['active'])

    def test_navigation_and_idempotent_refresh(self):
        ref = self.upload('# 复查凭据\n\n材料留存。\n\n## 取件窗口\n\n先确认签发科室。')
        topics = wiki.board(self.doc, {})['topics']
        self.assertEqual(len(topics), 2)
        self.assertTrue(all(t['links'] for t in topics))
        self.assertEqual({x['source_count'] for x in topics}, {1})
        before = self.changes(ref)
        with self.c:
            wiki.refresh(self.c, ref, 1)
        self.assertEqual(before, self.changes(ref))
        self.assertEqual(self.upload('# 复查凭据\n\n材料留存。\n\n## 取件窗口\n\n先确认签发科室。'), ref)
        with self.assertRaises(Fault):
            wiki.board(self.patient, {})
        with self.assertRaises(Fault):
            self.decide(before[0], confirmed=False)
        with self.c:
            library.set_state(self.doc, dict(ref=ref, action='disable', head=1))
        self.assertFalse(self.changes(ref))
        with self.assertRaises(Fault):
            self.decide(before[0])

    def test_table_context_numbers_units_and_negation(self):
        first = '# 材料数量\n\n| 材料 | 数量 |\n|---|---|\n| 正本 | 3 份 |\n\n[^1]: 无章时不收。'
        ref = self.upload(first)
        self.upload(first.replace('3 份','2 份'), replace=ref, head=1)
        rows_ = self.changes(ref)
        table = next(x for x in rows_ if '2 份' in x['body'])
        self.assertEqual(table['kind'], '冲突')
        self.assertIn('材料 | 数量', table['body'])
        self.assertIn('3 份', table['previous']['body'])
        self.assertIn('不收', j(rows_))


    def test_explicit_manual_rule_and_versioned_source_conflict_prevent_release(self):
        with self.c:
            k = knowledge.save(self.doc, dict(request_id='plain', confirmed=True, review=True, kind='experience',
                  title='门诊专科回单', body=ORIGINAL, applies='专科回单', exceptions='无', limits='仅核对',
                  keywords='专科回单、盖章', source='医生记录', approved=True, patient_title='专科回单',
                  patient_body=VISIBLE, patient_source='纸质说明'))
        self.assertEqual(self.consult()['answer'], VISIBLE)
        self.upload('# 专科盖章要求\n\n' + CHANGED)
        conflict = self.candidate(CHANGED)
        self.assertEqual(conflict['kind'],'冲突')
        self.assertIn(ORIGINAL, j(conflict['impact']))
        self.assertNotIn(VISIBLE, j(self.consult()))
        doctor = knowledge.select(self.doc, self.doc.enrollment(1), ASK)
        self.assertTrue(doctor['conflict'])
        self.assertNotIn(CHANGED, j(doctor))
        with self.assertRaises(Fault):
            self.decide(conflict)
        self.decide(conflict, reason='仅用于线上核对', fields=dict(applies='门诊线上让医生核对'))
        self.assertNotIn(VISIBLE, j(self.consult()))
        self.assertEqual(knowledge.detail(self.doc,k)['active'], 1)

    def test_topic_revision_stays_on_one_topic_after_renaming_and_upload(self):
        ref = self.upload(OLD)
        topic = wiki.board(self.doc,{})['topics'][0]
        args = dict(id=topic['id'],revision=topic['revision'],title='门诊复查凭据',
                    request_id='rename-topic',confirmed=True)
        with self.c:
            wiki.rename(self.doc, args)
        with self.assertRaises(Fault), self.c:
            wiki.rename(self.doc, dict(args,request_id='stale'))
        self.upload(NEW, replace=ref, head=1)
        topics = wiki.board(self.doc,{})['topics']
        self.assertEqual([x['title'] for x in topics], ['门诊复查凭据'])
        with self.assertRaises(Fault):
            self.decide(self.candidate(ADDED), fields={'title': []})


    def test_qualified_note_server_preserves_original_and_no_free_body_from_model(self):
        ref = self.upload('# 核对资料\n\n清晰的报告无需重复上传。\n\n## 例外\n\n外院材料须先核对盖章。')
        row = self.candidate('清晰的报告无需重复上传。')
        cfg = dict(provider='local',deployment_mode='private')
        result = j({'类别':'个人经验','标题':'材料留存','适用':'复查前核对材料'})
        with patch.object(model, 'complete', return_value=(result, {})) as llm:
            suggestion = wiki.proposal(self.doc, row, cfg)
            self.assertIn('外院材料须先核对盖章。',j(llm.call_args.args[0]))
            self.assertNotIn('小桥', j(llm.call_args.args[0]))
            self.assertEqual(suggestion['mode'],'AI 整理')
            fields = suggestion['fields']
            self.assertEqual(fields['body'],row['body'])
            self.assertIn('外院',fields['exclude'])
            self.assertIn('外院材料',fields['exceptions'])
            self.assertEqual(self.candidate(row['body'])['state'],'待审核')
            with patch.object(model,'complete',side_effect=AssertionError):
                self.assertEqual(wiki.proposal(self.doc, row, dict(cfg,deployment_mode='cloud'))['mode'],'原文整理')
            with self.assertRaises(Fault):
                self.decide(row,fields=dict(exceptions='无',exclude=''))
            def disable(*args, **kwargs):
                with self.c:
                    library.set_state(self.doc,dict(ref=ref,action='disable'))
                return result, {}
            llm.side_effect = disable
            with self.assertRaises(Fault):
                wiki.proposal(self.doc, row, cfg)

    def test_source_is_never_replaced_by_model_or_unmatched_new_title(self):
        self.upload(OLD)
        row = self.candidate(ORIGINAL)
        with patch.object(model, 'complete',return_value=(j(dict(标题='小桥',类别='个人经验',适用='私人')),{})):
            answer = wiki.proposal(self.doc,row,dict(deployment_mode='private',provider='local'))
            self.assertEqual(answer['mode'],'原文整理')
            self.assertNotIn('小桥', j(answer))
        self.assertFalse(scalar(self.c,'SELECT count(*) FROM wiki_action'))
        self.assertFalse(scalar(self.c,'SELECT count(*) FROM knowledge_version WHERE origin_ref=?',row['ref']))
