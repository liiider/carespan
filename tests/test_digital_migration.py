"""从真实旧结构建立虚构资料。每次结构升级都要能在写入后故障时无损回到原库。"""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import care
import programs
import knowledge
import workspace
from catalog import checksum, connect, j, scalar, setup


class Migration(unittest.TestCase):
    def make_old(self, path, version):
        with closing(connect(path)) as c, c:
            setup(c)
            c.executescript(Path(__file__).with_name('schema_v4.sql').read_text())
            c.execute("INSERT INTO meta VALUES('schema','4')")
            doc, patient = workspace.demo_scopes(c)
            program = programs.save_program(doc, dict(title='虚构管理', disease='虚构', stages=[dict(title='首次')]))
            care.add_member(patient, dict(name='小桥'))
            care.join(doc, dict(member=1, **program))
            c.execute("INSERT INTO task(eid,kind,title,payload) VALUES(1,'report','复查报告','{}')")
            c.execute("INSERT INTO attachment(eid,name,body) VALUES(1,'原件.pdf',X'123456')")
            c.execute("INSERT INTO document(eid,file,task,kind,created) VALUES(1,1,1,'报告','2026-01-02')")
            c.execute("INSERT INTO document(eid,kind,content) VALUES(1,'随访记录','旧版无核对人')")
            c.execute("INSERT INTO conversation(owner,eid) VALUES('doctor',1)")
            c.execute("INSERT INTO message(conversation,content) VALUES(1,'旧消息')")
            c.execute("""INSERT INTO handoff(eid,member,question,created) VALUES(1,1,'待查证','2026-01-02')""")
            c.execute("""INSERT INTO todo(eid,member,handoff,kind,source_key,title,state,created,updated)
                        VALUES(1,1,1,'handoff','one','提问','待反馈','2026-01-02','2026-01-02')""")
            c.execute("""INSERT INTO todo_action(todo,eid,kind,visible_to_patient,content,created)
                        VALUES(1,1,'public_reply',1,'旧反馈','2026-01-02')""")
            for target in range(5, version + 1):
                workspace.upgrade_section(c, target)
            if version >= 5:
                care.save_note(doc, 1, '升级前确认记录')
            if version >= 6:
                knowledge.save(doc, dict(confirmed=True, review=True, kind='note', title='虚构指南复核',
                    source='虚构来源', keywords='材料', applies='核对', exceptions='无', limits='只核对说明',
                    body='保留既有库的审核版本', request_id='migration'))
            if version >= 7:
                # 保留 v7 的原始写入形态，不能调用要求新版索引的起草流程。
                c.execute("""INSERT INTO assist_draft(owner,eid,todo,request,request_hash,created,question,
                    mode,model,metrics,summary,facts,sources,basis,initial_hash,current_hash)
                    VALUES('doctor',1,1,'old','old','2026-01-03','材料','records','','{}','摘要','{}',
                    '[]',?,'old','old')""", (j(dict(knowledge=[dict(ref='1', version=1)])),))
                c.execute("INSERT INTO assist_edit VALUES(1,1,'按记录整理','回复','计划','','2026-01-03')")
                if version >= 8:
                    c.execute('INSERT INTO draft_reference VALUES(1,1,1)')

    def test_interrupt_and_repeat(self):
        for version in range(4, int(workspace.SCHEMA_VERSION)):
            with self.subTest(version=version), tempfile.TemporaryDirectory(prefix='qa-upgrade-') as root:
                path = Path(root) / 'qa-source.sqlite3'
                self.make_old(path, version)
                original = checksum(path)
                upgrade = workspace.upgrade_section
                def fail(c, target):
                    upgrade(c, target)
                    if str(target) == workspace.SCHEMA_VERSION:
                        raise RuntimeError('模拟断电')
                with patch.object(workspace, 'upgrade_section', fail), self.assertRaisesRegex(RuntimeError, '模拟断电'):
                    workspace.migrate(path)
                self.assertEqual(checksum(path), original)
                workspace.migrate(path)
                after = checksum(path)
                workspace.migrate(path)
                self.assertEqual(checksum(path), after)
                backups = list(path.parent.glob(f'*.v{version}-*.sqlite3'))
                self.assertGreaterEqual(len(backups), 1)
                with closing(connect(path)) as current:
                    workspace.check_database(current)
                    self.assertEqual(workspace.schema_version(current), workspace.SCHEMA_VERSION)
                    self.assertEqual(scalar(current, 'SELECT body FROM attachment'), b'\x12\x34\x56')
                    self.assertEqual(scalar(current, 'SELECT content FROM todo_action'), '旧反馈')
                    self.assertEqual(scalar(current, 'SELECT content FROM message'), '旧消息')
                    self.assertIsNone(scalar(current, 'SELECT occurred FROM handoff'))
                    if version >= 7:
                        self.assertEqual(scalar(current, 'SELECT version FROM draft_reference WHERE item=1 AND draft=1'), 1)
                    doc, _ = workspace.demo_scopes(current)
                    old = next(x for x in care.person(doc, {'id': 1})['timeline'] if x.get('document') == 2)
                    self.assertEqual(old['category'], '旧记录待核对')
                    for backup in backups:
                        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
                        with closing(connect(backup)) as restored:
                            self.assertEqual(workspace.schema_version(restored), str(version))
                            workspace.check_database(restored)
                            workspace.compare_originals(restored, current)
