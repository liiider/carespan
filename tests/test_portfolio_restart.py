"""V26 + V39。同一虚构工作库两次重启，普通 UTF-8 编辑器往返。"""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import tempfile

from catalog import j
import test_continuity
from test_drafts import DraftCase
from test_portfolio import unpack, payload


class Restart(DraftCase):
    prepare_monitor = test_continuity.Continuity.prepare_monitor
    restart = test_continuity.Continuity.restart

    def test_edit_and_review_after_restarting_without_new_tasks(self):
        self.prepare_monitor()
        self.assertEqual(self.consult('chat',content='本轮专用问法，监测记录怎么补？')['answer'],self.approved)
        self.consult('exit')
        self.assertFalse(self.server.rounds)
        self.restart()
        with closing(HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)) as conn:
            conn.request('GET','/api/doctor/file-export',headers={'Cookie':self.doc})
            response = conn.getresponse()
            self.assertEqual(response.status,200)
            exported = unpack(response.read())
        raw = b'\n'.join(exported.values()).decode()
        for hidden in ['上次已核对仪器记录','医生电话核对','小桥','5.8','原始读数','内部专用本次备注',
                       '本轮专用问法','回顾缺测说明','上次提交的记录已经收到','当天未带仪器']:
            self.assertNotIn(hidden,raw)
        self.assertIn(self.approved,raw)
        version = '核对时写明读数的提供者与单位。'
        with tempfile.TemporaryDirectory(prefix='qa-editor-') as folder:
            profile = Path(folder)/'PROFILE.md'
            profile.write_bytes(exported['PROFILE.md'])
            body = profile.read_text(encoding='utf-8')
            self.assertIn('核对时写明谁提供了读数。', body)
            profile.write_text('---\n患者可见: true\n---\n'+body.replace('核对时写明谁提供了读数。',version),
                               encoding='utf-8')
            req = payload(profile.read_bytes(),profile.name)
        self.assertEqual(self.doctor('file-import',req)['added'],1)
        self.assertNotIn(version,j(self.doctor('case-brief?eid=1')))
        self.restart()
        self.assertFalse(self.server.rounds)
        p, = self.doctor('proposals')['items']
        self.assertEqual(p['fields']['body'],version)
        self.assertNotIn('患者可见',j(p))
        self.doctor('proposal-review',dict(id=p['id'],revision=p['revision'],fields=p['fields'],
                    confirmed=True,reviewed=True,request_id='review',action='adopt'))
        revised = self.generate(todo=None, question='回顾近两次自测和缺项')
        self.assertIn(version,j(revised['knowledge']))
        self.assertNotIn(version,revised['reply'])
        for phrase in ('6.1','5.8','当天未带仪器','上次已核对仪器记录','回顾缺测说明'):
            self.assertIn(phrase,revised['summary'])
        self.assertEqual(self.consult('chat',content='监测记录怎么补？')['answer'],self.approved)
        self.assertEqual(self.sql('SELECT count(*) FROM task'),1)
        self.assertFalse(self.sql('SELECT count(*) FROM todo WHERE resolved_at IS NULL'))
