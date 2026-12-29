"""持久化排队，事务外启动独立本地解析进程。仅以任务令牌提交一次。"""
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading

from catalog import HERE, connect, one, scalar
from core import Fault, ZONE, stamp
import files

SERVICE = HERE / 'parser_service'
HOME = HERE / '.carespan/m5'
TIMEOUT = 150


def runtime():
    python = Path(os.environ.get('CARESPAN_DOCLING_PYTHON', HOME / 'parser/bin/python')).absolute()
    models = Path(os.environ.get('CARESPAN_DOCLING_MODELS', HOME / 'artifacts')).resolve()
    return python, models


def command(py, models, folder, ext):
    script = SERVICE / 'worker.py'
    base = [str(py), '-IB', str(script), ext, str(models)]
    if sys.platform == 'darwin':
        return ['/usr/bin/sandbox-exec', '-D', 'WORK='+str(folder), '-D', 'VENV='+str(py.parent.parent),
                '-D', 'PYHOME='+str(py.resolve().parent.parent), '-D', 'MODELS='+str(models),
                '-D', 'SCRIPT='+str(script), '-f', str(SERVICE / 'worker.sb'), *base]
    if sys.platform.startswith('linux') and shutil.which('bwrap'):
        roots = ['/usr', '/lib', '/lib64', str(py.resolve().parent.parent), str(py.parent.parent), str(script)]
        if models.is_dir():
            roots.append(str(models))
        read = [arg for path in dict.fromkeys(roots) if Path(path).exists() for arg in ('--ro-bind', path, path)]
        return ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', *read, '--proc', '/proc',
                '--dev', '/dev', '--bind', str(folder), str(folder), '--chdir', str(folder), *base]
    raise Fault('本机缺少离线隔离工具，请配置独立解析环境后重试。')


def failure(message):
    return dict(engine='Docling', error=message, pages=[])


def parse(ext, raw, *, timeout=TIMEOUT, diagnose=False):
    py, models = runtime()
    if os.environ.get('CARESPAN_DISABLE_PARSER') == '1' or not py.is_file():
        return failure('本机解析服务未启用。可先查阅 MD、TXT，或人工补录。')
    if ext not in ('pdf', 'docx', 'pptx'):
        return failure('不支持的格式。')
    try:
        with tempfile.TemporaryDirectory(prefix='carespan-parse-') as work:
            folder = Path(work).resolve()
            env = dict(PATH='/usr/bin:/bin', LANG='en_US.UTF-8', HOME=str(folder), TMPDIR=str(folder),
                       XDG_CACHE_HOME=str(folder), HF_HOME=str(folder), HF_HUB_OFFLINE='1',
                       HF_HUB_DISABLE_TELEMETRY='1', TRANSFORMERS_OFFLINE='1', DO_NOT_TRACK='1',
                       TOKENIZERS_PARALLELISM='false', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='1')
            cmd = command(py, models, folder, ext)
            result = subprocess.run(cmd + (['--diagnose'] if diagnose else []), input=raw,
                                    cwd=folder, env=env, timeout=timeout, close_fds=True,
                                    stdout=subprocess.DEVNULL, stderr=None if diagnose else subprocess.DEVNULL)
            output = folder / 'result.json'
            if result.returncode or not output.is_file() or output.is_symlink() or output.stat().st_size > 48 << 20:
                return failure('解析进程中断或结果过大，请重试或分册导入。')
            data = json.loads(output.read_text(encoding='utf-8'))
            if (not isinstance(data, dict) or set(data) - {'pages', 'engine', 'structure', 'uncertain', 'error'}
                    or not isinstance(data.get('pages'), list) or not isinstance(data.get('engine'), str)
                    or not isinstance(data.get('error', ''), str) or not isinstance(data.get('uncertain', []), list)
                    or not all(type(p) is int and 0 < p <= len(data['pages']) for p in data.get('uncertain', []))):
                return failure('解析返回格式不正确。')
            return data
    except Fault as error:
        return failure(error.reason)
    except subprocess.TimeoutExpired:
        return failure('解析超时，请重试或分册导入。')
    except (OSError, ValueError, subprocess.SubprocessError):
        return failure('无法读取解析结果，请检查本机服务后重试。')


def claim(c):
    """先领取、提交、再解析。过期任务重新排队，旧进程迟到的结果不被接纳。"""
    with c:
        c.execute('BEGIN IMMEDIATE')
        cutoff = (datetime.now(ZONE)-timedelta(seconds=TIMEOUT+30)).strftime('%Y-%m-%d %H:%M:%S')
        job = one(c, """SELECT * FROM kb_job WHERE finished IS NULL AND (started IS NULL OR started<?)
                        ORDER BY queued,rowid LIMIT 1""", cutoff)
        if not job:
            return None
        token = secrets.token_hex(16)
        c.execute('UPDATE kb_job SET started=?,token=? WHERE token=?', (stamp(), token, job['token']))
        key = job['ref'], job['version']
        c.execute("""UPDATE kb_version SET state='解析中' WHERE ref=? AND version=?
                     AND state IN ('排队中','解析中','失败')""", key)
        v = files.version_info(c, *key)
        try:
            name, raw = files.original(c, v)
        except Fault:
            name, raw = '', None
        return token, Path(name).suffix[1:].lower(), raw


def store_result(c, token, result):
    with c:
        c.execute('BEGIN IMMEDIATE')
        job = one(c, 'SELECT * FROM kb_job WHERE token=? AND finished IS NULL', token)
        if not job:
            return False
        ref, ver = job['ref'], job['version']
        c.execute('SAVEPOINT parse_result')
        try:
            saved = files.finish(c, ref, ver, **result)
        except (ValueError, Fault, TypeError):
            c.execute('ROLLBACK TO parse_result')
            result = failure('内容超出限制或文件已变化，请检查版本和原件。')
            saved = files.finish(c, ref, ver, **result)
        c.execute('RELEASE parse_result')
        c.execute('UPDATE kb_job SET finished=?,error=? WHERE token=?',
                  (stamp(), saved.get('error') or result.get('error', ''), token))
        return True


def run_one(c):
    job = claim(c)
    if not job:
        return False
    token, ext, raw = job
    result = parse(ext, raw) if isinstance(raw, bytes) else failure('原件校验失败，请检查已保存的文件。')
    store_result(c, token, result)
    return True


class Queue:
    """每个业务实例单工执行。没有待处理任务时不持有数据库连接。"""
    def __init__(self, path):
        self.path = path
        self.guard = threading.Lock()
        self.worker = None
        self.stopped = threading.Event()

    def wake(self):
        with self.guard:
            if not self.stopped.is_set() and self.worker is None:
                self.worker = threading.Thread(target=self.drain, name='document-parser', daemon=True)
                self.worker.start()

    def drain(self):
        try:
            with closing(connect(self.path)) as c:
                while not self.stopped.is_set():
                    if run_one(c):
                        continue
                    with self.guard:
                        pending = scalar(c, 'SELECT count(*) FROM kb_job WHERE finished IS NULL')
                        if not pending:
                            self.worker = None
                            return
                    self.stopped.wait(2)
        finally:
            with self.guard:
                if self.worker is threading.current_thread():
                    self.worker = None

    def stop(self):
        self.stopped.set()
        with self.guard:
            worker = self.worker
        if worker:
            worker.join(TIMEOUT+10)
