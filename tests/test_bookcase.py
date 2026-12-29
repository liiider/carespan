"""V31。空库只读对照、指名、缺口、撤权与导出。"""
from contextlib import closing
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch
import zipfile

from catalog import j, scalar
from core import DOCTOR, Fault, Scope
import library
import model
from test_files import file_data
import workspace

Q = '按我的笔记，复查前怎么核对资料？外院材料有什么例外？和这份指南哪里不同？'
NOTE = '# 门诊\n\n复查前先核对收件号和采集日。\n\n## 例外\n外院材料须核对盖章。'
GUIDE = '复查前核对采集日和份数。\f例外：外院材料须核对页数。'
LOCAL = dict(model='qa', provider='local', deployment_mode='private')


class Bookcase(unittest.TestCase):
    def setUp(self):
        self.c = workspace.memory('blank')
        self.addCleanup(self.c.close)
        self.doc = Scope(self.c, DOCTOR)
        self.note = self.upload('门诊笔记.md', NOTE)
        self.guide = self.upload('复查指南.txt', GUIDE)

    def upload(self, name, body, **data):
        with self.c:
            return library.upload(self.doc, file_data(name, body, **data))

    def ask(self, q=Q, cfg=None, **data):
        import bookcase
        return bookcase.ask(self.doc, dict(question=q, **data), cfg or model.disabled('private'))

    def test_zero_plans_read_versions_and_gap_without_generation(self):
        with patch('model.complete', side_effect=AssertionError):
            ans = self.ask()
            self.assertEqual(ans['mode'], '原文检索')
            self.assertEqual({x['ref'] for x in ans['sources']}, {self.note['ref'], self.guide['ref']})
            for src in ans['sources']:
                self.assertEqual(src['version'], 1)
                self.assertIn(src['body'], library.detail(self.doc, dict(src, page=src['place']))['page']['body'])
            self.assertIn('待核对', ans['summary'])
            self.assertIn('盖章', j(ans))
            self.assertIn('页数', j(ans))
            single = self.ask('外院怎么处理？', ref=self.guide['ref'], version=1)
            self.assertNotIn('盖章', j(single))
            self.assertTrue(self.ask('《未提供的清单》怎么写？')['gaps'])
            self.assertFalse(self.ask('《未提供的清单》怎么写？')['sources'])
            self.assertTrue(self.ask('有没有红丝带规范')['gaps'])
            self.assertEqual(self.ask(cfg=dict(LOCAL, deployment_mode='cloud'))['mode'], '原文检索')
        for table in ('member', 'program', 'enrollment', 'task', 'todo', 'message', 'knowledge_item'):
            self.assertEqual(scalar(self.c, 'SELECT count(*) FROM ' + table), 0)

    def test_local_model_can_only_select_existing_passages_and_exception_stays(self):
        def response(messages, emit, cfg, **kw):
            self.assertIn('外院材料须核对盖章', j(messages))
            self.assertIn('须核对页数', j(messages))
            return j({'重点': [1, 2]}), {'model': 'qa', 'end': 'stop'}
        with patch('model.complete', response):
            result = self.ask(cfg=LOCAL)
            self.assertEqual(result['mode'], '助手整理')
            self.assertTrue(result['focus'])
            self.assertIn('须核对盖章', j(result['sources']))
        with patch('model.complete', return_value=('{"重点":[672],"理由":"杜撰的来源"}', {})):
            result = self.ask(cfg=LOCAL)
            self.assertNotIn('杜撰', j(result))
            self.assertEqual(result['mode'], '原文检索')

    def test_doctor_only_no_spoofed_parameters_and_stale_read(self):
        import bookcase
        with self.assertRaises(Fault):
            bookcase.ask(Scope(self.c, None, bound_member=1), dict(question=Q), LOCAL)
        for args in [dict(version=1), dict(ref='../../'), dict(ref=self.note['ref'], version=2),
                     dict(eid=3), dict(scope='patient'), dict(files=['my file'])]:
            with self.assertRaises(Fault):
                self.ask(**args)
        def mutate(*args, **kw):
            with self.c:
                library.set_state(self.doc, dict(self.guide, action='disable'))
            return j({'重点': [1]}), {'model': 'qa'}
        with patch('model.complete', mutate), self.assertRaises(Fault) as stale:
            self.ask(cfg=LOCAL)
        self.assertEqual(stale.exception.status, 409)
        self.assertNotIn('须核对页数', j(self.ask()))
        with self.assertRaises(Fault):
            self.ask(ref=self.guide['ref'], version=1)

    def test_ambiguous_file_partial_and_shutoff(self):
        other = self.upload('门诊笔记.md', '核对时的其他规则。', separate=True)
        res = self.ask('查看《门诊笔记》')
        self.assertFalse(res['sources'])
        self.assertEqual(len(res['choices']), 2)
        self.assertIn('同名', j(res['gaps']))
        self.assertIn('其他规则', j(self.ask(ref=other['ref'], version=1)))
        self.upload('缺页.txt', '无需重复。\f\f但是必须查原件。')
        with patch('model.complete', side_effect=AssertionError):
            partial = self.ask('请读《缺页》', cfg=LOCAL)
            self.assertIn('2', j(partial['gaps']))
            self.assertIn('缺页', j(partial))
            with patch.dict(os.environ, CARESPAN_DISABLE_READER='1'):
                self.assertFalse(self.ask()['sources'])
                self.assertIn('核对', library.detail(self.doc, self.note)['page']['body'])

    def test_export_links_and_optional_originals(self):
        import bookcase
        with self.assertRaises(Fault):
            bookcase.export(Scope(self.c, None, bound_member=1), {})
        with self.assertRaises(Fault):
            bookcase.export(self.doc, {'originals': '1'})
        with self.assertRaises(Fault):
            bookcase.export(self.doc, {'ref': 'someone'})
        for original in (False, True):
            params = {'originals':'1', 'confirmed':'1'} if original else {}
            with zipfile.ZipFile(BytesIO(bookcase.export(self.doc, params))) as z:
                names = z.namelist()
                for filename in ('INDEX.md', 'PROFILE.md', 'CHANGELOG.md', 'sources.json'):
                    self.assertIn(filename, names)
                sources = json.loads(z.read('sources.json'))['files']
                self.assertEqual(len(sources), 2)
                for r in sources:
                    self.assertIn(r['path'], z.read('INDEX.md').decode())
                    self.assertIn('核对', z.read(r['path']).decode())
                    self.assertEqual('original' in r, original)
                    if original:
                        self.assertEqual(z.read(r['original']), library.get_original(self.doc, r)[1])
                self.assertFalse(any('..' in x or x.startswith('/') for x in names))
        with closing(workspace.memory('blank')) as other:
            with zipfile.ZipFile(BytesIO(bookcase.export(Scope(other, DOCTOR), {}))) as z:
                self.assertFalse(json.loads(z.read('sources.json'))['files'])
