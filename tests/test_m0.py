import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import care
import chat
import evidence
import inbox
import library
import programs
import records
import workspace
from catalog import checksum, connect, j, rows, scalar, setup
from core import Fault, Scope, day, job, phone_owner, stamp
from lookup import Trace


class Episode(unittest.TestCase):
    def setUp(self):
        self.c = connect(':memory:')
        self.addCleanup(self.c.close)
        setup(self.c)
        self.c.executescript((workspace.HERE / 'schema.sql').read_text())
        self.doc, self.patient = workspace.demo_scopes(self.c)
        self.ning = Scope(self.c, phone_owner('13000000002'))
        self.a, self.b = [programs.save_program(self.doc, {
            'title': title, 'disease': '虚构', 'stages': [{'title': '初次'}]
        }) for title in ('甲项目', '乙项目')]
        self.mid = care.add_member(self.patient, {'name': '小桥', 'mrn': 'Q'})['id']
        self.other = care.add_member(self.ning, {'name': '小宁', 'mrn': 'N'})['id']
        self.first = self.join(self.a)

    def join(self, program):
        return care.join(self.patient, dict(program, member=self.mid))['eid']

    def send(self, eid, **values):
        return care.dispatch(self.doc, {**care.EXPERIENCE, 'title': '睡眠反馈', 'question': '睡得如何？',
            'options': ['旧选项甲', '旧选项乙'], 'confirmed': True, 'kind': 'survey', 'eid': eid, **values})['id']

    def submit(self, tid):
        return care.submission(self.patient, {'id': tid, 'answers': {'q1': 1}})

    def test_case_submissions_are_tasks_even_without_inbox_receipts(self):
        def overview():
            return care.overview(self.doc, {'eid': self.first})

        tid = self.send(self.first)
        self.assertEqual(overview()['submissions'], [])
        self.submit(tid)
        self.submit(self.send(self.join(self.b), title='另一项目'))
        before = self.c.total_changes
        data = overview()
        self.assertEqual(len(data['submissions']), 1)
        fact = data['submissions'][0]
        self.assertEqual((fact['task'], fact['todo'], fact['at']), (tid, None, data['tasks'][0]['submitted']))
        self.assertIn('旧选项乙', fact['summary'])
        self.assertEqual(data['todos'], [])
        self.assertEqual(len(data['documents']), 2)
        self.assertEqual(self.c.total_changes, before)
        self.assertNotIn('submissions', care.overview(self.patient, {'eid': self.first}))

        other = self.send(self.first, title='新问卷')
        self.submit(other)
        receipt = inbox.enqueue(self.c, self.first, self.mid, 'task:' + str(other),
                                '新问卷', '旧选项乙', ['随访提交'], task=other)
        data = overview()
        self.assertEqual([(x['task'], x['todo']) for x in data['submissions']], [(other, receipt), (tid, None)])
        self.assertEqual(len(data['todos']), 1)
        self.assertEqual([x['todo'] for x in data['course']['recent']], [receipt])

    def test_workbench_filters_by_active_enrollment_date_and_task(self):
        with self.assertRaises(Fault):
            care.workbench(self.patient, {})
        self.assertEqual(care.workbench(self.doc, {})['tasks'], [])
        self.send(self.first, due=day(-1))
        self.submit(self.send(self.first, title='甲历史'))
        care.end_care(self.doc, {'eid': self.first, 'state': '已完成'})
        second, again = self.join(self.b), self.join(self.a)
        overdue = self.send(second, due=day(-1))
        due = self.send(again)
        self.send(again, due=day(1))
        for offset in (-7, -6):
            submitted = self.send(again, title='提交' + str(offset), due=day(offset))
            self.submit(submitted)
            self.c.execute('UPDATE task SET submitted=? WHERE id=?', (day(offset) + ' 08:00:00', submitted))
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM document WHERE task=?', submitted), 2)
        changes = self.c.total_changes
        data = care.workbench(self.doc, {})
        self.assertEqual([(t['eid'], t['id'], t['bucket']) for t in data['tasks']],
                         [(second, overdue, 'overdue'), (again, due, 'today'), (again, submitted, 'submitted')])
        self.assertEqual(self.c.total_changes, changes)

    def test_notice_and_agent_follow_enrollment_across_reentry(self):
        second = self.join(self.b)
        tid = self.send(self.first)
        self.submit(tid)
        other_task = self.send(second, title='仅乙')
        def check(state):
            n, = [n for n in care.notifications(self.patient, True) if n['eid'] == self.first]
            self.assertEqual((n['member'], n['task'], n['program_title'], n['task_title']),
                             (self.mid, tid, '甲项目', '睡眠反馈'))
            self.assertEqual((n['enrollment_state'], bool(n['enrollment_ended'])), (state, state != '在管'))
            self.assertTrue(n['task_submitted'])
            self.assertIsNone(n['task_terminated'])
            self.assertFalse(care.notifications(self.ning, True))
            for actor in (self.doc, self.patient):
                ov = care.overview(actor, {'eid': self.first})
                self.assertEqual([t['id'] for t in ov['tasks']], [tid])
                self.assertNotIn('新选项', j(ov))
                self.assertNotIn('仅乙', j(ov))
            for fn in (lambda: self.ning.task(tid, False),
                       lambda: care.overview(self.ning, {'eid': self.first}),
                       lambda: care.submission(self.ning, {'id': tid, 'answers': {'q1': 0}})):
                with self.assertRaises(Fault) as err:
                    fn()
                self.assertEqual(err.exception.status, 404)
        check('在管')
        care.end_care(self.doc, {'eid': self.first, 'state': '已完成'})
        check('已完成')
        self.assertFalse(self.patient.task(other_task)['terminated'])
        care.end_care(self.patient, {'eid': second, 'state': '已退出'})
        check('已完成')
        again = self.join(self.a)
        self.assertNotEqual(again, self.first)
        self.submit(self.send(again, options=['新选项甲', '新选项乙']))
        check('已完成')
        trace = Trace()
        messages, _ = evidence.prepare(self.doc, again, '核对睡眠反馈问卷的答案', trace=trace)
        self.assertEqual(trace.calls[0]['args']['enrollment_id'], again)
        self.assertNotIn('旧选项', j(messages))
        self.assertIn('新选项乙', j(messages))
        with self.assertRaises(Fault):
            evidence.prepare(self.patient, self.first, '问卷选了什么？')

    def test_closed_tasks_never_accrue_new_overdue(self):
        ids = [self.send(self.first, due=day(offset)) for offset in (-1, 1)]
        def counts():
            return programs.statistics(self.doc, self.a)['people'][0]
        self.assertEqual(counts()['overdue'], 1)
        care.end_care(self.doc, {'eid': self.first, 'state': '已完成'})
        later = day(2)
        with patch.object(programs, 'day', return_value=later), patch.object(records, 'day', return_value=later):
            row = counts()
            self.assertEqual(row['overdue'], 0)
            self.assertEqual([row[k] for k in ('pending', 'historical_overdue', 'done', 'terminated')], [0, 1, 0, 2])
            for actor in (self.doc, self.patient):
                ov = care.overview(actor, {'eid': self.first})
                facts = records.task_facts(ov['tasks'], '待办和逾期', not actor.doctor)
                stats = facts['任务统计']
                self.assertEqual([stats[k] for k in ('未完成总数', '逾期未完成数', '历史逾期数', '已终止数')], [0, 0, 1, 2])
                self.assertEqual([x['状态'] for x in facts['任务清单']], ['已终止', '已终止'])
                for task in ov['tasks']:
                    self.assertEqual(task['terminated'], ov['enrollment']['ended'])
                    self.assertEqual(task['termination_reason'], '随入组终止（已完成）')
                    self.assertIsNone(task['submitted'])
            for tid in ids:
                with self.assertRaises(Fault) as err:
                    self.submit(tid)
                self.assertEqual(err.exception.status, 409)
            self.assertTrue(all(x['task_terminated'] for x in care.notifications(self.patient)))
            again = self.join(self.a)
            self.assertEqual(programs.statistics(self.doc, self.a)['people'][0]['pending'], 0)
            tid = self.send(again)
            self.c.execute('UPDATE task SET terminated=? WHERE id=?', (stamp(), tid))
            with self.assertRaises(Fault) as err:
                self.submit(tid)
            self.assertEqual(err.exception.status, 409)

    def test_inconsistent_legacy_notices_never_resolve_to_another_target(self):
        other = care.join(self.ning, dict(self.b, member=self.other))['eid']
        tid = self.send(other, title='仅小宁可见')
        self.c.executemany('INSERT INTO notice(member,eid,task,content) VALUES(?,?,?,?)', [
            (self.mid, other, tid, '仅小宁可见'),
            (self.mid, self.first, tid, '仅小宁可见'),
            (self.mid, None, None, '无法识别原入组'),
        ])
        notices = care.notifications(self.patient, True)
        self.assertEqual(len(notices), 3)
        for n in notices:
            self.assertTrue(all(n[k] is None for k in ('eid', 'task', 'task_title', 'program_title')))
        self.assertNotIn('仅小宁可见', j(notices))
        self.assertIsNone(care.notifications(self.ning)[0]['opened'])

    def test_valid_submission_survives_exit_and_empty_enrollments_count_zero(self):
        first = self.send(self.first, due=day(-2))
        self.submit(first)
        self.send(self.first, due=day(-1))
        self.send(self.first, due=day())
        before = programs.statistics(self.doc, self.a)['people'][0]
        self.assertEqual((before['pending'], before['overdue'], before['done']), (2, 1, 1))
        care.end_care(self.patient, {'eid': self.first, 'state': '已退出'})
        self.join(self.a)
        current, old = programs.statistics(self.doc, self.a)['people']
        for row, expected in [(current, (0, 0, 0, 0, 0)), (old, (0, 0, 1, 2, 1))]:
            self.assertEqual(tuple(row[k] for k in ('pending', 'overdue', 'done', 'terminated', 'historical_overdue')),
                             expected)
        self.assertIsNone(self.patient.task(first, False)['terminated'])
        for fn in [care.attach, chat.new_thread]:
            with self.assertRaises(Fault) as err:
                fn(self.patient, {'eid': self.first})
            self.assertEqual(err.exception.status, 409)

    def test_journey_unchanged_by_new_answer(self):
        with patch.object(workspace, 'read', return_value={'decisions': [['建议', '原因', '依据']]}):
            workspace.load_journey(self.c, self.first)
        self.submit(self.send(self.first))
        self.assertEqual(records.journey(self.c, self.first, '')['旅程版本'], 'v7')
        self.c.execute("UPDATE journey_state SET plan='下周回访'")
        self.submit(self.send(self.first, title='另一份'))
        state = care.overview(self.doc, {'eid': self.first})['journey']
        self.assertEqual((state['version'], state['source'], state['key_info'], state['traced'], state['plan']),
                         ('v7', '虚构成员旅程', 4, 4, '下周回访'))
        self.assertEqual(state['note'], '阶段与推荐来自预设资料，问卷结果不改变阶段。')
        self.assertEqual(records.journey(self.c, self.first, '')['个人随访安排'], state['plan'])
        self.assertNotIn('journey', care.overview(self.patient, {'eid': self.first}))

    def test_custom_survey_and_scale_sources(self):
        tid = self.send(self.first)
        self.submit(tid)
        self.assertTrue(self.submit(tid)['duplicate'])
        for actor in (self.doc, self.patient):
            ov = care.overview(actor, {'eid': self.first})
            self.assertEqual([(x['task'], x['kind'], x['headline']) for x in ov['documents']], [
                (tid, '打卡', '问卷「睡眠反馈」填答记录：题1答「旧选项乙」'),
                (tid, '问卷', '睡眠反馈提交：题1「睡得如何？」答「旧选项乙」')])
            self.assertFalse(ov.get('assessments'))
            messages, _ = evidence.prepare(actor, self.first, '睡眠反馈问卷选了什么？')
            self.assertIn('睡眠反馈', j(messages))
            self.assertNotIn('体验问卷提交', j(messages))
            self.assertIn('旧选项乙', j(messages))
        # 旧版普通问卷的第一份来源标为了量表。取材仍以派发任务为准。
        self.c.execute("UPDATE document SET kind='量表' WHERE kind='问卷'")
        scale = library.save_asset(self.doc, {'title': '计分样例', 'kind': 'scale', 'category': 'DEMO',
            'questions': [{'label': '测试', 'options': [{'label': '低', 'score': 0}, {'label': '高', 'score': 1}]}]})
        self.submit(self.send(self.first, kind='scale', ref=scale['ref'], ver=1))
        for title, source, label in [('睡眠反馈', 'questionnaire', '问卷'), ('计分样例', 'scale', '量表')]:
            facts = records.inventory(self.doc, self.doc.enrollment(self.first), title+'问卷档案', Trace(), [])
            self.assertEqual(facts['提交次数'], 1)
            self.assertEqual([(x['来源类型'], x['记录']) for x in facts['档案详情']],
                             [(source, label+'提交'), ('task_record', '任务填答记录')])
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM assessment'), 1)


class Migration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'qa-m0-old.sqlite3'
        with closing(connect(self.path)) as c, c:
            setup(c)
            c.executescript(Path(__file__).with_name('schema_v1.sql').read_text())
            c.execute("INSERT INTO meta VALUES('schema','1')")
            doc, patient = workspace.demo_scopes(c)
            a = programs.save_program(doc, dict(title='甲', disease='虚构', stages=[dict(title='阶段')]))
            mid = c.execute("INSERT INTO member(family,name,mrn) VALUES(?,'小桥','Q')", (patient.owner,)).lastrowid
            self.eid = care.join(patient, dict(a, member=mid))['eid']
            c.execute("UPDATE enrollment SET state='已退出', ended='2026-01-03 12:00:00' WHERE id=1")
            self.again = care.join(patient, dict(a, member=mid))['eid']
            c.execute("UPDATE enrollment SET snapshot=1 WHERE id=?", (self.again,))
            c.executescript("""
                INSERT INTO task(eid,kind,title,due) VALUES (1,'survey','睡眠反馈','2026-01-02'),
                    (1,'survey','睡眠反馈','2026-01-03'),(2,'survey','睡眠反馈','2026-01-04');
                UPDATE task SET submitted='2026-01-03',response='[]' WHERE id=2;
                INSERT INTO notice(member,eid,content) VALUES(1,1,'收到新任务「睡眠反馈」');
                INSERT INTO document(eid,kind,task,content) VALUES(1,'量表',2,'旧原文');
                INSERT INTO attachment(eid,owner,name,body) VALUES(1,'doctor','原件.pdf',X'255044462D00FF');
                INSERT INTO conversation(eid,owner,title) VALUES(1,'doctor','历史会话');
                INSERT INTO message(conversation,who,content,files) VALUES(1,'user','旧消息','[1]');
            """)
            for details in [{'旅程版本': 'v5'}, {'旅程版本': 'v6', '个人随访安排': '原安排', '关键信息': 3},
                            {'任务': 2}, {'旅程版本': ''}]:
                job(c, 1, '旅程更新', details)
            c.execute("INSERT INTO job(eid,kind,details) VALUES(1,'旅程更新','bad json')")
            self.tables = ('member','enrollment','task','document','attachment','conversation','message','notice')
            self.before = {table: rows(c, 'SELECT * FROM '+table+' ORDER BY id') for table in self.tables}

    def test_initialization_upgrades_and_repeats_without_mutation(self):
        workspace.initialize(self.path, 'answered')
        with closing(connect(self.path)) as c:
            self.assertEqual(scalar(c, "SELECT value FROM meta WHERE key='schema'"), workspace.SCHEMA_VERSION)
            for table, before in self.before.items():
                cols = ','.join(before[0])
                self.assertEqual(rows(c, f'SELECT {cols} FROM {table} ORDER BY id'), before)
            self.assertEqual(scalar(c, 'PRAGMA integrity_check'), 'ok')
            self.assertFalse(rows(c, 'PRAGMA foreign_key_check'))
            self.assertIsNone(scalar(c, 'SELECT task FROM notice'))
            self.assertEqual([tuple(r) for r in c.execute('SELECT terminated,termination_reason FROM task ORDER BY id')],
                             [('2026-01-03 12:00:00', '随入组终止（已退出）'), (None, None), (None, None)])
            self.assertEqual([tuple(r) for r in c.execute('SELECT version,plan,key_info FROM journey_state ORDER BY eid')],
                             [('v6', '原安排', 3), ('v7', None, 4)])
            self.assertEqual(care.overview(workspace.demo_scopes(c)[0], {'eid': 1})['journey']['version'], 'v6')
            doctor, patient = workspace.demo_scopes(c)
            notice, = care.notifications(patient)
            self.assertEqual((notice['eid'], notice['task'], notice['enrollment_state']), (1, None, '已退出'))
            current, old = programs.statistics(doctor, {'ref': doctor.enrollment(2)['program']})['people']
            self.assertEqual((current['pending'], old['terminated'], old['done']), (1, 1, 1))
            workspace.upgrade(c)
            self.assertEqual(c.total_changes, 0)
        original = checksum(self.path)
        files = set(self.path.parent.iterdir())
        workspace.migrate(self.path)
        workspace.initialize(self.path, 'empty')
        self.assertEqual(checksum(self.path), original)
        self.assertEqual(set(self.path.parent.iterdir()), files)

    def test_interruption_after_ddl_restores_v1(self):
        original = checksum(self.path)
        upgrade = workspace.upgrade
        def interrupt(c):
            upgrade(c)
            raise RuntimeError('模拟升级中断')
        with patch.object(workspace, 'upgrade', interrupt), self.assertRaisesRegex(RuntimeError, '模拟升级中断'):
            workspace.migrate(self.path)
        self.assertEqual(checksum(self.path), original)
        with closing(connect(self.path)) as c:
            self.assertEqual(scalar(c, "SELECT value FROM meta WHERE key='schema'"), '1')
            self.assertFalse(scalar(c, "SELECT 1 FROM sqlite_master WHERE name='journey_state'"))
        workspace.migrate(self.path)

    def test_wal_snapshot_and_plan_only_job(self):
        with closing(connect(self.path)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            with writer:
                writer.execute("UPDATE message SET content='已提交的 WAL 消息'")
                job(writer, 1, '旅程更新', {'个人随访安排': '本周复核'})
            workspace.migrate(self.path)
            backup, = self.path.parent.glob(self.path.name+'.v1-*.sqlite3')
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            with closing(connect(backup)) as old:
                self.assertEqual(workspace.schema_version(old), '1')
                self.assertEqual(scalar(old, 'SELECT content FROM message'), '已提交的 WAL 消息')
                self.assertEqual(rows(old, 'SELECT * FROM attachment'), self.before['attachment'])
                workspace.check_database(old)
            self.assertEqual(workspace.schema_version(writer), workspace.SCHEMA_VERSION)
            self.assertEqual(scalar(writer, 'SELECT plan FROM journey_state WHERE eid=1'), '本周复核')
            self.assertEqual(scalar(writer, 'SELECT content FROM message'), '已提交的 WAL 消息')

    def test_valid_fk_but_changed_ownership_aborts_migration(self):
        with closing(connect(self.path)) as c, c:
            c.execute("""CREATE TRIGGER simulate_error AFTER UPDATE OF value ON meta
                         BEGIN UPDATE document SET eid=2; END""")
        original = checksum(self.path)
        with self.assertRaisesRegex(RuntimeError, 'document'):
            workspace.migrate(self.path)
        self.assertEqual(checksum(self.path), original)

    def test_bad_fk_unknown_version_and_corrupt_input_do_not_overwrite_original(self):
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute('UPDATE message SET conversation=999')
        for case in ['外键', '版本', '损坏']:
            if case == '版本':
                with closing(connect(self.path)) as c, c:
                    c.execute('UPDATE message SET conversation=1')
                    c.execute("UPDATE meta SET value='99' WHERE key='schema'")
            if case == '损坏':
                self.path.write_bytes(b'not a database')
            original = checksum(self.path)
            with self.subTest(case=case), self.assertRaises((RuntimeError, sqlite3.DatabaseError)):
                workspace.initialize(self.path)
            self.assertEqual(checksum(self.path), original)
