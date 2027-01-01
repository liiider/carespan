"""只检查 R1 第二轮的样本、可见性和预先确定的取证约定，不启动模型。"""
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import qa_r1_round as run
import qa_r1_cases as cases
from qa_r1_reports import make
from catalog import j

READY=(Path('/System/Library/Fonts/STHeiti Light.ttc').is_file() and
       all(importlib.util.find_spec(m) for m in ('reportlab','fitz')))


@unittest.skipUnless(READY,'第二轮虚构 PDF 需演练机字体、ReportLab 与 PyMuPDF')
class WorkingCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data,cls.delta=run.projections()

    def test_selection(self):
        self.assertEqual(len(self.data),14)
        self.assertEqual(len(list(run.ordered())),28)
        self.assertEqual({k:len(v) for k,v in cases.STORIES.items()},dict(A=1,B=8,C=10,D=5,E=3))
        self.assertEqual(len({v['task']['doctor'] for v in self.data.values()}),2)
        for k,v in self.data.items():
            self.assertTrue(set(run.checks.CHECKS[k][0].split())<=v['items'].keys())
            self.assertEqual('\n\n'.join(z['text'] for z in v['items'].values() if z['group']=='医生说明'),
                             cases.preferences(v['task']))
            self.assertTrue(1000<=len(cases.preferences(v['task']))<=3000)

    def test_no_service_and_no_writes(self):
        with tempfile.TemporaryDirectory(prefix='qa-work-check-') as tmp:
            with cases.example(cases.task('03'),tmp) as (d,e,n):
                self.assertEqual(d.db.execute('PRAGMA query_only').fetchone()[0],1)
                with self.assertRaises(sqlite3.OperationalError):
                    d.db.execute('UPDATE meta SET value=value')

    def test_exact_wire_payload(self):
        for k,v in self.data.items():
            for spec in v['requests'].values():
                self.assertNotIn('tools',spec)
                self.assertEqual(spec['model'],'Qwen2.5-14B-Instruct-Q4_K_M')
                self.assertNotIn(run.checks.CHECKS[k][1],j(spec))
                for marker in cases.FORBID:
                    self.assertNotIn(marker,j(spec))
            body=json.loads(v['requests']['direct']['messages'][1]['content'])
            expected={z['id']:[z['title'],z['text']] for z in v['items'].values()}
            self.assertEqual({sid:data for a in body['资料'].values() for sid,*data in a},expected)
        self.assertEqual(len(set(v['requests']['direct']['messages'][0]['content']
                                 for v in self.data.values())),1)

    def test_change_one_factor(self):
        self.assertEqual(self.delta['D'],['K4'])
        self.assertEqual(self.delta['C'],['M8','X1'])
        for key,base in cases.VARIANTS.items():
            a,b=self.data[key],self.data[base]
            self.assertEqual(a['task']['question'],b['task']['question'])
            self.assertEqual(a['task']['patient'],b['task']['patient'])
            self.assertEqual(set(a['items']) ^ set(b['items']),set(self.delta[key]) - {'F1','M8','X1','K4','Z'})
        self.assertIn('+0.4',self.data['06']['items']['X1']['text'])
        self.assertIn('-0.4',self.data['C']['items']['X1']['text'])
        self.assertNotIn('6.9',j(self.data['C']['requests']))

    def test_reference_boundaries(self):
        self.assertEqual(self.data['07']['pdfs']['A1']['sha'],self.data['B']['pdfs']['A1']['sha'])
        self.assertFalse(self.data['B']['pdfs']['A1']['readable'])
        self.assertNotIn('R1.1',self.data['B']['items'])
        for v in self.data.values():
            for k,p in v['pdfs'].items():
                self.assertEqual(p['sha'],make(k)['sha'])
        items=self.data['08']['items']
        self.assertEqual([x['deps'] for x in items.values() if x.get('deps')],
                         [['R3.1','R8.1'],['R3.2','R8.2']])
        self.assertIn('mg/L',items['R3.3']['text'])
        self.assertIn('mg/24h',items['R8.3']['text'])

    def test_fresh_samples_are_identical(self):
        self.assertEqual(run.projections()[0],self.data)
