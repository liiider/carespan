"""V29–30。虚构样本按需生成，完整离线测试需要独立的 Docling 解释器和预置模型。"""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import zlib

from catalog import connect, scalar
from core import DOCTOR, Scope
import files
import library
import parse_jobs
from test_files import file_data
import workspace


class ParserQueue(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='qa-documents-')
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.path = workspace.initialize(self.root / 'qa-local.sqlite3', 'blank')
        self.c = connect(self.path)
        self.addCleanup(self.c.close)
        self.doc = Scope(self.c, DOCTOR)

    def upload(self, name, body, **kw):
        with self.c:
            return library.upload(self.doc, file_data(name, body, **kw))

    def test_stop_preserves_ready_files_and_does_not_copy_raw_data_to_logs(self):
        old = self.upload('流转.md', '原来的收件记录。')
        job = self.upload('流转.pdf', b'%PDF-private-mark', replace=old['ref'], head=1)
        self.assertEqual(job['state'], '排队中')
        with patch.dict(os.environ, CARESPAN_DISABLE_PARSER='1'), patch('subprocess.run', side_effect=AssertionError):
            self.assertTrue(parse_jobs.run_one(self.c))
            self.assertFalse(parse_jobs.run_one(self.c))
            data = library.detail(self.doc, job)
            self.assertEqual(data['parse_state'], '失败')
            self.assertIn('未启用', data['error'])
            self.assertNotIn('private-mark', json.dumps(data))
            self.assertEqual(library.get_original(self.doc, job)[1], b'%PDF-private-mark')
            self.assertEqual(library.detail(self.doc, dict(ref=old['ref']))['page']['body'], '原来的收件记录。')
            self.assertEqual(self.upload('无模型.txt', '不依赖解析器。')['state'], '已就绪')

    def test_interruption_lease_late_result_and_repeated_retry(self):
        job = self.upload('复核.pptx', b'PK-qa')
        original, _, raw = parse_jobs.claim(self.c)
        self.assertEqual(raw, b'PK-qa')
        self.assertEqual(library.detail(self.doc, job)['parse_state'], '解析中')
        with closing(connect(self.path)) as restarted:
            self.assertIsNone(parse_jobs.claim(restarted))
            with restarted:
                restarted.execute("UPDATE kb_job SET started='2000-01-01 01:01:01'")
            new, _, _ = parse_jobs.claim(restarted)
            self.assertNotEqual(original, new)
            self.assertFalse(parse_jobs.store_result(self.c, original, dict(pages=['迟到'], engine='test')))
            parse_jobs.store_result(restarted, new, parse_jobs.failure('测试重启'))
        with self.c:
            for _ in range(3):
                self.assertEqual(library.set_state(self.doc, dict(job, action='retry'))['state'], '排队中')
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM kb_job'), 1)
        with patch('parse_jobs.parse', return_value=dict(pages=['新内容'], engine='test')):
            parse_jobs.run_one(self.c)
        self.assertEqual(library.detail(self.doc, job)['page']['body'], '新内容')
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM kb_version'), 1)
        with self.c:
            library.set_state(self.doc, dict(job, action='retry'))
            library.set_state(self.doc, dict(job, action='disable'))
        with patch('parse_jobs.parse', return_value=dict(pages=['新版'], engine='test')):
            parse_jobs.run_one(self.c)
        self.assertEqual(library.detail(self.doc, job)['page']['body'], '新内容')
        self.assertFalse(scalar(self.c, 'SELECT count(*) FROM chunks'))
        self.assertTrue(library.detail(self.doc, job)['disabled'])

    def test_timeout_is_visible_and_temporary_result_removed(self):
        work = []
        def terminate(*args, **kw):
            work.append(Path(kw['cwd']))
            self.assertEqual(kw['env']['HF_HUB_OFFLINE'], '1')
            self.assertNotIn('SECRET_TEST', kw['env'])
            self.assertNotIn('http', str(args))
            raise subprocess.TimeoutExpired('test', 1)
        with patch('parse_jobs.runtime', return_value=(Path(sys.executable), self.root)), \
                patch.dict(os.environ, SECRET_TEST='ignore', CARESPAN_DISABLE_PARSER='0'), \
                patch('parse_jobs.command', return_value=['test']), patch('subprocess.run', side_effect=terminate):
            self.assertIn('超时', parse_jobs.parse('pdf', b'%PDF-test')['error'])
        self.assertFalse(work[0].exists())

    @unittest.skipUnless(sys.platform == 'darwin', '仅在 macOS 验证 sandbox-exec')
    def test_worker_os_denies_network_and_other_files_without_python_hook(self):
        py, models = parse_jobs.runtime()
        if not py.is_file():
            self.skipTest('需安装独立 Docling 环境')
        work = self.root / 'job'
        work.mkdir()
        marker = self.root / 'other-job.txt'
        marker.write_text('另一个虚构任务')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            code = f"""
import socket
from pathlib import Path
Path('result').write_text('ok')
for op in (lambda: Path({str(marker)!r}).read_bytes(),
           lambda: socket.create_connection({listener.getsockname()!r}, timeout=1)):
    try:
        op()
    except PermissionError:
        continue
    raise SystemExit('隔离边界失效')
"""
            cmd = parse_jobs.command(py, models, work.resolve(), 'pdf')
            subprocess.run(cmd[:-3] + ['-c', code], cwd=work, env={'HOME':str(work)},
                           check=True, timeout=10)
        self.assertEqual((work / 'result').read_text(), 'ok')

    def test_five_real_formats_offline_and_unreadable_sources(self):
        py, models = parse_jobs.runtime()
        if not py.is_file() or not models.is_dir() or os.environ.get('CARESPAN_DISABLE_PARSER') == '1':
            self.skipTest('需安装独立 Docling 环境和离线权重')
        subprocess.run([str(py), '-IB', str(Path(__file__).with_name('docling_samples.py')), str(self.root)],
                       timeout=30, check=True)
        md = ('# 资料清点规则\n已交清晰材料无需重复上传。\n\n|项目|数值|单位|\n|---|---|---|\n'
              '|虚构读数|6.2|mmol/L|\n\n脚注：请另核对次页限制。\n\f## 材料例外\n外院材料必须先核对页码，不能推定完整。')
        for n, name in enumerate(('笔记.md', '说明.txt', 'normal.pdf', 'sample.docx', 'sample.pptx')):
            with self.subTest(name=name):
                body = ((md if not n else md.replace('#', '')).encode() if n < 2 else (self.root / name).read_bytes())
                r = self.upload(name, body, separate=True)
                if n >= 2:
                    self.assertTrue(parse_jobs.run_one(self.c))
                v = library.detail(self.doc, r)
                self.assertEqual(v['parse_state'], '可查阅', v['error'])
                self.assertEqual(v['sha256'], files.sha(body))
                self.assertEqual(library.get_original(self.doc, r)[1], body)
                self.assertTrue(self.upload(name, body)['duplicate'])
                pages = files.version_pages(self.c, r['ref'], 1)
                content = ''.join(p['body'] for p in pages).replace(' ', '')
                for word in ('无需重复上传', '项目', '数值', '单位', '6.2', 'mmol/L', '脚注', '外院材料', '不能推定完整'):
                    self.assertIn(word, content)
                if n >= 2:
                    self.assertIn('Docling', v['engine'])
                    data = scalar(self.c, 'SELECT structure FROM kb_version WHERE ref=?', r['ref'])
                    self.assertTrue(json.loads(zlib.decompress(data))['texts'])
                if n != 3:
                    self.assertIn('外院', pages[1]['body'])
        self.assertEqual(scalar(self.c, 'SELECT count(*) FROM kb_version'), 5)
        for name in ('blank.pdf', 'scan.pdf', 'broken.pdf'):
            raw = b'%PDF-1.4\nbroken' if name.startswith('broken') else (self.root / name).read_bytes()
            job = self.upload(name, raw)
            parse_jobs.run_one(self.c)
            view = library.detail(self.doc, job)
            if name.startswith('blank'):
                self.assertEqual(view['parse_state'], '部分可读')
                self.assertIn(2, view['missing'])
            else:
                self.assertEqual(view['parse_state'], '失败')
                self.assertTrue(view['error'])
                self.assertNotIn('page', view)
            self.assertEqual(library.get_original(self.doc, job)[1], raw)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as package:
            package.writestr('word/document.xml', '<test/>')
            package.writestr('[Content_Types].xml', '<test/>')
            package.writestr('word/_rels/document.xml.rels',
                             '<Relationships><Relationship TargetMode="External" Target="https://invalid.example"/>'
                             '</Relationships>')
        self.assertIn('外部资源', parse_jobs.parse('docx', buf.getvalue())['error'])
        workspace.check_database(self.c)

    def test_interrupt_real_job_then_restart_in_a_fresh_queue(self):
        py, models = parse_jobs.runtime()
        if not py.is_file() or not models.is_dir() or os.environ.get('CARESPAN_DISABLE_PARSER') == '1':
            self.skipTest('需安装独立 Docling 环境和离线权重')
        from docling_samples import make_pdf
        raw = make_pdf()
        original = self.upload('中断演练.pdf', raw)
        class Interrupted(Exception):
            pass

        work = []
        def crash(cmd, input, timeout, **kw):
            work.append(kw['cwd'])
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, **kw) as job:
                job.stdin.write(input)
                job.stdin.close()
                time.sleep(0.3)
                self.assertIsNone(job.poll())
                job.terminate()
                job.wait(5)
            raise Interrupted()
        with patch('parse_jobs.subprocess.run', crash), self.assertRaises(Interrupted):
            parse_jobs.run_one(self.c)
        self.assertFalse(Path(work[0]).exists())
        self.assertEqual(library.detail(self.doc, original)['parse_state'], '解析中')
        self.assertEqual(library.get_original(self.doc, original)[1], raw)
        # 只前移本测试任务的租约，不需要测试机空等三分钟。
        with self.c:
            self.c.execute("UPDATE kb_job SET started='2001-01-01 10:00:00'")
        queue = parse_jobs.Queue(self.path)
        try:
            queue.wake()
            end = time.monotonic() + 155
            while time.monotonic() < end and queue.worker:
                time.sleep(.1)
        finally:
            queue.stop()
        self.assertEqual(library.detail(self.doc, original)['parse_state'], '可查阅')
        self.assertEqual(scalar(self.c,'SELECT count(*) FROM kb_version'), 1)
        self.assertEqual(scalar(self.c,'SELECT count(*) FROM kb_job WHERE finished IS NOT NULL'), 1)
