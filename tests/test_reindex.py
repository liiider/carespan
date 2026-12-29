"""V40。索引可以完全遗失，只有业务原文、当前审批和入组版本决定恢复后的边界。"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import catalog
import files
import knowledge
import library
import proposals
import qa_recovery
import qa_reindex
import workspace
from catalog import connect, j, scalar, search
from core import DOCTOR, Scope
from m5_baseline import setup, upload
from test_knowledge import note


class Repair(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='qa-reindex-')
        self.addCleanup(folder.cleanup)
        self.c,self.doc = setup(folder.name)
        self.addCleanup(self.c.close)
        self.path = Path(folder.name)/'qa-m5.sqlite3'
        self.temp = qa_reindex.checkpoint(self.path)
        self.before = self.path.with_name('qa-independent.sqlite3')
        with self.c:
            self.ref = upload(self.doc,'签发须知','首版核对签发单位。')
            self.new = files.import_file(self.doc,dict(replace=self.ref,head=1),'签发须知.md',
                                         ('新版核对签发单位。'+'逐件清点。'*100+'外院复核原件。').encode())
            unused = upload(self.doc,'失效资料','作废通知书。')
            library.set_state(self.doc, dict(ref=unused,action='disable'))
            knowledge.save_version(self.doc,note(review=False,title='草稿未通过',body='未审稿特有短语。'))
            temporary = knowledge.save_version(self.doc,note(title='只保留版本',body='待停用专有短语。'))
            knowledge.disable(self.doc,dict(id=temporary['id'],revision=1,confirmed=True,request_id='stop',reason='停用'))
            library.save_asset(self.doc,dict(kind='article',category='门诊须知',title='公开资料',body='核对清单数字。',
                                             summary='公开文本',publish=True))
            proposals.stage(self.doc,'改稿',dict(draft=1,eid=1,version=2),dict(title='外来',body='新稿待核实。'))
        self.known = self.chunks()
        self.assertTrue(self.known)
        self.assertNotIn('首版核对',j(self.known))
        self.assertIn('新版核对',j(self.known))
        qa_recovery.copy_verified(self.path,self.before)

    def chunks(self):
        return [list(r) for r in self.c.execute('SELECT * FROM chunks ORDER BY kind,ref,place,body')]

    def match(self):
        self.assertEqual(self.chunks(),self.known)
        self.assertTrue(search(self.c,'签发单位',['literature']))
        for txt in ('作废通知','未审稿特有','新稿待核实','待停用专有','首版核对'):
            self.assertNotIn(txt,j(self.chunks()))
        with closing(connect(self.before)) as source:
            for table in ('member','enrollment','draft_reference','task','reading','attachment','kb_version',
                          'knowledge_item','knowledge_version','wiki_entry','knowledge_proposal','todo','document'):
                query = 'SELECT * FROM '+table+' ORDER BY rowid'
                self.assertEqual(list(source.execute(query)),list(self.c.execute(query)))
        workspace.check_database(self.c)

    def test_interrupt_before_write_during_write_and_at_cutover(self):
        for point in ('prepared','writing','verified'):
            with self.subTest(point=point):
                def interrupt(phase,n):
                    if point==phase and n>=2:
                        self.match()
                        raise KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt):
                    qa_reindex.rebuild(self.path,interrupt)
                self.match()
                self.assertTrue(self.temp.is_file())
                self.assertEqual(self.temp.stat().st_mode & 0o777,0o600)
                result = qa_reindex.rebuild(self.path)
                self.assertGreaterEqual(result['resumed'],2)
                self.assertFalse(self.temp.exists())
                self.match()

    def test_empty_index_resumes_in_new_connection_with_checked_tokens(self):
        with self.c:
            self.c.execute('DELETE FROM chunks')
        def stop(phase,n):
            if phase=='ready':
                raise RuntimeError('暂停')
        with self.assertRaisesRegex(RuntimeError,'暂停'):
            qa_reindex.rebuild(self.path,stop)
        self.assertEqual(self.chunks(),[])
        with closing(sqlite3.connect(self.temp)) as work,work:
            work.execute("UPDATE completed SET encoded='失效数据' WHERE rowid=1")
        real = catalog.index_tokens
        with patch.object(catalog,'index_tokens',wraps=real) as tokens:
            result=qa_reindex.rebuild(self.path)
            self.assertEqual(result['documents']-result['resumed'],1)
            self.assertTrue(tokens.called)
            self.assertLess(tokens.call_count,len(self.known))
        self.match()
        self.assertEqual(qa_reindex.rebuild(self.path)['sha256'],result['sha256'])
        self.match()

    def test_change_during_rebuild_rechecks_state_before_install(self):
        def disable(phase,n):
            if phase=='ready':
                with self.c:
                    library.set_state(self.doc,dict(ref=self.ref,head=2,action='disable'))
        with self.assertRaisesRegex(RuntimeError,'更新'):
            qa_reindex.rebuild(self.path,disable)
        self.assertFalse(search(self.c,'签发单位',['literature']))
        result=qa_reindex.rebuild(self.path)
        self.assertTrue(result['resumed'])
        self.assertFalse(search(self.c,'签发单位',['literature']))
        self.assertEqual(files.file_info(self.c,self.ref)['state'],'已停用')

    def test_invalid_path_or_external_progress_file_not_overwritten(self):
        for bad in ('main.sqlite3','qa-unknown.sqlite3','qa-xx.db'):
            with self.assertRaises(ValueError):
                qa_reindex.rebuild(self.path.with_name(bad))
        self.temp.symlink_to(self.before)
        with self.assertRaises(ValueError):
            qa_reindex.rebuild(self.path)
        self.assertTrue(self.temp.is_symlink())
        self.temp.unlink()
        self.temp.write_bytes(b'existing')
        os.chmod(self.temp,0o600)
        with self.assertRaises((ValueError,sqlite3.DatabaseError)):
            qa_reindex.rebuild(self.path)
        self.assertEqual(self.temp.read_bytes(),b'existing')
        self.match()
