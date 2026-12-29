"""文件原件、当前版与解析隔离。仅使用自编的短文本和临时工作库。"""
import base64
from contextlib import closing
import hashlib
from pathlib import Path
import tempfile
import unittest

from catalog import connect, j, scalar
from core import DOCTOR, Fault, Scope
import knowledge
import library
import workspace


def file_data(name, body, **kw):
    raw = body if isinstance(body, bytes) else body.encode()
    return dict(name=name, data=base64.b64encode(raw).decode(), **kw)


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='qa-files-')
        self.addCleanup(self.folder.cleanup)
        self.path = workspace.initialize(Path(self.folder.name) / 'qa-blank.sqlite3', 'blank')
        self.c = connect(self.path)
        self.addCleanup(self.c.close)
        self.doc = Scope(self.c, DOCTOR)

    def upload(self, name, body, **kw):
        with self.c:
            return library.upload(self.doc, file_data(name, body, **kw))

    def test_blank_idempotent_search_immutable_and_explicit_collision(self):
        first = '# 清点\n\n## 第一步\n核对流水码。\n\n|次数|单位|\n|---|---|\n|3|份|\n\n[^1]: 不收空白页。'
        v1 = self.upload('门诊.md', first)
        self.assertEqual(v1['version'], 1)
        again = self.upload('改名后.md', first)
        self.assertEqual(again['ref'], v1['ref'])
        self.assertTrue(again['duplicate'])
        conflict = self.upload('门诊.md', '# 第二版\n\n核实不同清单。')
        self.assertEqual(conflict['collision'][0]['ref'], v1['ref'])
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM kb_version'), 1)
        second = self.upload('门诊.md', '# 第二版\n\n核实不同清单。', replace=v1['ref'], head=1)
        self.assertEqual((second['ref'], second['version']), (v1['ref'], 2))
        with self.assertRaises(Fault):
            self.upload('门诊.md', '另一个窗口', replace=v1['ref'], head=1)
        old = library.detail(self.doc, v1)
        self.assertEqual(old['page']['body'], first)
        self.assertIn('第一步', j(old['outline']))
        self.assertEqual(library.get_original(self.doc, v1), ('门诊.md', first.encode()))
        self.assertEqual(old['sha256'], hashlib.sha256(first.encode()).hexdigest())
        self.assertFalse(library.listing(self.doc, dict(q='流水码')))
        self.assertEqual(len(library.listing(self.doc, dict(q='不同清单'))), 1)
        alt = self.upload('门诊.md', '另一个作者', separate=True)
        self.assertNotEqual(alt['ref'], v1['ref'])
        for table in ('member', 'program', 'task', 'enrollment', 'knowledge_item', 'todo'):
            self.assertFalse(scalar(self.c, 'SELECT count(*) FROM ' + table))
        with closing(connect(self.path)) as other:
            self.assertEqual(library.detail(Scope(other, DOCTOR), second)['current'], 2)
            workspace.check_database(other)

    def test_failed_revision_never_evicts_valid_text_and_manual_source_is_linked(self):
        v1 = self.upload('便笺.txt', '核对手册与单据。')
        v2 = self.upload('便笺.txt', b'\xff\xfe', replace=v1['ref'], head=1)
        self.assertEqual(v2['state'], '解析失败')
        self.assertEqual(library.detail(self.doc, dict(ref=v1['ref']))['page']['body'], '核对手册与单据。')
        failed = library.detail(self.doc, v2)
        self.assertIn('UTF-8', failed['error'])
        self.assertNotIn('page', failed)
        self.assertEqual(library.get_original(self.doc, v2)[1], b'\xff\xfe')
        with self.c:
            fixed = library.supplement(self.doc, dict(ref=v1['ref'], head=2, body='逐页补录：先核对单据。',
                                                     confirmed=True, request_id='fix-1'))
        info = library.detail(self.doc, fixed)
        self.assertEqual(info['version'], 3)
        self.assertEqual(info['supplements'], 2)
        self.assertIn('人工', info['engine'])
        self.assertEqual(library.get_original(self.doc, v2)[1], b'\xff\xfe')

    def test_retire_invalidates_linked_versions_and_never_restores_permission(self):
        original = self.upload('告知.txt', '保留副本。')
        ref = original['ref']
        with self.c:
            knowledge.save(self.doc, dict(review=True, confirmed=True, request_id='save', title='附件提示',
                           kind='note', body='留副本', keywords='副本', applies='清单', exceptions='无',
                           limits='仅供测试', source='虚构清单', origin=dict(ref=ref, version=1)))
            library.set_state(self.doc, dict(ref=ref, action='disable', head=1))
        self.assertFalse(scalar(self.c, 'SELECT active FROM knowledge_item'))
        self.assertFalse(scalar(self.c, 'SELECT count(*) FROM chunks WHERE ref=?', ref))
        with self.c:
            library.set_state(self.doc, dict(ref=ref, action='enable', head=1))
        self.assertFalse(scalar(self.c, 'SELECT active FROM knowledge_item'))
        self.assertEqual(library.detail(self.doc, original)['dependencies'][0]['title'], '附件提示')
        with self.assertRaises(Fault):
            library.set_state(self.doc, dict(ref=ref, action='delete'))

    def test_missing_pages_readable_but_not_a_complete_reference(self):
        part = self.upload('补录说明.txt', '先核对。\f\f末页例外。')
        data = library.detail(self.doc, part)
        self.assertEqual(data['parse_state'], '部分可读')
        self.assertEqual(data['missing'], [2])
        self.assertEqual(library.detail(self.doc, dict(part, page=3))['page']['body'], '末页例外。')
        self.assertEqual(len(data['outline']), 2)
        with self.assertRaises(Fault):
            knowledge.read_origin(self.c, dict(ref=part['ref'], version=1))

    def test_refuse_cross_role_cross_workspace_paths_and_malformed_text(self):
        v1 = self.upload('备忘.md', '这是一段私有文字。')
        patient = Scope(self.c, None, bound_member=1)
        for fn in (library.listing, library.detail, library.get_original, library.upload, library.supplement):
            with self.subTest(fn=fn), self.assertRaises(Fault):
                fn(patient, v1)
        for name in ('../测试.md', 'test.exe', 'a\\b.md', '.md'):
            with self.assertRaises(Fault):
                self.upload(name, '非空')
        for bad in (b' \n\t', b'\x00not-text'):
            self.assertEqual(self.upload('无效.txt', bad, separate=True)['state'], '解析失败')
        with closing(workspace.memory('blank')) as other, self.assertRaises(Fault):
            library.get_original(Scope(other, DOCTOR), v1)
