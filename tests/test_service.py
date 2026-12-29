import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import app
import model
import model_store as store
import workspace
from catalog import j
from core import DEMO_MOBILE, Fault


class Response(list):
    status = 200

    def getheader(self, name, default=''):
        return 'text/event-stream; charset=utf-8' if name == 'Content-Type' else default


def event(content=None, reason=None, **kw):
    return ('data: ' + j({'choices': [{'delta': {'content': content, **kw}, 'finish_reason': reason}]}) + '\n').encode()


class Stream(unittest.TestCase):
    def test_generation_settings_support_custom_values_and_service_defaults(self):
        cfg = {'model': 'local-test', 'temperature': 0, 'max_tokens': 4096}
        override = model.payload(cfg, [])
        self.assertEqual((override['temperature'], override['max_tokens']), (0, 4096))
        defaults = model.payload(dict(cfg, temperature=None, max_tokens=None), [])
        self.assertFalse({'temperature', 'max_tokens'} & defaults.keys())
        self.assertIs(defaults['chat_template_kwargs']['enable_thinking'], False)
        for bad in [dict(cfg, max_tokens=-1), dict(cfg, temperature=True), dict(cfg, temperature=float('inf'))]:
            with self.assertRaises(Fault):
                model.payload(bad, [])

    def request(self, frames):
        cfg = {'model': 'local-test', 'endpoint': 'http://127.0.0.1:1/v1/chat/completions'}
        result = []
        with patch.object(model.http.client, 'HTTPConnection') as client:
            client.return_value.getresponse.return_value = Response(frames)
            try:
                answer, stats = model.complete([{'role': 'user', 'content': '测试'}], result.append, cfg)
            finally:
                client.return_value.close.assert_called_once()
        return result, answer, stats

    def test_only_content_is_streamed(self):
        frames = [b': ping\n', event(reasoning_content='HIDDEN'), event('已'), event('完成'), event(reason='stop'),
                  b'data: {"usage":{"prompt_tokens":88,"completion_tokens":2},"choices":[]}\n', b'data: [DONE]\n']
        result, answer, stats = self.request(frames)
        self.assertEqual(result, ['已', '完成'])
        self.assertEqual(answer, '已完成')
        self.assertEqual(stats['completion_tokens'], 2)
        self.assertNotIn('HIDDEN', j(stats))

    def test_short_invalid_or_truncated_stream_is_not_success(self):
        for frames in [[event('片段')], [event(reason='stop'), b'data: [DONE]\n'],
                       [event('片段', 'length'), b'data: [DONE]\n'], [b'data: bad json\n']]:
            with self.subTest(frames=frames):
                with self.assertRaises(Fault) as ctx:
                    self.request(frames)
                self.assertEqual(ctx.exception.status, 502)

    def test_unavailable_model_does_not_simulate_an_answer(self):
        with patch.object(model.http.client, 'HTTPConnection') as client:
            client.return_value.request.side_effect = ConnectionRefusedError
            with self.assertRaises(Fault) as ctx:
                model.complete([], lambda _: self.fail('意外返回模型文本'),
                               {'model': 'test', 'endpoint': 'http://127.0.0.1:1/v1/chat/completions'})
            self.assertEqual(ctx.exception.status, 503)


class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.path = workspace.initialize(Path(cls.folder.name) / 'qa-http.sqlite3', 'joined')
        cls.server = app.make_server(cls.path, 0, legacy_qa=True)
        cls.addClassCleanup(cls.server.server_close)
        cls.loop = threading.Thread(target=cls.server.serve_forever, kwargs={'poll_interval': 0.03}, daemon=True)
        cls.loop.start()
        cls.addClassCleanup(cls.loop.join, 3)
        cls.addClassCleanup(cls.server.shutdown)
        cls.port = cls.server.server_port

    def call(self, path, data=None, cookie='', **headers):
        if cookie:
            headers['Cookie'] = cookie
        body = None if data is None else j(data).encode()
        if body is not None:
            headers['Content-Type'] = 'application/json'
        with closing(http.client.HTTPConnection('127.0.0.1', self.port, timeout=4)) as client:
            client.request('GET' if data is None else 'POST', path, body=body, headers=headers)
            response = client.getresponse()
            raw = response.read()
            return response.status, response.headers, (json.loads(raw) if response.getheader('Content-Type').startswith('application/json') else raw)

    def login(self, role):
        info = {'user': 'doctor', 'password': 'demo'}
        if role == 'patient':
            _, _, code = self.call('/api/patient/code', {'mobile': DEMO_MOBILE})
            info = {'mobile': DEMO_MOBILE, 'code': code['code']}
        status, headers, body = self.call('/api/' + role + '/login', info)
        self.assertEqual((status, body), (200, {'ok': True}))
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        return headers['Set-Cookie'].split(';')[0]

    def test_local_only_and_isolated_roles(self):
        self.assertTrue(app.same_server(self.path, self.port, legacy_qa=True))
        self.assertFalse(app.same_server(self.path, self.port))
        self.assertFalse(app.same_server(self.path, self.port, {'provider': 'local', 'model': 'different'}, True))
        self.assertFalse(app.same_server(Path('other.sqlite3'), self.port, legacy_qa=True))
        self.assertEqual(self.call('/doctor')[0], 200)
        self.assertEqual(self.call('/patient')[0], 200)
        self.assertEqual(self.call('/api/doctor/home')[0], 401)
        self.assertEqual(self.call('/api/doctor/login', {}, Origin='http://localhost:9999')[0], 403)
        self.assertEqual(self.call('/app.py')[0], 404)
        doc, patient = self.login('doctor'), self.login('patient')
        self.assertEqual(self.call('/api/patient/home', cookie=doc)[0], 401)
        self.assertEqual(self.call('/api/doctor/home', cookie=patient)[0], 401)
        self.assertEqual(self.call('/api/patient/library', cookie=patient)[0], 403)
        self.assertEqual(self.call('/api/patient/workbench', cookie=patient)[0], 403)
        self.assertEqual(self.call('/api/doctor/home', cookie=doc)[2]['role'], 'doctor')
        self.assertEqual(self.call('/api/patient/home', cookie=patient)[2]['role'], 'patient')
        self.assertEqual(self.call('/api/doctor/logout', {}, doc)[0], 200)
        self.assertEqual(self.call('/api/doctor/home', cookie=doc)[0], 401)
        self.assertEqual(self.call('/api/patient/home', cookie=patient)[0], 200)

    def test_default_entry_ignores_legacy_cookie_and_link(self):
        # 同一份虚构库在普通模式下，即便拿到真实有效的旧会话也不能再读取。
        old_cookie = self.login('patient')
        with app.make_server(self.path, 0) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.03})
            thread.start()
            try:
                self.port = server.server_port
                cookie = old_cookie.replace(f'_{self.server.server_port}_', f'_{self.port}_')
                for route in ('/patient', '/patient/?join=P05', '/patient?legacy_qa=1'):
                    status, _, page = self.call(route, cookie=cookie)
                    self.assertEqual(status, 200)
                    self.assertNotIn(b'main.js', page)
                    self.assertNotIn(b'<form', page)
                for name, body in [('home', None), ('overview?eid=1', None), ('attachment?id=1', None),
                                   ('login', {}), ('code', {}), ('join', {}), ('submit', {}), ('chat', {})]:
                    self.assertEqual(self.call('/api/patient/' + name, body, cookie)[0], 404, name)
                self.assertEqual(self.call('/api/doctor/workbench', cookie=cookie)[0], 401)
                doc = self.login('doctor')
                self.assertFalse(self.call('/api/doctor/home', cookie=doc)[2]['legacy_qa'])
                self.assertEqual(self.call('/api/doctor/workbench', cookie=doc)[0], 200)
            finally:
                server.shutdown()
                thread.join(3)

    def test_legacy_requires_a_qa_workspace(self):
        with self.assertRaises(Fault):
            app.make_server(self.path.with_name('main.sqlite3'), 0, legacy_qa=True)
        with patch.object(app.webbrowser, 'open_new_tab') as launch, patch('builtins.print'):
            app.show_links(8980, True)
            launch.assert_called_once_with('http://127.0.0.1:8980/doctor')

    def test_model_settings_are_doctor_only_and_apply_without_restart(self):
        doc, patient = self.login('doctor'), self.login('patient')
        path = '/api/doctor/model-settings'
        setting = store.config_file(self.path)
        folder = setting.parent
        local = folder / 'local-model.json'
        local.write_text(j({'endpoint': 'http://127.0.0.1:9090/v1/chat/completions', 'model': 'old-qwen'}))
        local.chmod(0o600)
        cfg = {'provider': 'openai', 'model': 'test', 'key': 'first-test-key'}
        with patch.object(self.server, 'deployment_mode', 'cloud'), patch.object(store, 'DEMO_FILE', setting), \
                patch.object(model, 'MODEL_FILE', local):
            for data in (None, cfg):
                self.assertEqual(self.call(path, data)[0], 401)
                self.assertEqual(self.call('/api/patient/model-settings', data, patient)[0], 403)
            self.assertEqual(self.call(path, cfg, doc, Origin='https://other.invalid')[0], 403)
            self.assertFalse(setting.exists())
            profiles = self.call(path, cookie=doc)[2]['profiles']
            self.assertEqual(profiles['openai']['key_status'], 'missing')
            self.assertEqual(profiles['local']['model'], 'old-qwen')
            self.assertEqual(profiles['local']['temperature'], 0.1)
            self.assertEqual(profiles['local']['max_tokens'], 1536)
            for value in ['first-test-key', 'updated-test-key']:
                status, _, body = self.call(path, dict(cfg, key='  ' + value + '  '), doc)
                self.assertEqual((status, body), (200, {'provider': 'openai', 'model': 'test'}))
                self.assertEqual(store.key_file('openai').stat().st_mode & 0o777, 0o600)
                with patch.object(model.http.client, 'HTTPSConnection') as tls:
                    tls.return_value.getresponse.return_value.status = 200
                    with model.connection(self.server.provider, model.payload(self.server.provider, []), 8):
                        headers = tls.return_value.request.call_args.kwargs['headers']
                        self.assertEqual(headers['Authorization'], 'Bearer ' + value)
            self.assertNotIn('updated-test-key', j(self.call(path, cookie=doc)[2]) + setting.read_text())
            for bad in [None, [], 123, '   ', 'bad key', 'bad\nkey', '中文']:
                self.assertEqual(self.call(path, dict(cfg, key=bad), doc)[0], 400)
            with patch.object(self.server, 'fixed_provider', model.configuration()):
                self.assertEqual(self.call(path, cfg, doc)[0], 409)
            self.assertEqual(store.stored_key('openai', model.OPENAI_ENDPOINT), 'updated-test-key')
            before = setting.read_bytes()
            internal = {'provider': 'local', 'model': 'new-qwen', 'endpoint': 'http://127.0.0.1:9123/v1',
                        'temperature': 0, 'max_tokens': 4096, 'chat_template_kwargs': {'enable_thinking': True}}
            for change in [{'endpoint': url} for url in ('ftp://host', 'http://user:pw@host',
                           'https://host:99999', 'http://host/?key=a', 'http://host#frag', '')] + [
                           {'model': ' '}, {'temperature': -1}, {'max_tokens': 0}, {'max_tokens': True},
                           {'chat_template_kwargs': {'enable_thinking': 'false'}}]:
                self.assertEqual(self.call(path, dict(internal, **change), doc)[0], 400)
            self.assertEqual(setting.read_bytes(), before)
            self.assertEqual(self.call(path, internal, doc)[0], 200)
            self.assertEqual(model.configuration()['model'], 'old-qwen')
            self.assertEqual(self.call('/api/patient/home', cookie=patient)[2]['ai']['model'], 'new-qwen')
            self.assertEqual(self.call('/local-status')[2]['ai']['provider'], 'local')
            self.assertEqual(self.server.provider['endpoint'], internal['endpoint'] + '/chat/completions')
            with patch.object(model.http.client, 'HTTPConnection') as client:
                client.return_value.getresponse.return_value.status = 200
                with model.connection(self.server.provider, model.payload(self.server.provider, []), 8):
                    request = client.return_value.request.call_args.kwargs
                    self.assertNotIn('Authorization', request['headers'])
                    body = json.loads(request['body'])
                    for key in ('temperature', 'max_tokens', 'chat_template_kwargs'):
                        self.assertEqual(body[key], internal[key])
            self.assertEqual(self.call(path, dict(cfg, key=''), doc)[0], 200)
            self.assertEqual(self.call(path, cookie=doc)[2]['profiles']['local']['model'], 'new-qwen')
            self.assertEqual(self.server.provider['model'], 'test')

    def test_invalid_form_types_do_not_write(self):
        doc, patient = self.login('doctor'), self.login('patient')
        before = self.call('/api/doctor/home', cookie=doc)[2]['programs']
        assets = self.call('/api/doctor/library', cookie=doc)[2]
        for path, data, actor in [
            ('/api/doctor/dispatch', {'kind': [], 'eid': 1}, doc),
            ('/api/patient/join', {'member': 1, 'ref': ['P05']}, patient),
            ('/api/doctor/asset-state', {'ref': 'S01', 'action': []}, doc),
            ('/api/doctor/asset-save', {'title': '试填', 'category': 'TST', 'kind': 'scale',
                 'questions': [{'label': '题目', 'options': [{'label': '甲', 'score': 1}, {'label': '乙', 'score': 0}]}],
                 'alerts': [{'key': []}]}, doc),
            ('/api/doctor/program-save', {'ref': {}, 'title': '测试', 'disease': '测试', 'stages': [{'title': 'A'}]}, doc),
            ('/api/patient/member-add', {'name': '测试', 'mrn': '本地测试', 'birth': []}, patient),
            ('/api/patient/thread-create', {'eid': True}, patient),
            ('/api/doctor/thread-create', {'eid': []}, doc),
            ('/api/doctor/asset-save', {'ref': [], 'kind': 'article', 'title': '测试', 'category': '测试', 'body': '合成文档'}, doc),
            ('/api/doctor/asset-save', {'publish': 'false', 'kind': 'article', 'title': '测试', 'category': '测试', 'body': '合成文档'}, doc),
        ]:
            with self.subTest(path=path):
                self.assertIn(self.call(path, data, actor)[0], [400, 403, 404, 409])
        self.assertEqual(self.call('/api/doctor/home', cookie=doc)[2]['programs'], before)
        self.assertEqual(self.call('/api/doctor/library', cookie=doc)[2], assets)

    def test_event_stream_reload_and_model_error(self):
        cookie = self.login('patient')
        tid = self.call('/api/patient/thread-create', {'eid': 1}, cookie)[2]
        args = {**tid, 'content': '现在有几项任务？', 'request': 'qa-replay'}

        def fake(messages, write, cfg):
            self.assertEqual(cfg, self.server.provider)
            write('测试')
            write('完成')
            return '测试完成', {'total_ms': 1}

        with patch.object(model, 'complete', side_effect=fake) as complete:
            for _ in range(2):
                status, headers, result = self.call('/api/patient/chat', args, cookie)
                self.assertEqual(status, 200)
                self.assertTrue(headers['Content-Type'].startswith('text/event-stream'))
                self.assertIn(b'event: done', result)
            self.assertEqual(complete.call_count, 1)
        with patch.object(model, 'complete', side_effect=Fault('模型不可用', 503)):
            status, _, data = self.call('/api/patient/chat', {**args, 'request': 'qa-next'}, cookie)
            self.assertEqual((status, data['error']), (503, '模型不可用'))
        path = '/api/patient/thread?id=' + str(tid['id'])
        self.assertEqual([m['who'] for m in self.call(path, cookie=cookie)[2]['messages']],
                         ['user', 'assistant', 'user', 'error'])
