"""V40。使用真实本机 HTTP 接收器核对整包，仅用虚构入组、资料及改稿。"""
import json

from catalog import j
import gateway
from test_files import file_data
from test_gateway import start_model
from test_knowledge import note, PUBLIC
from test_reuse import ReuseCase, RULE


class Boundary(ReuseCase):
    def test_file_topic_revision_and_multi_question_stay_local_even_after_throttling(self):
        private = '复查清单先核对蒲公英戳记，再核对另附原件清单。'
        name = '紫杉清单.md'
        ref = self.doctor('asset-upload',file_data(name,private))['ref']
        self.doctor('knowledge-save', note(**PUBLIC))
        question = '复查材料要带什么？下次安排在哪里？'
        wiki = self.doctor('wiki?ref='+ref)['changes'][0]
        self.doctor('memory-suggest',dict(eid=1,draft=self.edited['id'],version=self.edited['version']),409)
        revised = self.change(self.generate(request_id='new'),reply=self.edited['reply'],request_id='revised')
        ids = dict(eid=revised['eid'], draft=revised['id'], version=revised['version'])
        service, _ = start_model(self, 'cloud')

        def check():
            read = self.doctor('file-query', dict(question='查复查清单', ref=ref, version=1))
            self.assertEqual(read['mode'],'原文检索')
            self.assertIn(private,j(read['sources']))
            card = self.doctor('wiki-suggest',dict(id=wiki['id']))
            self.assertIn(private,j(card['fields']))
            self.assertEqual(card['mode'],'原文整理')
            edit = self.doctor('memory-suggest',ids)
            self.assertEqual(edit['mode'],'原文整理')
            self.assertEqual(edit['fields']['body'],RULE)
            reply = self.consult('chat',content=question)
            self.assertIn(PUBLIC['patient_body'],reply['answer'])
            self.assertNotIn('蒲公英',j(reply))
            self.assertEqual(self.sql('SELECT count(*) FROM knowledge_version'),1)
            self.assertEqual(self.sql('SELECT count(*) FROM reuse_event'),0)
            self.assertEqual(self.sql('SELECT count(*) FROM todo_action'),1)

        check()
        self.assertEqual(service.requests,[])
        service.generate = lambda _: j({'顺序':list(gateway.DRAFT_LAYOUT)})
        d = dict(question='核对《紫杉清单》以及小桥的复查材料')
        self.assertEqual(self.generate(request_id='ok',**d)['mode'],'cloud')
        service.result = 429
        self.assertEqual(self.generate(request_id='throttled',**d)['mode'],'records')
        check()
        self.assertEqual(len(service.requests),2)
        for message in service.requests:
            self.assertEqual(json.loads(message['messages'][-1]['content']),
                             {'任务':'组织随访反馈','可选段落':list(gateway.DRAFT_LAYOUT)})
        for forbidden in ('蒲公英','紫杉清单',RULE,'小桥','13000000001','蓝色窗口','本次.pdf','贴纸',
                          PUBLIC['patient_body'],'医生专用甲',question):
            self.assertNotIn(forbidden,j(service.requests))
