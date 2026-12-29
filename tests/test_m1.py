"""仅用临时数据库、虚构身份与模拟模型验证 v3 和患者独立入口。"""
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import app
import care
import model
import model_store as store
import programs
import workspace
from catalog import checksum, connect, j, rows, scalar, setup
from core import DOCTOR_DEFAULTS, Fault


class LocalService(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='qa-m1-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.server, self.doc = self.start('qa-m1-a')
        self.path = self.server.db_path
        self.plan = self.doctor('home')['programs'][0]

    def start(self, name, mode='private'):
        path = workspace.initialize(self.root / (name + '.sqlite3'), 'empty')
        server = app.make_server(path, 0, deployment_mode=mode)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.shutdown)
        auth = {'user': 'doctor', 'password': 'demo'}
        _, cookie = self.call('/api/doctor/login', auth, server=server)
        return server, cookie

    def call(self, path, data=None, cookie='', status=200, *, server=None, origin=None):
        headers = {'Cookie': cookie, 'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        with closing(HTTPConnection('127.0.0.1', (server or self.server).server_port, timeout=5)) as client:
            client.request('POST' if data is not None else 'GET', path,
                           None if data is None else j(data).encode(), headers)
            response = client.getresponse()
            body = response.read().decode()
            self.assertIn(response.status, status if isinstance(status, tuple) else (status,), body)
            self.assertEqual(response.getheader('Cache-Control'), 'no-store')
            if 'application/json' in response.getheader('Content-Type'):
                body = json.loads(body)
            cookies = response.headers.get_all('Set-Cookie', [])
            if cookies:
                self.assertIn('HttpOnly', cookies[0])
                if '/doctor/' not in path:
                    self.assertIn('SameSite=Lax', cookies[0])
                if path.endswith('/invite-claim'):
                    self.assertIn('Path=/', cookies[0])
                    self.assertIn('Max-Age=0', cookies[1])
            return body, cookies[0].split(';')[0] if cookies else ''

    def doctor(self, name, data=None, status=200):
        return self.call('/api/doctor/' + name, data, self.doc, status)[0]

    def invite(self, mid=None):
        info = self.doctor('invite-create', {'kind': 'rebind' if mid else 'register', 'member': mid})
        self.assertRegex(info['pair_code'], r'^\d{4}$')
        token = info['link'].split('/')[-1]
        with closing(connect(self.path)) as c:
            self.assertEqual(scalar(c, 'SELECT token_hash FROM invite WHERE id=?', info['id']), care.digest(token))
        self.assertNotIn(token, j(self.doctor('invites')))
        return info['id'], token

    def submit(self, token, **fields):
        params = {'token': token, 'name': '小桥', 'phone': '13000000001', 'consent': True, **fields}
        result, receipt = self.call('/api/public/invite-submit', params)
        self.assertEqual(result['state'], 'submitted')
        self.assertNotIn('小桥', j(result))
        self.assertNotIn(params['phone'], j(result))
        return receipt

    def review(self, iid, action='approve', **extra):
        return self.doctor('invite-review', {'id': iid, 'action': action, **extra})

    def claim(self, token, receipt, status=200):
        return self.call('/api/public/invite-claim', {'token': token}, receipt, status)[1]

    def session(self, cookie='', status=200):
        result, _ = self.call('/api/consult/session', None, cookie, status)
        if status == 401:
            self.assertEqual(result, {'error': care.UNBOUND})
        return result

    def counts(self):
        with closing(connect(self.path)) as c:
            return tuple(scalar(c, 'SELECT count(*) FROM ' + t) for t in ('member', 'enrollment', 'device_binding'))


class Identity(LocalService):
    def test_v01_rejection_and_atomic_approval(self):
        self.session(status=401)
        self.call('/api/doctor/invite-create', {'kind': 'register'}, status=401)
        self.doctor('invite-create', {'kind': 'rebind'}, 400)
        iid, token = self.invite()
        self.assertNotIn('随桥', self.call('/invite/' + token)[0])
        public = '/api/public/invite?token=' + token
        self.assertEqual(self.call(public)[0]['state'], 'pending')
        self.assertNotIn('pair_code', self.call(public)[0])
        self.call('/api/public/invite-submit', {'token': token, 'consent': False}, status=400)
        receipt = self.submit(token)
        self.session(receipt, 401)
        self.call('/api/consult/chat', {'eid': 1, 'content': '任务'}, receipt, 401)
        self.claim(token, receipt, 409)
        self.call(public, status=410)
        self.call('/api/public/invite-submit', {'token': token}, status=410)
        self.assertEqual(self.counts(), (0, 0, 0))
        self.review(iid, 'reject')
        self.call(public, cookie=receipt, status=410)
        self.claim(token, receipt, 410)
        self.assertEqual(self.counts(), (0, 0, 0))
        iid, token = self.invite()
        receipt = self.submit(token)
        self.assertEqual(self.doctor('workbench')['invite_count'], 1)
        item, = self.doctor('workbench')['invites']
        self.assertEqual(item['matches'], [])
        self.assertEqual(item['payload']['mrn'], '')
        self.doctor('invite-review', {'id': iid, 'action': 'approve', 'program': self.plan['ref'], 'ver': 999}, 409)
        self.assertEqual(self.counts(), (0, 0, 0))
        def confirm(_):
            return self.review(iid, program=self.plan['ref'], ver=self.plan['current'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            outcomes = list(pool.map(confirm, range(3)))
        self.assertEqual(outcomes, [outcomes[0]] * 3)
        self.assertEqual(self.counts(), (1, 1, 1))
        self.assertEqual(self.doctor('workbench')['invites'], [])
        self.session(receipt, 401)
        self.claim(token, '', 410)
        self.assertNotIn('小桥', j(self.call('/api/public/invite?token=' + token, cookie=receipt)[0]))
        def redeem(_):
            return self.claim(token, receipt, (200, 410))
        with ThreadPoolExecutor(max_workers=2) as pool:
            devices = list(filter(bool, pool.map(redeem, range(2))))
        self.assertEqual(len(devices), 1)
        device, = devices
        self.assertEqual(self.session(device)['projects'][0]['eid'], outcomes[0]['eid'])
        self.claim(token, receipt, 410)
        self.call('/api/public/invite?token=' + token, cookie=receipt, status=410)
        self.assertNotIn('小桥', j(self.session(device)))
        with closing(connect(self.path)) as c:
            self.assertEqual(scalar(c, 'SELECT token_hash FROM device_binding'), care.digest(device.split('=')[1]))
            self.assertEqual(scalar(c, 'SELECT count(*) FROM invite_receipt'), 0)

    def test_v02_associate_no_project_rebind_revoke(self):
        iid, token = self.invite()
        receipt = self.submit(token, mrn='Q01')
        mid = self.review(iid)['member']
        old = self.claim(token, receipt)
        self.assertEqual(self.session(old), {'doctor_name': '张医生', 'message': '当前暂无进行中的随访项目，请联系医生'})
        self.session(status=401)
        self.call('/api/patient/home', cookie=old, status=404)
        self.call('/api/doctor/home', cookie=old, status=401)
        self.call('/api/consult/unbind', {}, old, 403, origin='https://example.invalid')
        for fields in [{'phone': '13000000002'}, {'name': '小宁'}, {'name': '小宁', 'phone': '13000000003', 'mrn': 'q01'}]:
            iid, token = self.invite()
            receipt = self.submit(token, **fields)
            item = self.doctor('invites')[0]
            self.assertEqual([x['id'] for x in item['matches']], [mid])
            self.assertIsNone(item['member'])
            if 'mrn' not in fields:
                self.review(iid, 'reject')
        self.review(iid, member=mid, program=self.plan['ref'], ver=self.plan['current'])
        self.session(old, 401)
        old = self.claim(token, receipt)
        person, = self.doctor('people')
        self.assertEqual(person['mrn'], 'Q01')
        for q in ('Q01', person['code'].lower(), '%E5%B0%8F%E6%A1%A5'):
            self.assertEqual(self.doctor('people?q=' + q), [person])
        iid, token = self.invite(mid)
        receipt = self.submit(token, remember=False)
        self.assertEqual([p['title'] for p in self.session(old)['projects']], [self.plan['title']])
        self.doctor('invite-review', {'id': iid, 'action': 'approve', 'member': mid + 1}, 404)
        self.review(iid)
        self.session(old, 401)
        new = self.claim(token, receipt)
        self.assertTrue(self.doctor('person?id=' + str(mid))['bound'])
        self.call('/api/consult/unbind', {}, new)
        self.session(new, 401)
        self.assertFalse(self.doctor('person?id=' + str(mid))['bound'])
        iid, token = self.invite(mid)
        receipt = self.submit(token)
        self.review(iid)
        new = self.claim(token, receipt)
        self.doctor('binding-revoke', {'member': mid})
        self.session(new, 401)
        self.assertEqual(self.counts(), (1, 1, 4))

    def test_doctor_can_cancel_approved_but_unclaimed_binding(self):
        iid, token = self.invite()
        receipt = self.submit(token)
        mid = self.review(iid)['member']
        pending = self.doctor('person?id=' + str(mid))
        self.assertTrue(pending['awaiting_claim'])
        self.assertFalse(pending['bound'])
        self.doctor('binding-revoke', {'member': mid})
        self.claim(token, receipt, 410)
        self.review(iid)
        self.claim(token, receipt, 410)
        self.assertEqual(self.counts(), (1, 0, 1))

    def test_expired_or_revoked_credentials_never_return_records(self):
        iid, token = self.invite()
        receipt = self.submit(token)
        self.doctor('invite-revoke', {'id': iid})
        self.claim(token, receipt, 410)
        iid, token = self.invite()
        receipt = self.submit(token)
        with closing(connect(self.path)) as c, c:
            c.execute("UPDATE invite SET expires='2000-01-01'")
        self.assertEqual(self.doctor('workbench')['invites'], [])
        self.doctor('invite-review', {'id': iid, 'action': 'approve'}, 409)
        self.call('/api/public/invite?token=' + token, cookie=receipt, status=410)
        iid, token = self.invite()
        receipt = self.submit(token)
        self.review(iid)
        cookie = self.claim(token, receipt)
        with closing(connect(self.path)) as c, c:
            c.execute("UPDATE device_binding SET expires='2000-01-01'")
        self.session(cookie, 401)
        self.call('/api/consult/chat', {'content': '任务', 'eid': 1}, cookie, 401)

    def test_consult_scope_reentry_same_family_and_revocation_during_generation(self):
        with closing(connect(self.path)) as c, c:
            doc, family = workspace.demo_scopes(c)
            mid, other = [care.add_member(family, {'name': name})['id'] for name in ('小桥', '小宁')]
            plan = programs.save_program(doc, dict(title='甲', disease='虚构', stages=[dict(title='首次')]))
            def join(member, p, title):
                eid = care.join(doc, dict(member=member, **p))['eid']
                care.dispatch(doc, dict(eid=eid, confirmed=True, kind='instruction', title=title, body='内容'))
                return eid
            past = join(mid, plan, '甲已结束')
            care.end_care(doc, {'eid': past, 'state': '已完成'})
            active = join(mid, plan, '甲本次')
            second = join(mid, dict(ref=self.plan['ref'], ver=self.plan['current']), '乙另外')
            foreign = join(other, plan, '同家庭他人')
        iid, token = self.invite(mid)
        receipt = self.submit(token)
        self.doctor('invite-review', {'id': iid, 'action': 'approve', 'member': other}, 409)
        self.review(iid)
        cookie = self.claim(token, receipt)
        self.assertEqual({p['eid'] for p in self.session(cookie)['projects']}, {active, second})
        def ask(eid, status=200):
            return self.call('/api/consult/chat', dict(eid=eid, content='小桥的随访任务', round='qa'), cookie, status)[0]
        with patch.object(model, 'complete', return_value=('回答甲', {})) as engine:
            ask(past, 409)
            ask(foreign, 404)
            engine.assert_not_called()
            self.assertEqual(ask(active), {'answer': '回答甲'})
            prompt = j(engine.call_args.args[0])
            self.assertIn('甲本次', prompt)
            for forbidden in ('甲已结束', '乙另外', '同家庭他人', '小桥'):
                self.assertNotIn(forbidden, prompt)
            ask(second)
            self.assertNotIn('回答甲', j(engine.call_args.args[0]))
            ask(active)
            self.assertIn('回答甲', j(engine.call_args.args[0]))
            def revoke(*args, **kwargs):
                self.doctor('binding-revoke', {'member': mid})
                return '失效答案', {}
            engine.side_effect = revoke
            self.assertEqual(ask(active, 401), {'error': care.UNBOUND})
        with closing(connect(self.path)) as c:
            self.assertEqual(scalar(c, 'SELECT count(*) FROM message'), 0)


class Migration(unittest.TestCase):
    def old_workspace(self, version):
        folder = tempfile.TemporaryDirectory(prefix='qa-m1-upgrade-')
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'qa-old.sqlite3'
        with closing(connect(path)) as c, c:
            setup(c)
            c.executescript(Path(__file__).with_name(f'schema_v{version}.sql').read_text())
            c.execute("INSERT INTO meta VALUES('schema',?)", (version,))
            c.execute("INSERT INTO meta VALUES('doctor_name','林医生')")
            doc, patient = workspace.demo_scopes(c)
            program = programs.save_program(doc, dict(title='旧方案', disease='虚构', stages=[dict(title='首次')]))
            for name, mrn in [('小桥', 'A-01'), ('小宁', 'A-02')]:
                c.execute('INSERT INTO member(family,name,mrn) VALUES(?,?,?)', (patient.owner, name, mrn))
            c.execute("INSERT INTO member(id,family,name,mrn) VALUES(39,'x','待删除','DEL')")
            c.execute('DELETE FROM member WHERE id=39')
            eid = care.join(doc, dict(member=1, **program))['eid']
            c.execute("INSERT INTO task(eid,title,payload) VALUES(?, '原任务','原版题面')", (eid,))
            c.execute("INSERT INTO attachment(eid,name,body) VALUES(?,'原件',X'00FF00AB')", (eid,))
            c.execute("INSERT INTO document(eid,file,task,content) VALUES(?,1,1,'原文')", (eid,))
            c.execute("INSERT INTO conversation(owner,eid,title) VALUES('doctor',?,'旧会话')", (eid,))
            c.execute("INSERT INTO message(conversation,content) VALUES(1,'旧消息')")
            c.execute("INSERT INTO notice(member,eid,content) VALUES(1,?,'通知')", (eid,))
            if version == '2':
                c.execute("INSERT INTO journey_state(eid,version) VALUES(?,'v11')", (eid,))
                c.execute("UPDATE notice SET task=1")
        return path

    def test_v13_upgrade_preserves_old_columns_and_sequence(self):
        for version in ('1', '2'):
            with self.subTest(version=version):
                path = self.old_workspace(version)
                workspace.initialize(path)
                backup, = path.parent.glob(path.name + f'.v{version}-*.sqlite3')
                self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
                with closing(connect(backup)) as old, closing(connect(path)) as c, c:
                    self.assertEqual(workspace.schema_version(old), version)
                    workspace.compare_originals(old, c)
                    workspace.check_database(c)
                    self.assertEqual(workspace.schema_version(c), workspace.SCHEMA_VERSION)
                    self.assertEqual(care.profile(c), dict(DOCTOR_DEFAULTS, doctor_name='林医生'))
                    if version == '2':
                        self.assertEqual(scalar(c, 'SELECT version FROM journey_state'), 'v11')
                    codes = {x[0] for x in c.execute('SELECT code FROM member')}
                    self.assertEqual(len(codes), 2)
                    for code in codes:
                        self.assertRegex(code, r'^CS-[A-Z0-9]{6}$')
                    doc, patient = workspace.demo_scopes(c)
                    self.assertEqual(care.people(doc, {'q': 'A-01'})[0]['name'], '小桥')
                    self.assertEqual(care.add_member(patient, {'name': '新增甲'})['id'], 40)
                    care.add_member(patient, {'name': '新增乙', 'mrn': ''})
                    with self.assertRaises(Fault):
                        care.add_member(patient, {'name': '同号', 'mrn': 'A-02'})
                    before = rows(c, 'SELECT * FROM member ORDER BY id')
                workspace.migrate(path)
                with closing(connect(path)) as c:
                    self.assertEqual(rows(c, 'SELECT * FROM member ORDER BY id'), before)
                self.assertEqual(list(path.parent.glob(path.name + '.v*')), [backup])

    def test_v13_failure_rolls_back_whole_chain_including_member_rebuild(self):
        for version in ('1', '2'):
            path = self.old_workspace(version)
            original = checksum(path)
            with patch.object(workspace, 'member_code', side_effect=RuntimeError('回填失败')):
                with self.assertRaisesRegex(RuntimeError, '回填失败'):
                    workspace.migrate(path)
            self.assertEqual(checksum(path), original)
            with closing(connect(path)) as c:
                self.assertEqual(workspace.schema_version(c), version)
                workspace.check_database(c)
                self.assertNotIn('code', [r[1] for r in c.execute('PRAGMA table_info(member)')])
                self.assertEqual(scalar(c, 'SELECT count(*) FROM member'), 2)
            workspace.migrate(path)


class Deployment(LocalService):
    def test_v14_two_servers_isolate_tokens_profiles_keys_files_and_index(self):
        second, cookie = self.start('qa-m1-b', 'cloud')
        def cloud(name, data=None, status=200):
            return self.call('/api/doctor/' + name, data, cookie, status, server=second)[0]
        switch = 'model-settings'
        self.assertEqual(self.doctor(switch)['deployment_mode'], 'private')
        self.assertEqual(cloud(switch)['deployment_mode'], 'cloud')
        self.doctor('doctor-profile', {'doctor_name': '林医生'})
        self.assertEqual(cloud('home')['doctor'], DOCTOR_DEFAULTS)
        first_key, second_key = 'qa-private-key', 'qa-cloud-key'
        address = 'http://127.0.0.1:9900/v1'
        config = dict(provider='custom', endpoint=address, model='模型甲', key=first_key)
        self.doctor(switch, config)
        self.assertFalse(cloud(switch)['enabled'])
        cloud(switch, dict(config, model='模型乙', key=second_key))
        for server, key, name in [(self.server, first_key, '模型甲'), (second, second_key, '模型乙')]:
            cfg = server.provider
            self.assertEqual(cfg['model'], name)
            file = store.config_file(server.db_path)
            self.assertEqual(file.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(file.with_name('custom.key').stat().st_mode & 0o777, 0o600)
            self.assertNotIn(key, file.read_text())
            with patch.object(model.http.client, 'HTTPConnection') as conn:
                conn.return_value.getresponse.return_value.status = 200
                with model.connection(cfg, model.payload(cfg, []), 2):
                    self.assertEqual(conn.return_value.request.call_args.kwargs['headers']['Authorization'], 'Bearer ' + key)
        self.assertNotIn(first_key, j(self.doctor(switch)))
        self.assertNotIn(second_key, j(cloud(switch)))
        cloud(switch, dict(provider='openai', model='模型丙', key='qa-openai'))
        self.assertEqual(self.server.provider['model'], '模型甲')
        self.assertFalse(store.key_file('openai', self.path).exists())
        forged = self.doc.replace(str(self.server.server_port), str(second.server_port), 1)
        self.call('/api/doctor/home', cookie=forged, status=401, server=second)
        iid, token = self.invite()
        self.call('/api/public/invite?token=' + token, server=second, status=410)
        receipt = self.submit(token)
        self.review(iid)
        device = self.claim(token, receipt)
        self.call('/api/consult/session', cookie=device.replace(str(self.server.server_port), str(second.server_port), 1),
                  status=401, server=second)
        f = self.doctor('upload', {'name': '甲.txt', 'data': 'YWJj'})
        cloud('attachment?id=' + str(f['id']), status=404)
        thread = self.doctor('thread-create', {})
        cloud('thread?id=' + str(thread['id']), status=404)
        self.doctor('program-save', dict(title='甲库独有索引', disease='虚构', stages=[dict(title='首日', body='甲库独有词条')]))
        with closing(connect(self.path)) as a, closing(connect(second.db_path)) as b:
            sql = "SELECT count(*) FROM chunks WHERE chunks MATCH '独有'"
            self.assertGreater(scalar(a, sql), 0)
            self.assertEqual(scalar(b, sql), 0)

    def test_v14_private_host_allowlist_on_save_load_and_both_requests(self):
        data = dict(provider='local', model='模拟模型', endpoint='https://example.invalid')
        for host in ['localhost', '127.0.0.1', '[::1]', '10.1.2.3', '172.16.0.1', '172.31.255.254', '192.168.2.1']:
            self.doctor('model-settings', dict(data, endpoint=f'http://{host}:8080/v1'))
        for host in ['example.invalid', '192.168.1.2.example.invalid', '172.32.0.1', '172.15.0.1', '8.8.8.8',
                     '169.254.169.254', '[::ffff:8.8.8.8]', 'localhost@8.8.8.8', '0.0.0.0']:
            self.doctor('model-settings', dict(data, endpoint='https://' + host), 400)
        self.doctor('model-settings', dict(data, provider='custom', deployment_mode='cloud'), 400)
        self.doctor('model-settings', dict(provider='openai', model='云端', key='qa-key'), 400)
        self.assertFalse(store.key_file('openai', self.path).exists())
        file = store.config_file(self.path)
        file.write_text(j({'provider': 'local', 'profiles': {'local': data}}))
        self.assertEqual(self.server.provider['provider'], 'disabled')
        self.assert_no_connections(dict(data, deployment_mode='private', db_path=self.path))

    def assert_no_connections(self, cfg):
        with patch.object(model.http.client, 'HTTPConnection') as http, patch.object(model.http.client, 'HTTPSConnection') as tls:
            self.assertEqual(model.select_tools('问题', [], {}, cfg)['names'], [])
            with self.assertRaises(Fault):
                model.complete([], self.fail, cfg)
            http.assert_not_called()
            tls.assert_not_called()

    def test_v14_missing_or_disabled_model_does_not_block_manual_work(self):
        self.assert_no_connections(self.server.provider)
        self.doctor('model-settings', dict(provider='local', model='模型', endpoint='http://localhost:9001'))
        self.doctor('model-settings', {'enabled': False})
        self.assert_no_connections(self.server.provider)
        iid, token = self.invite()
        receipt = self.submit(token)
        approved = self.review(iid, program=self.plan['ref'], ver=self.plan['current'])
        cookie = self.claim(token, receipt)
        self.call('/api/consult/chat', {'eid': approved['eid'], 'content': '任务'}, cookie, 503)
        self.doctor('dispatch', dict(eid=approved['eid'], kind='instruction', title='阅读', body='材料', confirmed=True))
        self.assertEqual(self.doctor('workbench')['tasks'][0]['title'], '阅读')
