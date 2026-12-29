"""只连本机的虚构 OpenAI 兼容接口，直接断言网络请求体。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gateway
from catalog import j
from test_knowledge import note, PUBLIC
from test_m2_m3 import BoundCase, PDF


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append(body)
        self.send_response(self.server.result)
        stream = body['stream']
        self.send_header('Content-Type', 'text/event-stream' if stream else 'application/json')
        self.end_headers()
        if stream:
            reply = self.server.generate(body)
            delta = {'choices': [{'delta': {'content': reply}, 'finish_reason': 'stop'}]}
            self.wfile.write(('data: ' + j(delta) + '\n\ndata: [DONE]\n').encode())
        else:
            self.wfile.write(j({'choices': [{'message': {'tool_calls': []}}]}).encode())


def start_model(case, mode='private'):
    service = ThreadingHTTPServer(('127.0.0.1', 0), MockHandler)
    service.requests = []
    service.result = 200
    service.generate = lambda req: j({'顺序': gateway.LAYOUT[::-1]})
    job = threading.Thread(target=service.serve_forever, kwargs={'poll_interval': 0.01})
    job.start()
    case.addCleanup(service.server_close)
    case.addCleanup(job.join, 3)
    case.addCleanup(service.shutdown)
    case.server.deployment_mode = mode
    cfg = dict(provider='custom', model='local-qa', endpoint=f'http://127.0.0.1:{service.server_port}/v1')
    case.doctor('model-settings', cfg)
    return service, cfg


class Gateway(BoundCase):
    def test_v18_actual_cloud_http_projection_tool_and_answer(self):
        service, cfg = start_model(self, 'cloud')
        self.doctor('knowledge-save', note(**PUBLIC))
        self.doctor('course-note', dict(eid=1, content='虚构病程甲', confirmed=True, request_id='secret'))
        file = self.consult('upload', **PDF)['id']
        self.consult('handoff', files=[file], question='请核对院内单据甲', confirmed=True)
        self.act('internal_note', content='医生未公开甲')
        thread = self.doctor('thread-create', dict(eid=1))
        q = '小桥 13000000001 的待办、病程和复查材料，禁止转发标记'
        raw = self.doctor('chat', dict(thread, request='one', content=q))
        self.assertIn('医生专用甲', raw)
        self.assertIn('虚构病程甲', raw)
        self.assertIn('云端仅编排段落', raw)
        tool, generation = service.requests
        self.assertFalse(tool['stream'])
        self.assertTrue(generation['stream'])
        self.assertEqual(json.loads(tool['messages'][-1]['content']), {'问题': '核对待办和任务数量', '上文': []})
        self.assertEqual(json.loads(generation['messages'][-1]['content']),
                         {'任务': '核对待办和任务数量', '可选段落': list(gateway.LAYOUT)})
        self.doctor('model-settings', dict(cfg, cloud_counts='allow'), 400)
        self.doctor('model-settings', dict(cfg, cloud_counts=True))
        self.assertTrue(self.doctor('model-settings')['profiles']['custom']['cloud_counts'])
        self.doctor('chat', dict(thread, request='two', content='上次的' + q))
        self.assertEqual(json.loads(service.requests[-1]['messages'][-1]['content'])['数量'],
                         {'医生待处理数': 1, '患者待提交数': 0})
        before = len(service.requests)
        self.assertEqual(self.consult('chat', content='复查材料需要哪些')['answer'], PUBLIC['patient_body'])
        self.assertIn('报告', self.consult('chat', content='收到我的报告了吗')['answer'])
        self.assertEqual(len(service.requests), before)
        service.result = 429
        result = self.doctor('chat', dict(thread, content=q, request='limit'))
        self.assertIn('按记录整理', result)
        for forbidden in ['小桥', '13000000001', '虚构病程', '院内单据甲', '医生未公开甲', '医生专用甲',
                          '禁止转发标记', PDF['name'], 'RAW-PRIVATE', PUBLIC['patient_body'], self.plan['title']]:
            self.assertNotIn(forbidden, j(service.requests))

    def test_private_compatible_model_receives_only_relevant_excerpts(self):
        service, cfg = start_model(self)
        self.doctor('model-settings', dict(cfg, cloud_counts=True), 400)
        self.doctor('knowledge-save', note(**PUBLIC))
        service.generate = lambda req: '{"引用":[1]}'
        result = self.consult('chat', content='小桥 13000000001 复查材料应该准备什么')
        self.assertEqual(result['answer'], PUBLIC['patient_body'])
        self.assertEqual(len(service.requests), 1)
        self.assertIn(PUBLIC['patient_body'], j(service.requests))
        for forbidden in ['医生专用甲', '个人复盘', '小桥', '13000000001']:
            self.assertNotIn(forbidden, j(service.requests))
        self.doctor('model-settings', dict(cfg, endpoint='https://outside.invalid'), 400)
        self.assertEqual(self.doctor('model-settings')['provider'], 'custom')
