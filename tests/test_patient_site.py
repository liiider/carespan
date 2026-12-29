"""V15 的本机患者入口和错误处理。真机、反向代理和 TLS 仍须另测。"""
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import app
import care
from catalog import j
from test_m1 import LocalService


class PatientSite(LocalService):
    def test_patient_site_permits_only_patient_surfaces_and_never_prints_payloads(self):
        iid, token = self.invite()
        clinic, port = self.server, self.server.server_port
        log = io.StringIO()
        with app.patient_site(clinic, 0) as patient, redirect_stdout(log), redirect_stderr(log):
            site = patient.server_port
            self.assertNotEqual(site, port)
            self.assertEqual(self.doctor('home')['patient_port'], site)
            self.assertEqual(patient.server_address[0], '127.0.0.1')
            self.assertEqual(self.call('/local-status')[0]['patient_port'], site)
            self.call('/consult', status=404)
            self.call('/api/public/invite?token=' + token, status=404)

            def visit(path, data=None, cookie='', status=200):
                return self.call(path, data, cookie, status, server=patient)

            for path in ('/', '/doctor', '/local-status', '/api/doctor/home', '/api/doctor/model-settings',
                         '/api/doctor/attachment?id=1', '/api/doctor/original?id=1', '/api/patient/home', '/patient',
                         '/app.py', '/doctor.js', '/records.js', '/desktop.css', '/model', '/database.sqlite3'):
                visit(path, cookie=self.doc, status=404)
            visit('/api/doctor/login', {'user': 'doctor', 'password': 'demo'}, status=404)
            for path in (*app.PATIENT_STATIC, '/invite/' + token, '/consult'):
                self.assertNotIn('CareSpan', visit(path)[0])
            visit('/api/public/invite?token=' + token)
            _, proof = visit('/api/public/invite-submit', dict(token=token, consent=True,
                                                               name='日志不可见样本', phone='13000000001'))
            self.review(iid, program=self.plan['ref'], ver=self.plan['current'])
            _, device = visit('/api/public/invite-claim', {'token': token}, proof)
            visit('/api/consult/session', cookie=device)
            content = '只允许在本轮看到的个人安排'
            question = dict(eid=1, content=content, round='sample')
            visit('/api/consult/chat', question, device)
            self.assertTrue(clinic.rounds)
            self.call('/api/consult/chat', question, device, 403, server=patient, origin='http://127.0.0.1:' + str(port))
            with patch.object(care, 'consult_session', side_effect=ValueError(token + content + 'TEST-CREDENTIAL')):
                message = visit('/api/consult/session', cookie=device, status=500)[0]
            self.assertIn('重试', message['error'])
            self.doctor('binding-revoke', {'member': 1})
            self.assertFalse(clinic.rounds)
            visit('/api/consult/session', cookie=device, status=401)
        self.assertIsNone(clinic.patient_port)
        self.assertIn('业务请求处理失败', log.getvalue())
        for word in (token, proof, device, self.doc, content, '日志不可见样本', 'TEST-CREDENTIAL', '13000000001'):
            self.assertNotIn(word, log.getvalue() + j(message))

    def test_patient_port_rejects_legacy_mode_and_limits_requests(self):
        self.server.legacy_qa = True
        with self.assertRaises(app.Fault):
            with app.patient_site(self.server, 0):
                self.fail('旧入口不得与患者专用端口同时启动')
        self.server.legacy_qa = False
        with app.patient_site(self.server, 0) as patient:
            for _ in range(120):
                patient.limit_requests('127.0.0.1')
            self.call('/api/consult/session', server=patient, status=429)
            self.assertIn('programs', self.doctor('home'))
