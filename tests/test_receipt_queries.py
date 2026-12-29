"""患者和医生在多次同题的入组里按原始回执、日期和标题定位。"""
import json
from contextlib import closing

from catalog import connect, j
from core import day
from test_gateway import start_model
from test_m2_m3 import BoundCase


class ReceiptQueries(BoundCase):
    def forms(self):
        self.write(self.create(title='清单核对'), dict(answers={'q1': 1}))
        self.act('public_reply', content='前次反馈请核对', visible_to_patient=True)
        self.write(self.create(title='清单核对', due=day(-1)), dict(answers={'q1': 0}))
        self.act('public_reply', id=2, content='这次已经确认', visible_to_patient=True)

    def ask(self, content):
        return self.consult('chat', content=content)['answer']

    def test_select_past_submission_and_refer_to_the_same_reply(self):
        self.forms()
        for q in ('回执 1 我选了什么？', '回执#1 的答案', '回执 1 当时我勾选的是哪项？', '回执第 1 号《清单核对》怎么填的？'):
            answer = self.ask(q)
            self.assertIn('稍后补交', answer)
            self.assertIn('回执 1', answer)
            self.assertNotIn('这次已经确认', answer)
        later = self.ask('那医生怎么说的？')
        self.assertIn('前次反馈请核对', later)
        self.assertNotIn('这次已经确认', later)
        self.assertIn('这次已经确认', self.ask('回执 2 回复了什么？'))
        previous = self.ask('那我选了什么？')
        self.assertIn('回执 2', previous)
        self.assertNotIn('稍后补交', previous)
        self.assertIn('回执 2', self.ask('上次《清单核对》选了什么？'))
        self.assertNotIn('稍后补交', self.ask('我上次的答案'))

    def test_missing_id_title_or_conflicting_date_never_fall_back_to_the_latest(self):
        self.forms()
        for q in ['回执 3 选了什么？', '昨天的回执 2 选了什么？', '上次《没派发》选了什么？',
                  '《没派发》提交了吗？', '《没派发》的回复呢？', '回执 2《没派发》的回复呢？']:
            answer = self.ask(q)
            self.assertIn('未查到', answer)
            for secret in ('资料是否齐全', '稍后补交', '前次反馈', '这次已经确认'):
                self.assertNotIn(secret, answer)
        self.assertIn('回执 2', self.ask('回执 2'))
        self.assertIn('回执 1', self.ask('回执 1'))
        self.assertNotIn('这次已经确认', self.ask('回执 1'))

    def test_explicit_day_narrows_source_and_same_day_requests_clarification(self):
        self.forms()
        ambiguous = self.ask('今天的问卷选了什么？')
        self.assertIn('回执 1', ambiguous)
        self.assertIn('回执 2', ambiguous)
        self.assertNotIn('资料是否齐全', ambiguous)
        self.assertIn('稍后补交', self.ask('回执 1'))
        with closing(connect(self.path)) as c, c:
            c.execute('UPDATE task SET submitted=? WHERE id=1', (day(-1)+' 18:00:00',))
            c.execute('UPDATE todo SET created=? WHERE task=1', (day(-1)+' 18:00:00',))
        for q in ('我昨天填了什么？', day(-1)+'问卷选了什么？'):
            self.assertIn('稍后补交', self.ask(q))
        self.assertNotIn('稍后补交', self.ask('我今天填了什么？'))

    def test_versions_are_identified_by_receipt_without_regranting_old_article(self):
        spec = dict(kind='article', title='清单说明', body='旧文绝不进入咨询', category='QA', publish=True)
        raw = self.doctor('asset-save', spec)
        old = self.create(kind='article', ref=raw['ref'], ver=1)
        self.write(old, dict(read=True))
        self.doctor('asset-save', dict(spec, ref=raw['ref'], current=1, body='新文也不直接进入咨询'))
        new = self.create(kind='article', ref=raw['ref'], ver=2)
        self.write(new, dict(read=True))
        for q, wanted in [('当时回执 1 的《清单说明》是第几版？', '第 1 版'),
                          ('回执 2 是哪个版本？', '第 2 版'), ('上次发给我的是哪一版？', '第 2 版'),
                          ('回执 3 当时是哪一版？', '未查到')]:
            answer = self.ask(q)
            self.assertIn(wanted, answer)
            self.assertNotIn('进入咨询', answer)
        ambiguous = self.ask('当时《清单说明》是第几版？')
        self.assertIn('回执 1', ambiguous)
        self.assertIn('回执 2', ambiguous)
        self.assertIn('第 1 版', self.ask('回执 1'))

    def test_doctor_model_body_and_tool_entries_exclude_other_submissions(self):
        self.forms()
        server, _ = start_model(self)
        server.generate = lambda _: '请核对本次选择'
        thread = self.doctor('thread-create', dict(eid=1))
        for index, q in enumerate(('回执 1 的问卷怎么填的？', '回执 2 的答案呢？', '回执 9 的问卷选了什么？')):
            self.doctor('chat', dict(thread, request='receipt-'+str(index), content=q))
            messages = server.requests[-1]['messages']
            facts = json.loads(messages[-1]['content'])['当前资料']['系统记录']
            if index < 2:
                self.assertEqual(facts['提交次数'], 1)
                self.assertEqual(facts['最近填答记录'][0]['回执'], index+1)
                self.assertEqual(facts['最近填答记录'][0]['作答'][0]['选择'], ('稍后补交', '齐全')[index])
                self.assertNotIn(('这次已经确认', '前次反馈请核对')[index], j(facts))
            else:
                self.assertEqual(facts['提交次数'], 0)
                self.assertFalse(facts['最近填答记录'])
                self.assertNotIn('资料是否齐全', j(messages))
            self.assertNotIn('请核对本次选择', j(messages))

    def test_reenrolled_patient_cannot_query_an_earlier_project_by_number(self):
        self.forms()
        another = self.doctor('program-save', dict(title='独立项目', disease='虚构', stages=[dict(title='第一阶段')]))
        eid = self.doctor('join', dict(member=1, ref=another['ref'], ver=another['ver']))['eid']
        self.write(self.create(eid=eid, title='清单核对', question='另一项目的选择'), dict(answers={'q1': 0}))
        self.round.update(eid=eid, round='different')
        denied = self.ask('回执 1《清单核对》怎么填的？')
        self.assertIn('未查到', denied)
        self.assertNotIn('稍后补交', denied)
        self.assertIn('另一项目的选择', self.ask('回执 3 选了什么？'))

    def test_multiple_numbers_and_a_followup_are_checked_again_after_reentry(self):
        self.forms()
        history=self.ask('请查回执 1 和回执 2 的进度')
        self.assertIn('回执 1',history)
        self.assertIn('回执 2',history)
        repeated=self.ask('那医生分别回复了什么？')
        self.assertIn('前次反馈',repeated)
        self.assertIn('这次已经确认',repeated)
        self.assertIn('哪一份',self.ask('那一份呢？'))
        self.doctor('end',dict(eid=self.eid,state='已完成'))
        new=self.doctor('join',dict(member=1,ref=self.plan['ref'],ver=self.plan['current']))['eid']
        self.write(self.create(eid=new,title='清单核对',question='重新开始的选择'),dict(answers={'q1':0}))
        self.act('public_reply',id=3,content='本次清单已核对',visible_to_patient=True)
        self.round.update(eid=new,round='re-enter')
        for q,word in (('回执1和回执3的回复','本次清单已核对'),
                       ('回执 2、3 分别选了什么？','重新开始的选择')):
            answer=self.ask(q)
            self.assertIn(word,answer)
            self.assertIn('未查到',answer)
            for phrase in ('前次反馈','这次已经确认','稍后补交'):
                self.assertNotIn(phrase,answer)
        self.assertIn('前次反馈',j(self.doctor('person?id=1')['timeline']))
