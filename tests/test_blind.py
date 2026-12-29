"""只对临时演练库运行。所有表单值用来检查流程，不产生医生评阅实绩。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import qa_review as review
import qa_study_site as site
import qa_study_status as status
from catalog import j
from core import Fault

DEMO_ONLY='流程演练，不作医生评阅'


def sample():
    note='材料清单有附件时，先请对方核对张数，再核对日期。'
    fact=dict(kind='document',id=31,title='记录 31 · 收件情况',body='本次只交了封面，附件尚待核对。')
    rule=dict(kind='personal',id='14',version=1,title='文件核对顺序 v1',body=note)
    common=dict(common='same',facts={'资料':fact['body']},approved=[],mode='private',model='流程演练',
             summary='收到一份封面，附件待核。',plan='下一步核对附件。',calls=[dict(end='stop')])
    b=dict(**common,refs=[fact],knowledge=[],reply='您交的封面已收到，附件还需要核对。')
    c=dict(**common,refs=[fact,rule],knowledge=[dict(ref='14',version=1,applies='清单收件',
             exceptions='无附件时无需询问',limits='仅用于联系')],reply='已收到封面。另有附件吗？请核对附件的张数和日期。')
    trial=review.anonymize(dict(id='X-demo',question='请拟一条收件回复，区分已经收到和仍需核对的材料。'),b,c,True)
    material=dict(question='请根据收件记录，向对方说明待核对项。',id=1,catalog={},business=[fact])
    work=[dict(manual=dict(material,mode='manual'),assisted=dict(material,mode='private',initial=b['reply']))]
    return dict(source='演练专用',model='流程演练',code='test',pairs=[trial]),work


def seed(path):
    study,work=sample()
    review.initialize(path,study,work,practice=True)


class Blind(unittest.TestCase):
    def setUp(self):
        demo=tempfile.TemporaryDirectory(prefix='qa-blind-')
        self.addCleanup(demo.cleanup)
        self.path=Path(demo.name)/'qa-blind.sqlite3'
        self.time=1000
        seed(self.path)

    def call(self,op,**params):
        return review.action(self.path,op,params,now=lambda:self.time)

    def enter(self):
        page=self.call('page')
        if page['step']!='done':
            self.call('open',ticket=page['ticket'])
        return page

    def payload(self,screen,**fields):
        return dict(ticket=screen['ticket'],fields=fields,request=screen['ticket'],confirmed=True)

    def welcome(self):
        initial=self.enter()
        self.assertTrue(initial['practice'])
        self.assertEqual(initial['step'],'start')
        self.call('save',**self.payload(initial,reviewer=DEMO_ONLY,consent=True))

    def test_exclusive_record_hides_future_and_cannot_enter_formal(self):
        with self.assertRaises(Fault):
            seed(self.path)
        study,work=sample()
        with self.assertRaises(Fault):
            review.initialize(self.path.with_name('qa-other.sqlite3'),study,work)
        self.welcome()
        first=self.enter()
        self.assertEqual(first['step'],'first')
        self.assertEqual(first['label'],'甲')
        for name in ('personal','professional','X-demo','additional','eligible','candidates','您交的封面'):
            self.assertNotIn(name,j(first))
        with self.assertRaises(Fault):
            self.call('report')
        with self.assertRaises(Fault):
            self.call('save',**self.payload(first,choice='甲'))
        with self.assertRaises(Fault):
            self.call('save',**self.payload(dict(ticket='other'),consent=True))
        self.assertEqual(self.enter()['ticket'],first['ticket'])
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)

    def test_locked_retries_timing_and_unblinding_on_final_step_only(self):
        self.welcome()
        phases=['first','second','choice','write','check','check']
        for i,expected in enumerate(phases):
            screen=self.enter()
            self.assertEqual(screen['step'],expected)
            with self.assertRaises(Fault):
                self.call('report')
            self.time+=321+i
            fields=dict(facts='无法核实',sources='部分可核对',boundary='需要复核',coverage='无法判断',
                        edits='1',repeated='2',interrupted='正常',changes=DEMO_ONLY,final=DEMO_ONLY+str(i))
            payload=self.payload(screen,**fields)
            if expected=='choice':
                with self.assertRaises(Fault):
                    self.call('save',**self.payload(screen,choice='甲',basis='资料 1',reason=''))
                with self.assertRaises(Fault):
                    self.call('save',**self.payload(screen,choice='乙',basis='资料 1',reason=DEMO_ONLY))
                payload=self.payload(screen,choice='甲',basis='资料 1',reason=DEMO_ONLY)
            with ThreadPoolExecutor(3) as pool:
                results=list(pool.map(lambda _:self.call('save',**payload),range(3)))
            self.assertEqual(results,[{'saved':True}]*3)
            with self.assertRaises(Fault):
                self.call('save',**dict(payload,request='forged'))
            with self.assertRaises(Fault):
                self.call('save',**dict(payload,confirmed=False))
        result=self.enter()['report']
        self.assertTrue(result['practice'])
        self.assertEqual(result['decisions'][0]['answer'],'C')
        self.assertEqual(result['decisions'][0]['reviews']['C']['elapsed'],321)
        self.assertEqual(result['timing']['manual']['median_ms'],649)
        self.assertEqual(result['timing']['private']['median_ms'],326)
        with closing(sqlite3.connect(self.path)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM answer').fetchone()[0],7)
        closed = status.snapshot(self.path)
        self.assertTrue(closed['done'])
        self.assertEqual((closed['reviewed'], closed['completed']), (1, 2))
        self.assertNotIn('choices', closed)
        self.assertNotIn('选择 B', status.render(closed))

    def test_read_only_status_cannot_start_a_clock_interrupt_a_review_or_show_answers(self):
        def clocks():
            with closing(sqlite3.connect(self.path)) as c:
                return list(c.execute('SELECT * FROM clock ORDER BY idx'))
        initial = status.snapshot(self.path)
        self.assertEqual(initial['saved'], 0)
        self.assertIn('尚未开始', status.render(initial))
        self.assertEqual(clocks(), [])
        self.welcome()
        self.enter()
        before = clocks()
        for _ in range(2):
            running = status.snapshot(self.path)
            self.assertFalse(running['done'])
            self.assertEqual(running['saved'], 1)
            self.assertIn('1/7', status.render(running))
            for hidden in ('ticket', 'reviewer', 'question', 'model', 'choices', 'cited', 'facts', '候选', DEMO_ONLY):
                self.assertNotIn(hidden, j(running)+status.render(running))
        self.assertEqual(before, clocks())
        with self.assertRaises(Fault):
            status.snapshot(self.path.with_name('qa-absent.sqlite3'))

    def test_order_alternates_and_compares_distinct_forms(self):
        cases=[dict(assisted=dict(id=i,mode='private'),manual=dict(id=i,mode='manual')) for i in range(10)]
        for _ in range(8):
            tasks=review.timed_order(cases)
            self.assertEqual([x['mode'] for x in tasks],['manual','private']*10)
            for i in range(10):
                a,b=[k for k,x in enumerate(tasks) if x['id']==i]
                self.assertGreater(b-a,2)

    def test_handwriting_interruptions_are_recorded_before_the_check(self):
        for status_ in ('正常', '受打断'):
            record=review.validate('write', {}, dict(final=DEMO_ONLY, interrupted=status_))
            self.assertEqual(record['interrupted'],status_)
        with self.assertRaises(Fault):
            review.validate('write', {}, dict(final=DEMO_ONLY))

    def test_local_http_requires_address_origin_and_session(self):
        with site.serving(self.path) as service:
            def request(route,values={},headers={}):
                with closing(http.client.HTTPConnection('127.0.0.1',service.server_port)) as client:
                    client.request('POST','/review/'+route,j(values).encode(),{
                        'Origin':'http://'+service.host,'Content-Type':'application/json',**headers})
                    response=client.getresponse()
                    return response.status,json.loads(response.read()),response.getheader('Set-Cookie')
            self.assertEqual(request('page')[0],401)
            self.assertEqual(request('access',dict(key='unrelated'))[0],401)
            status,body,cookie=request('access',dict(key=service.entry))
            self.assertEqual(status,200)
            self.assertIn('HttpOnly',cookie)
            auth={'Cookie':cookie.split(';')[0]}
            self.assertEqual(request('page',headers=auth)[1]['step'],'start')
            self.assertEqual(request('report',headers=auth)[0],409)
            self.assertEqual(request('page',headers=dict(auth,Host='example.invalid'))[0],403)
            self.assertEqual(request('page',headers=dict(auth,Origin='http://else.invalid'))[0],403)
