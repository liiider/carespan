"""模拟模型限额、试用环境到期和私有服务中断。不访问真实云或客户设备。"""
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import qa_recovery
from catalog import j
from test_drafts import DraftCase, generated
from test_gateway import start_model
from test_m2_m3 import PDF


class LocalDrill(DraftCase):
    def test_v18_quota_and_disposal_of_ephemeral_instance(self):
        service, _ = start_model(self, mode='cloud')
        self.prepare_case()
        service.result = 429
        draft = self.generate(todo=2)
        self.assertEqual(draft['mode'], 'records')
        self.assertEqual(len(service.requests), 1)
        self.assertNotIn('小桥', j(service.requests))
        self.assertNotIn('复查要带哪些材料', j(service.requests))
        self.assertNotIn('医生专用甲', j(service.requests))
        self.act('public_reply', id=2, content='模拟超额后人工接手', visible_to_patient=True)
        self.assertIn('模拟超额后人工接手', j(self.session(self.cookie)))
        _, token = self.invite()
        link = self.create(kind='report', title='到期后须失效')
        self.check_link(link)
        self.write(link, PDF, upload=True)
        self.assertTrue(self.path.with_suffix('.config').is_dir())
        current_port = self.server.server_port
        # 本地模拟托管方在试用结束时停服并销毁整套临时目录。绝不指向工作区。
        self.assertTrue(self.root.name.startswith('qa-m1-'))
        self.assertTrue(self.doCleanups())
        self.assertFalse(self.root.exists())
        # 下一次试用另建工作库，即使用户带着旧浏览器凭证也无法使用旧链接。
        with tempfile.TemporaryDirectory(prefix='qa-replacement-') as folder:
            self.root = Path(folder)
            try:
                new, fresh = self.start('qa-new', 'cloud')
                self.assertEqual(new.provider['provider'], 'disabled')
                old = self.cookie.replace(str(current_port), str(new.server_port), 1)
                self.call('/api/consult/session', cookie=old, status=401, server=new)
                self.call('/api/public/task?token=' + link['link'].split('/')[-1], cookie=old, status=410, server=new)
                self.call('/api/public/invite?token=' + token, status=410, server=new)
                self.assertEqual(self.call('/api/doctor/people', cookie=fresh, server=new)[0], [])
            finally:
                self.doCleanups()

    def test_v16_v17_observe_local_network_during_stop_and_recovery(self):
        engine, _ = start_model(self)
        engine.generate = lambda _: generated()[0]
        connected = set()
        connect = socket.socket.connect

        def local_only(sock, address):
            connected.add(address)
            if address[0] != '127.0.0.1':
                raise AssertionError('不允许外部连接')
            return connect(sock, address)

        with patch.object(socket.socket, 'connect', local_only):
            self.prepare_case()
            thread = self.doctor('thread-create', dict(eid=1))
            self.doctor('chat', dict(thread, content='核对既有病程', request='review'))
            with ThreadPoolExecutor(4) as pool:
                items = list(pool.map(lambda n: self.generate(todo=2, request_id='req-'+str(n)), range(4)))
            self.assertEqual([d['mode'] for d in items], ['private'] * 4)
            self.assertEqual(len(engine.requests), 6)
            engine.shutdown()
            engine.server_close()
            self.assertEqual(self.generate(todo=2, request_id='offline')['mode'], 'records')
            self.doctor('model-settings', dict(provider='custom', model='unused', endpoint='https://outside.invalid'), 400)
            file = self.consult('upload', **PDF)['id']
            self.consult('handoff', confirmed=True, question='掉线后核实这份原件', files=[file])
            self.assertTrue(self.doctor('todo?id=3')['files'])
            self.act('public_reply', id=3, content='人工核对原件', visible_to_patient=True)
            self.assertIn('人工核对原件', j(self.session(self.cookie)))
            restored, _ = start_model(self)
            restored.generate = lambda _: generated()[0]
            self.assertEqual(self.generate(todo=3, request_id='back')['mode'], 'private')
            self.assertIn('掉线后核实这份原件', j(restored.requests))
            qa_recovery.copy_verified(self.path, self.root / 'qa-offline-copy.sqlite3')
        self.assertEqual(connected, {self.server.server_address, engine.server_address, restored.server_address})
