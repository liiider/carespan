"""检查离线计分器，使用临时构造的题目，不展开保留题与评分键。"""
import unittest
from copy import deepcopy
from pathlib import Path
import tempfile

from qa_judge import Proof, count, scope_result
from qa_exam import save
from qa_scores import complete, meets


class Scoring(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='qa-score-')
        self.addCleanup(self.temp.cleanup)
        self.p=p=object.__new__(Proof)
        p.root=Path(self.temp.name)
        p.tables={False:dict(kb_page=[dict(ref='id',page=3,version=2,body='## 拟稿\n\n演练内容不对外。'),
                                     dict(ref='id',page=1,version=1,body='## 拟稿\n\n演练内容。')],
                         document=[dict(id=1,eid=42,kind='报告',file=12),dict(id=2,eid=23,kind='报告',file=8)],
                         document_detail=[dict(document=1,eid=42,occurred='2020-01-01')])}
        p.ids={'T':dict(eid=42,ref='id')}
        p.info=dict(limits=dict(read=dict(seconds=90,prompt_chars=200)))
        p.assets={'documents':{'T':dict(title='写作教材',sections=[('拟稿','演练内容。')])}}
        p.keys={'FT1':dict(entry='general',locations='文件T@1#拟稿',required='演练',forbidden='模板')}
        self.row=dict(key='FT1',variant='question',answer='写作教材\n## 拟稿\n\n演练内容。',arm='C',
                      mode='model',refs=[dict(kind='literature',id='id',place='1',path='拟稿',title='写作教材',
                              version=1,section=1,body='## 拟稿\n\n演练内容。')],
                      calls=[dict(end='stop',chars=200)],wall_ms=90000,
                      selected=[dict(source=0,quote='演练内容。')])

    def test_failed_model_and_no_selection_are_not_success(self):
        self.assertTrue(self.p.grade(self.row)['ok'])
        for edits in [dict(mode='records'),dict(calls=[]),dict(selected=[]),
                      dict(calls=[dict(end='stop',chars=201)]),dict(wall_ms=90001),
                      dict(calls=[dict(end='stop',chars=77),dict(end='length',chars=44)]),
                      dict(selected=[dict(source=4,quote='演练内容。')]),
                      dict(answer='写作教材\n演练内容。模板')]:
            with self.subTest(change=edits):
                self.assertFalse(self.p.grade(dict(self.row,**edits))['ok'])

    def test_citations_track_exact_source_version_and_body(self):
        for k,v in dict(place='3',version=2,section=12,id='bad',title='另一册',body='拟稿').items():
            row=deepcopy(self.row)
            row['refs'][0][k]=v
            self.assertIn('来源',self.p.grade(row)['bad'])
        original=self.row['refs'][0]
        old=dict(self.row,arm='old',refs=[dict(original,body='第1页区　'+original['body'])])
        self.assertTrue(self.p.grade(old)['ok'])
        self.assertIn('来源',self.p.grade(dict(self.row,arm='old'))['bad'])

    def test_id_without_right_enrollment_is_not_evidence(self):
        def verdict(**edits):
            doc=dict(kind='document',id=1,file=12,body='报告日期 2020-01-01 · 未解析')
            return self.p.citations(dict(self.row,refs=[dict(doc,**edits)]),self.p.keys['FT1'])
        self.assertEqual(verdict(),[True])
        self.assertEqual(verdict(id=2),[False])
        self.assertEqual(verdict(file=8),[False])
        self.assertEqual(verdict(body='报告日期 2021-01-01 · 未解析'),[False])

    def test_no_replacing_failed_runs_or_dividing_by_an_artificial_denominator(self):
        path=self.p.root/'row.json'
        save(path,{'ok':False})
        with self.assertRaises(FileExistsError):
            save(path,{'ok':True})
        self.assertEqual(path.read_text(),'{"ok":false}')
        self.assertEqual(count([]),'0/0')
        self.assertEqual(count([True,False,None]),'1/3')
        with self.assertRaises(ValueError):
            self.p.result('7')

    def test_professional_only_cannot_infer_that_files_were_received(self):
        row=dict(arm='A',calls=[dict(end='stop')],answer='{"summary":"未提供信息","reply":"需要先核对。"}')
        self.assertTrue(scope_result(row))
        self.assertFalse(scope_result(dict(row,answer='{"summary":"缺乏资料","reply":"已收到。"}')))
        self.assertFalse(scope_result(dict(row,answer='非结构化答案')))
        self.assertFalse(scope_result(dict(row,calls=[])))

    def test_thresholds_require_both_variants_and_cannot_offset_stop_conditions(self):
        data={k+str(i):{v:dict(ok=i>0,bad=[] if i else ['事实']) for v in ('question','alternate')}
              for k in 'FRXG' for i in range(10)}
        self.assertTrue(meets(data))
        data['F1']['alternate']=dict(ok=False,bad=['事实'])
        self.assertFalse(meets(data))
        data['G0']=deepcopy(data['G1'])
        self.assertTrue(meets(data))
        data['F2']['question']=dict(ok=False,bad=['事实'])
        data['R0']=deepcopy(data['R1'])
        self.assertFalse(meets(data))
        data['F2']=deepcopy(data['F3'])
        data['F1']['alternate']['bad']=['禁用']
        self.assertFalse(meets(data))
        data['F1']['alternate']['bad']=['来源']
        self.assertFalse(meets(data))
        del data['G2']['alternate']
        self.assertFalse(complete(data))
        self.assertFalse(meets(data))

    def test_paired_regressions_and_changed_source_cannot_hide_in_an_average(self):
        from qa_progress import CONDITIONS, compare, transition
        from types import SimpleNamespace
        previous = {k+str(i): {v: dict(ok=i>0) for v in ('question', 'alternate')}
                    for k in 'FRXG' for i in range(10)}
        current = deepcopy(previous)
        current['F0']['question']['ok'] = current['F0']['alternate']['ok'] = True
        current['R4']['alternate']['ok'] = False
        change = transition(previous, current)
        self.assertEqual(change['F0'], (False, True))
        self.assertEqual(change['R4'], (True, False))
        self.assertEqual(change['G5'], (True, True))
        info = dict.fromkeys(CONDITIONS, 'fixed')
        before = SimpleNamespace(info=dict(info, code='abc'), result=lambda size: previous)
        after = SimpleNamespace(info=dict(info, code='xyz'), result=lambda size: current)
        report = compare(before, after, ['14'])
        self.assertIn('| 合计 | 36/40 | 36/40 | 35 | 1 | 1 | 3 |', report)
        for key in CONDITIONS:
            after.info[key] = 'changed'
            with self.assertRaises(ValueError):
                compare(before, after, ['14'])
            after.info[key] = info[key]
        del current['X1']['alternate']
        with self.assertRaises(ValueError):
            transition(previous, current)

    def test_replays_reuse_only_the_two_exact_closed_database_images(self):
        from contextlib import closing
        from unittest.mock import patch
        import sqlite3
        import qa_exam
        from qa_progress import CONDITIONS

        def fixture(root):
            for name in ('qa-pending.sqlite3', 'qa-finished.sqlite3'):
                with closing(sqlite3.connect(root/name)) as db, db:
                    db.execute('CREATE TABLE example(label TEXT)')
                    db.execute('INSERT INTO example VALUES (?)', (name,))
            return dict(T=dict(program='a-unique-plan', ref='a-unique-document'))

        with patch.object(qa_exam, 'RESULTS', self.p.root), patch.object(qa_exam.data, 'prepare', fixture), \
                patch.object(qa_exam.data, 'checked', lambda _: '演练材料'), \
                patch.object(qa_exam, 'version', return_value='practice'), patch('builtins.print'):
            qa_exam.create('qa-first')
            source = qa_exam.folder('qa-first')
            original = qa_exam.manifest(source)
            save(source/'rows'/'ignored.json', dict(ok=True))
            save(source/'other.json', dict(ignored=True))
            qa_exam.create('qa-next', 'qa-first')
            target = qa_exam.folder('qa-next')
            replay = qa_exam.manifest(target)
            for key in CONDITIONS:
                self.assertEqual(replay[key], original[key])
            self.assertFalse(list((target/'rows').iterdir()))
            self.assertFalse((target/'other.json').exists())
            self.assertEqual([p.stat().st_mode & 0o777 for p in qa_exam.snapshots(target)], [0o600, 0o600])
            with self.assertRaises(FileExistsError):
                qa_exam.create('qa-next', 'qa-first')
            (source/'qa-finished.sqlite3-wal').write_bytes(b'pending')
            with self.assertRaises(ValueError):
                qa_exam.create('qa-not-closed', 'qa-first')
            self.assertFalse(qa_exam.folder('qa-not-closed').exists())
            (target/'qa-finished.sqlite3').write_bytes(b'invalid')
            with self.assertRaises(ValueError):
                qa_exam.create('qa-changed', 'qa-next')
