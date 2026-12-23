import base64
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import care
import library
import programs
import workspace
from catalog import CATALOG, ROOT, checksum, connect, read, rows, scalar
from core import DEMO_MOBILE, Fault, Scope, auth, day, owner_for, phone_owner


class WorkspaceTest(unittest.TestCase):
    initial = 'joined'

    def setUp(self):
        self.db = workspace.memory(self.initial)
        self.addCleanup(self.db.close)
        self.doc, self.patient = workspace.demo_scopes(self.db)
        self.ref = self.doc.enrollment(1)["program"]
        self.other = Scope(self.db, phone_owner('13000000002'))

    def count(self, table):
        return scalar(self.db, 'SELECT count(*) FROM ' + table)

    def insert_task(self, kind='survey', **kwargs):
        return care.dispatch(self.doc, {**care.EXPERIENCE, 'kind': kind, 'eid': 1,
                                         'confirmed': True, **kwargs})['id']

    def submit(self, tid, answers):
        return care.submission(self.patient, {'id': tid, 'answers': answers})

    def failure(self, fn, *args, status=None):
        with self.assertRaises(Fault) as error:
            with self.db:
                fn(*args)
        if status:
            self.assertEqual(error.exception.status, status)


@unittest.skipUnless((ROOT / "audit.json").is_file(), "需要扩展资料库及其清单")
class Catalog(WorkspaceTest):
    initial = 'answered'

    def test_archive_bytes_and_tables(self):
        audit = read(ROOT / 'audit.json')
        self.assertEqual(len(audit['source']), 35)
        for x in audit['source']:
            self.assertEqual(checksum(ROOT / x['file']), x['sha256'], x['file'])
        self.assertEqual(scalar(self.db, 'PRAGMA integrity_check'), 'ok')
        self.assertFalse(rows(self.db, 'PRAGMA foreign_key_check'))
        for table, size in [('program', 9), ('version', 11), ('stage', 81), ('metric', 153),
                            ('page', 586), ('edition', 4), ('asset', 13)]:
            self.assertEqual(self.count(table), size, table)
        self.assertEqual(sum(x['stages'] for x in programs.programs(self.doc)), 67)
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM page WHERE body=''"), 183)
        self.assertEqual(sum(len(library.detail(self.doc, {'ref': ref})['versions'][0]['info']['questions'])
                             for ref in ('S01', 'S02', 'S03')), 24)

    def test_originals_are_local_and_unauthorized_read_fails(self):
        audit = read(ROOT / 'audit.json')
        ready = [x for x in audit['documents'] if x['state'] == '已就绪']
        self.assertEqual(len(ready), 8)
        for r in ready:
            _, f = library.get_original(self.doc, r)
            self.assertEqual(checksum(f), r['sha256'])
        self.failure(library.get_original, self.doc, {'ref': 'L05'}, status=404)
        self.failure(library.get_original, self.patient, {'ref': 'L04'}, status=403)
        self.failure(library.detail, self.patient, {'ref': 'S01'}, status=403)
        self.failure(library.listing, self.patient, {}, status=403)

    def test_archive_is_not_a_working_copy(self):
        baseline = checksum(CATALOG)
        with self.assertRaises(ValueError):
            workspace.initialize(CATALOG)
        with tempfile.TemporaryDirectory() as folder:
            db_file = Path(folder) / 'copy.sqlite3'
            workspace.initialize(db_file, 'answered')
            workspace.initialize(db_file, 'empty')
            with closing(connect(db_file)) as db:
                self.assertEqual(scalar(db, 'SELECT count(*) FROM task'), 1)
                self.assertEqual(scalar(db, "SELECT value FROM meta WHERE key='initial'"), 'answered')
        self.assertEqual(checksum(CATALOG), baseline)

    def test_snapshot_matches_observation(self):
        ov = care.overview(self.doc, {'eid': 1})
        self.assertEqual([len(ov[k]) for k in ('tasks', 'documents', 'jobs', 'assessments',
                                                'decisions', 'metrics', 'observations')], [1, 2, 3, 0, 3, 28, 0])
        self.assertEqual(ov['enrollment']['stage'], 1)
        self.assertEqual(len(care.people(self.doc, {})), 1)
        p = next(x for x in programs.programs(self.doc) if x['ref'] == 'P05')
        self.assertEqual((p['active_count'], p['total_count']), (6, 6))
        self.assertNotIn('jobs', care.overview(self.patient, {'eid': 1}))
        self.assertNotIn('active_base', programs.programs(self.patient)[0])

    def test_aggregate_counts_add_the_fictional_case_exactly_once(self):
        for key, expected in [('empty', 5), ('joined', 6), ('answered', 6)]:
            with self.subTest(view=key), closing(workspace.memory(key)) as c:
                doctor, _ = workspace.demo_scopes(c)
                p = next(a for a in programs.programs(doctor) if a['ref'] == 'P05')
                self.assertEqual((p['active_count'], p['total_count']), (expected, expected))
                self.assertEqual(p['total_base'], 6)

    def test_stat_period_only_changes_work_counts(self):
        self.db.execute('UPDATE task SET created=?', (day(-8),))
        self.db.execute('UPDATE job SET created=? WHERE id=1', (day(-35),))
        for days, tasks, jobs in ((7, 0, 2), (30, 1, 2), (0, 1, 3)):
            data = programs.statistics(self.doc, {'ref': 'P05', 'days': days})['people']
            self.assertEqual(len(data), 1)
            self.assertEqual((data[0]['tasks'], data[0]['jobs'], data[0]['state']), (tasks, jobs, '在管'))
        self.failure(programs.statistics, self.doc, {'ref': 'P05', 'days': 6})


class Startup(unittest.TestCase):
    def test_pending_demo_persists_without_reseeding(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'main.sqlite3'
            workspace.initialize(path, 'pending')
            with closing(connect(path)) as db, db:
                doctor, patient = workspace.demo_scopes(db)
                task, = care.overview(patient, {'eid': 1})['tasks']
                self.assertIsNone(task['submitted'])
                care.submission(patient, {'id': task['id'], 'answers': {'q1': 1}})
            workspace.initialize(path, 'pending')
            with closing(connect(path)) as db:
                doctor, patient = workspace.demo_scopes(db)
                task, = care.overview(doctor, {'eid': 1})['tasks']
                self.assertTrue(task['submitted'])
                self.assertEqual(patient.task(task['id'])['response'][0]['answer'], '需要更大字体')


class Family(WorkspaceTest):
    def test_challenge_is_single_use_and_sessions_are_scoped(self):
        with self.db:
            code = auth(self.db, 'patient', 'code', {'mobile': DEMO_MOBILE})
            self.assertEqual(len(code['code']), 6)
            data = {'mobile': DEMO_MOBILE, 'code': code['code']}
            token = auth(self.db, 'patient', 'login', data)['token']
        self.assertEqual(owner_for(self.db, 'patient', token), self.patient.owner)
        self.failure(owner_for, self.db, 'doctor', token, status=401)
        self.failure(auth, self.db, 'patient', 'login', data)
        with self.db:
            data['code'] = auth(self.db, 'patient', 'code', data)['code']
            self.db.execute('UPDATE challenge SET expires=0')
        self.failure(auth, self.db, 'patient', 'login', data)

    def test_duplicate_and_cross_family_enrollment(self):
        self.failure(care.join, self.patient, {'member': 1, 'ref': self.ref, 'ver': 1}, status=409)
        self.failure(care.join, self.other, {'member': 1, 'ref': 'P08', 'ver': 2}, status=404)
        self.failure(care.remove_member, self.patient, {'id': 1}, status=409)
        self.failure(care.add_member, self.patient, {'name': '甲', 'mrn': 'LOCAL-DEMO-01'}, status=409)
        self.failure(care.overview, self.other, {'eid': 1}, status=404)
        self.assertEqual(care.people(self.other, {}), [])
        with self.db:
            mid = care.add_member(self.other, {'name': '虚构乙', 'mrn': 'LOCAL-DEMO-01'})['id']
            self.assertNotEqual(mid, 1)
            care.remove_member(self.other, {'id': mid})
        self.assertEqual(care.people(self.other, {}), [])

    def test_dispatch_completion_and_exit(self):
        before = care.overview(self.doc, {'eid': 1})
        self.assertEqual(before['jobs'][0]['details']['新建任务'], 0)
        self.assertIsNone(before['enrollment']['stage'])
        self.failure(care.dispatch, self.patient, {}, status=403)
        request = {**care.EXPERIENCE, 'kind': 'survey', 'eid': 1}
        self.failure(care.dispatch, self.doc, request)
        with self.db:
            tid = self.insert_task()
            self.assertEqual(self.insert_task(), tid)
        self.failure(care.dispatch, self.doc, request)
        self.assertEqual(len(care.notifications(self.patient)), 1)
        self.assertFalse(care.notifications(self.other))
        self.failure(self.submit, tid, {})
        self.failure(self.submit, tid, {'q1': -1})
        self.failure(self.submit, tid, {'q1': True})
        self.failure(self.submit, tid, {'q1': 0, 'q2': 1})
        self.failure(care.submission, self.other, {'id': tid, 'answers': {'q1': 0}}, status=404)
        with self.db:
            self.assertFalse(self.submit(tid, {'q1': 1})['duplicate'])
            self.assertTrue(self.submit(tid, {'q1': 0})['duplicate'])
        self.assertEqual(self.patient.task(tid)['response'][0]['answer'], '需要更大字体')
        after = care.overview(self.doc, {'eid': 1})
        self.assertEqual([len(after[k]) for k in ('tasks', 'documents', 'jobs', 'assessments',
                                                  'decisions', 'observations')], [1, 2, 3, 0, 0, 0])
        self.assertEqual([x['kind'] for x in after['documents']], ['打卡', '量表'])
        self.assertIsNone(after['enrollment']['stage'])
        self.failure(care.end_care, self.patient, {'eid': 1, 'state': '已完成'})
        with self.db:
            care.end_care(self.patient, {'eid': 1, 'state': '已退出'})
        self.failure(self.insert_task, status=409)
        self.failure(self.submit, tid, {'q1': 0}, status=409)
        other = care.join(self.patient, {'ref': self.ref, 'member': 1, 'ver': 1})['eid']
        self.assertEqual(care.overview(self.patient, {'eid': other})['documents'], [])
        self.assertEqual(len(care.overview(self.patient, {'eid': 1})['documents']), 2)

    def test_report_and_private_file_boundaries(self):
        raw = b'%PDF-1.4\nsynthetic'
        data = {'name': 'synthetic.pdf', 'eid': 1, 'data': base64.b64encode(raw).decode()}
        with self.db:
            fid = care.attach(self.patient, data)['id']
            doc_file = care.attach(self.doc, data)['id']
        self.assertEqual(care.download(self.doc, fid)[1], raw)
        self.assertEqual(care.download(self.patient, fid)[1], raw)
        self.failure(care.download, self.other, fid, status=403)
        self.failure(care.download, self.patient, doc_file, status=403)
        self.failure(care.attach, self.other, data, status=404)
        self.failure(care.attach, self.patient, {**data, 'name': '../test.pdf'})
        self.failure(care.attach, self.patient, {**data, 'name': 'test.png'})
        self.assertEqual(self.count('document'), 1)

    def test_simultaneous_submissions_create_one_event(self):
        with tempfile.TemporaryDirectory() as folder:
            path = workspace.initialize(Path(folder) / 'test.sqlite3', 'joined')
            with closing(connect(path)) as db, db:
                tid = workspace.example_dispatch(workspace.demo_scopes(db)[0], 1)
            ready = threading.Barrier(2)

            def save(idx):
                with closing(connect(path)) as db, db:
                    ready.wait(timeout=4)
                    db.execute('BEGIN IMMEDIATE')
                    return care.submission(workspace.demo_scopes(db)[1], {'id': tid, 'answers': {'q1': idx}})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(save, (0, 1)))
            self.assertCountEqual([x['duplicate'] for x in results], [True, False])
            with closing(connect(path)) as db:
                self.assertEqual(scalar(db, 'SELECT count(*) FROM document'), 2)
                self.assertEqual(scalar(db, 'SELECT count(*) FROM job'), 3)

class Versions(WorkspaceTest):
    def test_plan_edits_preserve_enrollment_and_old_stage(self):
        total = self.count("program")
        old = self.patient.enrollment(1)
        old_stage = scalar(self.db, "SELECT title FROM stage WHERE ref=? AND ver=1 AND position=1", self.ref)
        d = {'ref': self.ref, 'current': 1, 'title': '本机测试新版', 'disease': '测试',
             'stages': [{'title': '初次', 'body': '# 说明\n入组'}, {'title': '随访', 'body': '虚构测试'}]}
        with self.db:
            self.assertEqual(programs.save_program(self.doc, d)['ver'], 2)
        self.failure(programs.save_program, self.doc, d, status=409)
        self.failure(programs.save_program, self.patient, d, status=403)
        self.assertEqual(self.patient.enrollment(1)['title'], old['title'])
        self.assertEqual(care.overview(self.doc, {'eid': 1})['stages'][0]['title'], old_stage)
        self.failure(care.join, self.patient, {'ref': self.ref, 'member': 1, 'ver': 1}, status=409)
        self.failure(programs.program_state, self.doc, {'ref': self.ref, 'action': 'delete'}, status=409)
        with self.db:
            programs.program_state(self.doc, {'ref': self.ref, 'action': 'archive'})
        self.assertNotIn(self.ref, [x['ref'] for x in programs.programs(self.patient)])
        self.assertEqual(self.patient.enrollment(1)['ver'], 1)
        self.failure(care.join, self.patient, {'ref': self.ref, 'member': 1, 'ver': 2})
        with self.db:
            programs.program_state(self.doc, {'ref': self.ref, 'action': 'restore'})
            new = programs.save_program(self.doc, {**d, 'ref': ''})
            programs.program_state(self.doc, {**new, 'action': 'delete'})
        self.assertEqual(self.count('program'), total)
        self.assertFalse(rows(self.db, 'PRAGMA foreign_key_check'))

    def test_editing_only_plan_title_retains_parsed_sections(self):
        source = programs.get_program(self.doc, {'ref': self.ref})
        stages = source['versions'][0]['stages']
        edited = [{'title': x['title'], 'body': x['body']} for x in reversed(stages)]
        programs.save_program(self.doc, {**source, 'title': '仅改名', 'stages': edited})
        result = programs.get_program(self.doc, {'ref': self.ref})
        self.assertEqual(result['versions'][0]['stages'][0]['sections'], stages[-1]['sections'])

    def test_metrics_roundtrip_all_and_invalid_edits(self):
        total = self.count("metric")
        saved = []
        with self.db:
            for p in programs.programs(self.doc):
                ref = p['ref']
                metrics = programs.get_program(self.doc, p)['metrics']
                saved.extend(metrics)
                args = {'ref': ref, 'metrics': metrics + [{}]}
                self.assertEqual(programs.save_metrics(self.doc, args)['count'], len(metrics))
                self.assertEqual(programs.get_program(self.doc, p)['metrics'], metrics)
        self.assertEqual(len(saved), total)
        m = dict(key='value', label='测试', type='number', position=0, enabled=True)
        for mutations in [[m, m], [dict(m, min='3', max='2')], [dict(m, min='nan')], [dict(m, type='enum')]]:
            self.failure(programs.save_metrics, self.doc, {'ref': self.ref, 'metrics': mutations})
        self.assertEqual(self.count('metric'), total)

    def test_scale_revision_is_frozen_on_dispatch(self):
        with self.db:
            scale = library.save_asset(self.doc, {
                'title': '虚构体验量表', 'kind': 'scale', 'category': 'DEMO9',
                'questions': [{'label': f'第{i}题', 'options': [{'label': str(n), 'score': n} for n in range(4)]}
                              for i in range(1, 10)],
                'alerts': [{'key': 'q9', 'score': 2, 'message': '检查第九题'}],
            })['ref']
            tid = self.insert_task('scale', ref=scale, ver=1)
            new = {'ref': scale, 'current': 1, 'kind': 'scale', 'category': 'DEMO9', 'title': '本机测试量表',
                   'questions': [{'label': '测试', 'options': [{'label': '甲', 'score': 0}, {'label': '乙', 'score': 1}]}]}
            library.save_asset(self.doc, new)
        self.failure(library.save_asset, self.doc, new, status=409)
        p = care.task_view(self.patient.task(tid), False)['payload']
        self.assertNotIn('score', p['questions'][0]['options'][0])
        self.assertNotIn('alerts', p)
        self.assertEqual(len(p['questions']), 9)
        with self.db:
            self.submit(tid, {q['key']: 3 for q in p['questions']})
        info = care.overview(self.doc, {'eid': 1})['assessments'][0]
        self.assertEqual((info['score'], info['revision'], len(info['alerts'])), (27, 1, 1))
        self.failure(care.dispatch, self.doc, {'kind': 'scale', 'ref': scale, 'ver': 1, 'eid': 1,
                                               'confirmed': True}, status=409)
        with self.db:
            library.set_state(self.doc, {'ref': scale, 'action': 'disable'})
        self.failure(care.dispatch, self.doc, {'kind': 'scale', 'ref': scale, 'ver': 2, 'eid': 1, 'confirmed': True})
        self.assertEqual(len(self.doc.task(tid)['payload']['questions']), 9)

    def test_article_draft_and_published_task(self):
        draft = {'kind': 'article', 'title': '书面测试', 'category': '本机测试', 'body': '未发布内容'}
        with self.db:
            ref = library.save_asset(self.doc, draft)['ref']
        opts = {'kind': 'article', 'ref': ref, 'eid': 1, 'ver': 1, 'confirmed': True}
        self.failure(care.dispatch, self.doc, opts)
        with self.db:
            library.save_asset(self.doc, {**draft, 'publish': True, 'body': '第一版', 'ref': ref, 'current': 0})
            library.save_asset(self.doc, {**draft, 'ref': ref, 'current': 1})
            task = care.dispatch(self.doc, opts)['id']
            library.save_asset(self.doc, {**draft, 'ref': ref, 'current': 1, 'publish': True, 'body': '第二版'})
        self.assertEqual(self.patient.task(task)['payload']['body'], '第一版')
        self.failure(care.submission, self.patient, {'id': task})
        with self.db:
            care.submission(self.patient, {'id': task, 'read': True})
            library.set_state(self.doc, {'ref': ref, 'action': 'archive'})
        self.failure(care.dispatch, self.doc, {**opts, 'ver': 2})
        self.assertEqual(self.count('document'), 1)
        self.assertEqual(self.count('assessment'), 0)
        self.assertEqual(scalar(self.db, 'SELECT content FROM document'), '第一版')

    def test_document_upload_search_download_and_retry(self):
        total = self.count('asset')
        raw = '仅读写测试库中的非个人内容'.encode()
        data = {'name': 'example.txt', 'data': base64.b64encode(raw).decode()}
        with self.db:
            result = library.upload(self.doc, data)
            ref = result['ref']
            self.assertEqual(library.detail(self.doc, {'ref': ref, 'q': '仅读写'})['matches'], [1])
            self.assertEqual(library.get_original(self.doc, result)[1], raw)
            self.assertEqual(library.set_state(self.doc, dict(result, action='retry'))['state'], '已就绪')
            library.set_state(self.doc, dict(result, action='delete'))
            self.assertEqual(scalar(self.db, 'SELECT count(*) FROM chunks WHERE ref=?', ref), 0)
        self.assertEqual(self.count('asset'), total)
        self.assertEqual(self.count('uploaded_library'), 0)
        self.assertFalse(rows(self.db, 'PRAGMA foreign_key_check'))

    def test_future_task_and_repeat_confirmation(self):
        with self.db:
            tid = self.insert_task('instruction', due=day(1), body='明天阅读')
        self.failure(care.submission, self.patient, {'id': tid, 'read': True})
        self.assertIsNone(self.patient.task(tid)['submitted'])
