"""新建体验，隔离、双端授权及临时推理配置回收。"""
from contextlib import closing, nullcontext, redirect_stdout
import http.client
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from catalog import connect, scalar
from core import Fault
import model_store
import qa_workshop as qa
import workspace


class Workshop(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='qa-walk-')
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'qa-walk.sqlite3'

    def read(self,server,url):
        with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as client:
            client.request('GET',url)
            response=client.getresponse()
            return response.status,response.read()

    def test_boundaries_and_existing_workspace_remain_intact(self):
        for bad in ('work.sqlite3','qa-.sqlite3','qa-walk.txt','qa-demo.sqlite3-shm'):
            with self.assertRaises(ValueError):
                qa.build(self.path.with_name(bad),False)
        self.path.write_bytes(b'this database belongs to someone else')
        with self.assertRaises(FileExistsError):
            qa.build(self.path,False)
        self.assertEqual(self.path.read_bytes(),b'this database belongs to someone else')
        another=self.path.with_name('qa-old.sqlite3')
        config=another.with_suffix('.config')
        config.mkdir()
        (config/'user').write_bytes(b'old')
        with self.assertRaises(FileExistsError):
            qa.build(another,True)
        self.assertFalse(another.exists())
        self.assertEqual((config/'user').read_bytes(),b'old')

    def test_new_blank_has_no_member_or_plan(self):
        with qa.serving(self.path,blank=True) as (doc,patient,users):
            self.assertFalse(users)
            self.assertEqual(self.read(doc,'/doctor')[0],200)
            self.assertEqual(self.read(patient,'/api/consult/session')[0],401)
            with closing(connect(self.path)) as c:
                for name in ('member','enrollment','program','task','todo','knowledge_item'):
                    self.assertFalse(scalar(c,'SELECT 1 FROM '+name))
                workspace.check_database(c)
        self.assertTrue(self.path.exists())
        self.assertFalse(self.path.with_suffix('.config').exists())

    def test_local_settings_and_two_port_pages(self):
        address='http://127.0.0.1:3333/v1/chat/completions'
        settings=dict(model='test-model',provider='local',key='test-key',endpoint=address,max_tokens=256)
        with patch.object(qa,'inference',return_value=nullcontext((settings,None,0))) as load:
            with qa.serving(self.path,size='7') as (doc,patient,users):
                load.assert_called_once_with('7')
                self.assertEqual([u['name'] for u in users],['小桥','小宁'])
                for server in doc,patient:
                    self.assertEqual(server.server_address[0],'127.0.0.1')
                    self.assertEqual(server.provider['provider'],'local')
                    self.assertEqual(server.provider['deployment_mode'],'private')
                    self.assertNotIn('key',server.provider)
                self.assertEqual(model_store.stored_key('local',address,self.path),'test-key')
                self.assertNotEqual(doc.server_port,patient.server_port)
                status,raw=self.read(doc,'/local-status')
                self.assertEqual(status,200)
                self.assertEqual(json.loads(raw)['patient_port'],patient.server_port)
                output=io.StringIO()
                with redirect_stdout(output):
                    qa.links(doc,patient,users)
                for word in ('test-key',address):
                    self.assertNotIn(word,output.getvalue()+raw.decode())
                for u in users:
                    self.assertIn(u['path'],output.getvalue())
                    self.assertEqual(self.read(patient,u['path'])[0],200)
                self.assertEqual(self.read(doc,'/doctor')[0],200)
                self.assertEqual(self.read(patient,'/doctor')[0],404)
                self.assertEqual(self.read(patient,'/consult')[0],200)
                self.assertEqual(self.read(patient,'/api/consult/session')[0],401)
        self.assertTrue(self.path.exists())
        self.assertEqual(list(self.path.with_suffix('.config').iterdir()),[])
        with self.assertRaises(FileExistsError):
            qa.build(self.path,False)

    def test_interrupted_key_and_out_of_scope_endpoint(self):
        cfg=dict(model='sample',endpoint='http://127.0.0.1:3322/v1/chat/completions',key='private-workshop')
        for endpoint in ('http://192.168.1.10/v1/chat/completions','https://example.com/v1/chat/completions'):
            with self.assertRaises((ValueError,Fault)),qa.local_key(self.path,dict(cfg,endpoint=endpoint)):
                self.fail('不能连接其他主机')
        with self.assertRaises(InterruptedError),qa.local_key(self.path,cfg):
            raise InterruptedError()
        file=model_store.key_file('local',self.path)
        self.assertFalse(file.exists())
        with qa.local_key(self.path,cfg):
            file.write_bytes(b'replaced')
        self.assertEqual(file.read_bytes(),b'replaced')
        with self.assertRaises(FileExistsError),qa.local_key(self.path,cfg):
            self.fail('不能覆盖已有配置')
