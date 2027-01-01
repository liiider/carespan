"""独立内核契约测试，真实 Pi + 预设响应。没有真实推理、患者或工作库。"""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent_core import Adapter, Limits, RunError, run
from agent_core.lab import DOCS, QUESTION, SYSTEM, frame, replay, sources
from agent_core.private import private_chat
from core import Fault

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = shutil.which('node') and (ROOT / 'agent_core/node_modules/@earendil-works/pi-agent-core').is_dir()


class Host(unittest.IsolatedAsyncioTestCase):
    async def test_non_pi_protocol_peer_cannot_invoke_unlisted_tools(self):
        # 宿主不能假定其他适配器都像 Pi 一样先做参数校验。
        script = """import json
input()
print(json.dumps(dict(type='tool', name='write', args={})))
"""
        with self.assertRaisesRegex(RunError, '未授权'):
            await run('查阅', system=SYSTEM, tools=sources(DOCS), chat=replay,
                      adapter=Adapter('test', (sys.executable, '-B', '-c', script)))

    async def test_private_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'config.json'
            config.write_text('{"model":"qa","endpoint":"https://example.org/v1"}')
            with self.assertRaisesRegex(Fault, '本机或内网'):
                private_chat(config)


@unittest.skipUnless(INSTALLED, '可选 Pi 依赖未安装，请执行 npm ci --prefix agent_core --ignore-scripts')
class PiCore(unittest.IsolatedAsyncioTestCase):
    async def test_multiturn_isolation_and_changed_reference(self):
        async def check(ref, text):
            docs = {'D2': ('交接会纪要', '见 ' + ref + '。'), ref: ('会后确认', text)}
            events = []
            requests = []

            async def chat(messages, tools):
                requests.append(messages)
                self.assertEqual([t['name'] for t in tools], ['list', 'read'])
                return await replay(messages, tools)

            result = await run(QUESTION, system=SYSTEM, tools=sources(docs), chat=chat, emit=events.append)
            self.assertEqual((result.rounds, result.calls), (4, 3))
            self.assertIsNone(result.tokens)
            self.assertIn(text, result.text)
            self.assertEqual([e['args'] for e in events if e['type'] == 'tool'],
                             [{}, {'ref': 'D2'}, {'ref': ref}])
            self.assertNotIn(text, json.dumps(requests[:-1], ensure_ascii=False))
            self.assertEqual(json.loads(requests[-1][-1]['content'])['body'], text)
            self.assertEqual([m['tool_call_id'] for m in requests[-1] if m['role'] == 'tool'],
                             ['call1', 'call2', 'call3'])
        await asyncio.gather(check('D3', '周四提交。'), check('Z8', '改为周日提交。'))

    async def test_invalid_tool_extra_scope_and_unavailable_reference(self):
        for tool, args, msg in [('write', {}, '未注册'),
                                ('read', {'ref': 'D2', 'eid': 1}, '无效参数'),
                                ('read', {'ref': '../上次任务'}, '允许范围')]:
            async def chat(messages, tools):
                return frame(tool=tool, args=args)

            with self.subTest(tool=tool, args=args), self.assertRaisesRegex(RunError, msg):
                await run(QUESTION, system=SYSTEM, tools=sources(DOCS), chat=chat)

    async def test_limits_and_partial_results(self):
        for limits, msg in [(Limits(rounds=1), '模型调用上限'), (Limits(calls=1), '工具调用上限'),
                            (Limits(result_chars=10), '结果过长'), (Limits(input_chars=5), '输入长度')]:
            with self.subTest(msg=msg), self.assertRaisesRegex(RunError, msg):
                await run(QUESTION, system=SYSTEM, tools=sources(DOCS), chat=replay, limits=limits)

        async def truncated(messages, tools):
            return frame('这段未完成', finish='length')
        with self.assertRaisesRegex(RunError, '未完成'):
            await run(QUESTION, system=SYSTEM, tools={}, chat=truncated)

    async def test_stop_repeated_calls(self):
        async def repeat(messages, tools):
            return frame(tool='list', call_id=str(len(messages)))
        with self.assertRaisesRegex(RunError, '重复'):
            await run(QUESTION, system=SYSTEM, tools=sources(DOCS), chat=repeat)

    async def test_cancel_and_deadline(self):
        started = asyncio.Event()

        async def blocked(messages, tools):
            started.set()
            await asyncio.Future()

        task = asyncio.create_task(run(QUESTION, system=SYSTEM, tools={}, chat=blocked))
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        with self.assertRaisesRegex(RunError, '超时'):
            await run(QUESTION, system=SYSTEM, tools={}, chat=blocked, limits=Limits(seconds=0.3))

    async def test_private_http_transport(self):
        requests = []

        class Local(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, self.headers.get('Authorization'), body))
                answer = frame(tool='list') if len(requests) == 1 else frame('已查阅目录')
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                usage = 'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":2}}\n\n'
                self.wfile.write(answer.replace('data: [DONE]', usage + 'data: [DONE]').encode())

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Local) as server:
            worker = threading.Thread(target=server.serve_forever, args=(0.01,))
            worker.start()
            try:
                cfg = Path(tmp) / 'private.json'
                cfg.write_text(json.dumps(dict(model='qa', endpoint=f'http://127.0.0.1:{server.server_port}/v1')))
                result = await run(QUESTION, system=SYSTEM, tools=sources(DOCS), chat=private_chat(cfg))
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(result.text, '已查阅目录')
        self.assertEqual(result.tokens, 24)
        self.assertEqual(len(requests), 2)
        path, key, body = requests[-1]
        self.assertEqual((path, key, body['model']), ('/v1/chat/completions', None, 'qa'))
        self.assertEqual(body['tools'][1]['function']['name'], 'read')
        self.assertEqual(body['messages'][-1]['role'], 'tool')
        self.assertNotIn(DOCS['D1'][1], json.dumps(requests, ensure_ascii=False))
