"""实测虚构库专用。仅加载已校验的本地 GGUF，只在回环动态端口提供短期受保护服务。"""
import argparse
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

from qa_weights import ROOT, sources
from run_browser import run


def port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def health(number, key):
    client = http.client.HTTPConnection('127.0.0.1', number, timeout=2)
    try:
        client.request('GET', '/health', headers={'Authorization': 'Bearer ' + key})
        reply = client.getresponse()
        return reply.status == 200 and json.loads(reply.read())['status'] == 'ok'
    except (ConnectionError, TimeoutError, ValueError, OSError):
        return False
    finally:
        client.close()


def pressure():
    if sys.platform == 'darwin':
        value = subprocess.check_output(['/usr/bin/memory_pressure', '-Q'], text=True)
        match = re.search(r'(\d+)%', value)
        if match:
            return int(match[1])
    return None


def swap_mib():
    if sys.platform == 'darwin':
        count = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'vm.swapusage'], text=True)
        used = re.search(r'used =\s*([0-9.]+)M',count)
        if used:
            return float(used[1])
    return None


class LocalProcess:
    """内存保护先通知评测方，llama.cpp 完全退出前不得再提交新请求。"""
    def __init__(self, server, stop):
        self.server, self.stop = server, stop

    @property
    def pid(self):
        return self.server.pid

    def ensure_running(self):
        if self.stop.is_set():
            raise RuntimeError('内存保护已请求停模，保留已记录的尝试，停止后续推理。')
        if self.server.poll() is not None:
            raise RuntimeError('本机推理进程已退出，已保留完成项。')


def watch_memory(server, baseline, stop):
    # 只停止该次 QA 的子进程，不修改系统内存限制、交换文件或其他应用。
    low = 0
    while not stop.wait(2):
        if server.poll() is not None:
            break
        available = pressure()
        swap = swap_mib()
        low = low + 1 if available is not None and available <= 4 else 0
        if low >= 3 or (baseline is not None and swap is not None and swap - baseline > 1536):
            stop.set()
            print('内存压力过高，停止本轮本机推理',available,swap,flush=True)
            server.terminate()
            break


@contextmanager
def inference(size='14', *, slots=1, context=4096, layers=99, batch=256):
    folder = ROOT / 'llama-b13368'
    executable = folder / 'llama-server'
    weights = [ROOT / name for _, name, _ in sources(size)]
    if not executable.exists() or not all(w.is_file() for w in weights):
        raise FileNotFoundError('请先核对服务器与对应档位的离线权重')
    available = pressure()
    if available is not None and available < 20:
        raise RuntimeError('当前内存压力较大，暂不加载本地模型。')
    key = secrets.token_urlsafe(24)
    alias = 'Qwen3.5-35B-A3B-UD-IQ2_XXS' if size=='35' else f'Qwen2.5-{size}B-Instruct-Q4_K_M'
    number = port()
    with tempfile.TemporaryDirectory(prefix='qa-inference-') as tmp:
        access = Path(tmp) / 'service.key'
        access.write_text(key + '\n')
        access.chmod(0o600)
        args = [str(executable), '--model', str(weights[0]), '--alias', alias,
                '--host', '127.0.0.1', '--port', str(number), '--offline', '--no-webui',
                '--no-slots', '--api-key-file', str(access), '--no-cache-prompt', '--cache-ram', '0',
                '-np', str(slots), '-c', str(context), '-ngl', str(layers), '-b', str(batch),
                '-ub', '128', '-fa', 'on', '-ctk', 'q8_0', '-ctv', 'q8_0', '-t', '4', '--seed', '45',
                '--reasoning', 'off', '--temp', '0']
        print('加载', alias, '上下文', context, '槽位', slots, 'Metal 层上限', layers, flush=True)
        start = time.monotonic()
        log = Path(tmp) / 'service.log'
        baseline = swap_mib()
        with log.open('wb') as output:
            server = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=output, cwd=tmp,
                                      env={'PATH':'/usr/bin:/bin','HOME':tmp, 'TMPDIR':tmp, 'LANG':'en_US.UTF-8'})
            stop = threading.Event()
            process = LocalProcess(server, stop)
            guard = threading.Thread(target=watch_memory,args=(server,baseline,stop),daemon=True)
            guard.start()
            try:
                while not health(number, key):
                    if stop.is_set() or server.poll() is not None or time.monotonic() - start > 160:
                        print(log.read_text(errors='replace')[-2000:].replace(key,'[隐藏]'), flush=True)
                        process.ensure_running()
                        raise RuntimeError('本机推理进程未就绪')
                    time.sleep(.25)
                process.ensure_running()
                load_ms = round(1000 * (time.monotonic()-start))
                for line in log.read_text(errors='replace').splitlines():
                    if any(x in line for x in ('offloaded ', 'n_ctx_per_seq', 'model params', 'model size',
                                                'recommendedMaxWorkingSetSize', 'KV buffer size')):
                        print(line[:170], flush=True)
                print('健康检查通过，载入耗时', load_ms, '毫秒', flush=True)
                yield dict(model=alias, provider='local', endpoint=f'http://127.0.0.1:{number}/v1/chat/completions',
                           key=key, temperature=0, max_tokens=768, deployment_mode='private'), process, load_ms
            finally:
                stop.set()
                guard.join(timeout=3)
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(12)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('size', choices=['14', '7', '35'], default='14', nargs='?')
    parser.add_argument('--suite',nargs='+',choices=['files','reader','intents','wiki','memory','dossier'],
                        default=['files'],help='同一服务依次验证，每组使用全新工作库')
    parser.add_argument('--layers', type=int, default=99)
    args = parser.parse_args()
    with inference(args.size, layers=args.layers) as (settings, process, cold):
        for suite in args.suite:
            process.ensure_running()
            run(suite,None,local=settings)
