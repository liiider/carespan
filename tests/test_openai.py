import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import model
import model_store as store
from catalog import j
from core import Fault


class Provider(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        folder = Path(self.dir.name)
        self.setting = folder / 'demo-model.json'
        self.setting.write_text(j({'provider': 'openai', 'model': 'gpt-6-luna'}))
        self.key = folder / 'openai.key'
        self.key.write_text('unit-test-credential\n')
        os.chmod(self.key, 0o600)
        self.setting.chmod(0o600)
        key = patch.object(store, 'DEMO_FILE', self.setting)
        key.start()
        self.addCleanup(key.stop)
        self.cfg = model.demo_configuration(self.setting)
        model.save_settings(self.cfg)

    def save_key(self, value):
        model.save_settings(dict(self.cfg, key=value))

    def test_compatible_profile_scopes_the_key_to_one_address(self):
        custom = {'provider': 'custom', 'model': 'other', 'endpoint': 'https://example.invalid/api/v1/',
                  'temperature': None, 'max_tokens': None, 'chat_template_kwargs': None}
        model.save_settings(dict(custom, key='custom-secret'))
        self.assertNotIn('custom-secret', self.setting.read_text() + j(model.settings()))
        with patch.object(model.http.client, 'HTTPSConnection') as tls:
            client = tls.return_value
            client.getresponse.return_value.status = 200
            for entry, expected in [(self.cfg, 'unit-test-credential'), (custom, 'custom-secret'),
                                    (dict(custom, endpoint='https://new.invalid'), None),
                                    (custom, None), (dict(custom, key='second'), 'second'),
                                    (dict(custom, clear_key=True), None)]:
                model.save_settings(entry)
                cfg = model.demo_configuration()
                spec = model.payload(cfg, [])
                self.assertFalse({'temperature', 'max_tokens', 'chat_template_kwargs'} & spec.keys())
                with model.connection(cfg, spec, 9):
                    call = client.request.call_args
                    if entry == custom:
                        self.assertEqual(call.args[1], '/api/v1/chat/completions')
                    self.assertEqual(call.kwargs['headers'].get('Authorization'), expected and 'Bearer ' + expected)
                    self.assertNotIn(b'custom-secret', call.kwargs['body'])

    def test_failed_profile_write_restores_key(self):
        previous = self.setting.read_bytes()
        replace = Path.replace

        def fail_config(path, target):
            if target == self.setting:
                raise PermissionError()
            return replace(path, target)

        with patch.object(Path, 'replace', fail_config), self.assertRaises(Fault):
            model.save_settings(dict(self.cfg, model='other', key='not-saved'))
        self.assertEqual(store.stored_key('openai', model.OPENAI_ENDPOINT), 'unit-test-credential')
        self.assertEqual(previous, self.setting.read_bytes())

    def test_key_replacement_preserves_one_private_backup_and_survives_write_failure(self):
        backup = self.key.with_name('openai.key.previous')
        original = self.key.read_bytes()
        self.save_key('unit-test-credential')
        self.assertFalse(backup.exists())
        self.save_key('replacement')
        self.save_key(' replacement ')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with patch.object(Path, 'replace', side_effect=PermissionError):
            with self.assertRaises(Fault):
                self.save_key('cannot-save')
        self.assertEqual(store.stored_key('openai', model.OPENAI_ENDPOINT), 'replacement')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(set(self.key.parent.iterdir()), {self.key, self.setting, backup, self.setting.with_name('demo-model.json.previous')})

    def test_key_status_and_recovery_respect_private_files(self):
        self.key.write_bytes(b'broken\xff')
        self.assertEqual(model.settings()['profiles']['openai']['key_status'], 'invalid')
        self.save_key('replacement')
        self.assertEqual(store.stored_key('openai', model.OPENAI_ENDPOINT), 'replacement')
        self.key.chmod(0o644)
        with self.assertRaises(Fault):
            self.save_key('not-private')
        self.key.unlink()
        self.key.symlink_to(self.setting)
        with self.assertRaises(Fault):
            self.save_key('not-regular')
        self.assertTrue(self.key.is_symlink())
        self.assertEqual(model.demo_configuration(self.setting), self.cfg)

    def test_request_shapes_and_demo_isolation(self):
        prompt = [{'role': 'user', 'content': '验证'}]
        spec = model.payload(self.cfg, prompt)
        self.assertTrue(spec['stream'] and spec['stream_options']['include_usage'])
        self.assertIs(spec['store'], False)
        self.assertEqual(spec['model'], 'gpt-6-luna')
        self.assertEqual(spec['reasoning_effort'], 'none')
        self.assertFalse({'max_tokens', 'chat_template_kwargs', 'temperature'} & spec.keys())
        selected = model.selection_request(self.cfg, '查询记录', [], {'profile': '读取记录'})
        self.assertFalse(selected['stream'])
        self.assertNotIn('stream_options', selected)
        self.assertEqual(selected['tools'][0]['function']['name'], 'profile')
        self.assertEqual(selected['reasoning_effort'], 'none')
        self.assertNotIn('unit-test-credential', j([self.cfg, spec, selected]))
        local = self.setting.with_name('local-model.json')
        local.write_text(j({'endpoint': 'http://127.0.0.1:8000/v1', 'model': 'test'}))
        with patch.object(model, 'MODEL_FILE', local):
            self.assertNotIn('openai.com', model.configuration()['endpoint'])
            self.setting.write_text('{"provider":"local"}')
            self.assertEqual(model.demo_configuration(self.setting), model.configuration())
        self.setting.write_text('{"provider":"wrong"}')
        with self.assertRaises(Fault):
            model.demo_configuration(self.setting)

    def test_key_only_on_official_tls_for_generation_and_tool_request(self):
        with patch.object(model.http.client, 'HTTPSConnection') as tls:
            conn = tls.return_value
            response = conn.getresponse.return_value
            response.status = 200
            for spec in [model.payload(self.cfg, []), model.selection_request(self.cfg, '查记录', [], {'profile': '读取'})]:
                with model.connection(self.cfg, spec, 9):
                    pass
                self.assertEqual(tls.call_args.args[0], 'api.openai.com')
                self.assertEqual(conn.request.call_args.args, ('POST', '/v1/chat/completions'))
                request = conn.request.call_args.kwargs
                self.assertEqual(request['headers']['Authorization'], 'Bearer unit-test-credential')
                self.assertNotIn(b'unit-test-credential', request['body'])
            self.assertEqual(conn.close.call_count, 2)
        with patch.object(model.http.client, 'HTTPConnection') as local:
            local.return_value.getresponse.return_value.status = 200
            cfg = {'endpoint': 'http://127.0.0.1:9001/v1/chat/completions', 'model': 'offline'}
            with model.connection(cfg, model.payload(cfg, []), 8):
                pass
            self.assertNotIn('Authorization', local.return_value.request.call_args.kwargs['headers'])

    def test_redirect_wrong_host_and_missing_key_do_not_disclose_credentials(self):
        with patch.object(model.http.client, 'HTTPSConnection') as tls:
            for url in ('http://api.openai.com/v1/chat/completions', 'https://other.invalid/v1/chat/completions'):
                with self.assertRaises(Fault):
                    with model.connection(dict(self.cfg, endpoint=url), model.payload(self.cfg, []), 8):
                        self.fail('不能向改写后的地址发送密钥')
            tls.assert_not_called()
            conn = tls.return_value
            for status in (302, 400, 401, 403, 429, 500):
                conn.getresponse.return_value.status = status
                conn.getresponse.return_value.read.return_value = b'{"error":{"message":"unit-test-credential"}}'
                with self.assertRaises(Fault) as err:
                    model.complete([], lambda _: None, self.cfg)
                self.assertNotIn('unit-test-credential', err.exception.reason)
                self.assertIn('OpenAI', err.exception.reason)
            self.assertEqual(conn.request.call_count, 6)
            self.key.unlink()
            with self.assertRaises(Fault) as err:
                model.complete([], lambda _: None, self.cfg)
            self.assertIn('密钥', err.exception.reason)
            self.assertEqual(conn.request.call_count, 6)

    def test_openai_selection_and_stream_use_same_model(self):
        class Stream(list):
            status = 200

            def getheader(self, name, default=''):
                return 'text/event-stream; charset=utf-8'

        with patch.object(model.http.client, 'HTTPSConnection') as tls:
            request = tls.return_value.request
            tools = unittest.mock.Mock(status=200)
            tools.read.return_value = j({'choices': [{'message': {'tool_calls': [
                {'function': {'name': 'profile', 'arguments': '{}'}}]}}]}).encode()
            stream = Stream([b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n',
                             b'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":1}}\n',
                             b'data: [DONE]\n'])
            tls.return_value.getresponse.side_effect = [tools, stream]
            picked = model.select_tools('读取', [], {'profile': '读取记录'}, cfg=self.cfg)
            reply, metrics = model.complete([], lambda text: None, self.cfg)
            self.assertEqual(picked['names'], ['profile'])
            self.assertEqual(reply, 'ok')
            self.assertEqual(metrics['prompt_tokens'], 5)
            self.assertNotIn('unit-test-credential', j([metrics, picked]))
            self.assertEqual([json.loads(c.kwargs['body'])['model'] for c in request.call_args_list],
                             [self.cfg['model']] * 2)
