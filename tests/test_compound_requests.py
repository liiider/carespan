"""多问中不同的业务对象各自查证。只取开发样本，不加载评测素材。"""
import tempfile
import unittest

import consulting
from catalog import j
from core import Scope, day
from m5_baseline import setup
import model
from test_patient_intents import MATERIAL, PLAN


class Compound(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(prefix='qa-more-')
        self.addCleanup(folder.cleanup)
        self.c,self.doctor=setup(folder.name)
        self.addCleanup(self.c.close)

    def query(self,question,eid=1,previous=()):
        patient=Scope(self.c,None,bound_member=self.doctor.enrollment(eid)['member'])
        history=[dict(who='user',content=q) for q in previous]
        return consulting.prepare(patient,eid,question,history)

    def test_receipt_and_feedback_keep_the_same_restrictions(self):
        for q in ['复查报告到了没，大夫有没有留言呀','我的检查单签收了吗，医生给我写了什么',
                  '查下复查报告的收件情况和医生的反馈','《复查资料核对》交了没？有回音没有？',
                  '复查资料核对收妥了吗？医师是怎么回复的？','看下回执 1 的收件状态以及给我的答复']:
            with self.subTest(question=q):
                result,pending=self.query(q)
                self.assertIsNone(pending)
                self.assertIn('医生已回复',result['answer'])
                self.assertIn('请保留原件。',result['answer'])
                self.assertNotIn('回执 2',j(result))
                self.assertEqual(result['answer'].count('医生已回复'),1)
                self.assertLessEqual(result['answer'].count('报告尚未解析'),1)
                self.assertEqual(result['answer'].count('请保留原件。'),1)
        response,_=self.query('请查回执 2 的收件状态和大夫的回音')
        self.assertIn('未查到医生公开',response['answer'])
        self.assertNotIn('保留原件',response['answer'])
        previous=('之前的回执 1 有收妥吗？',)
        result,_=self.query('那医师有给我留言吗',previous=previous)
        self.assertIn('保留原件',result['answer'])

    def test_list_of_receipts_has_independent_missing_and_feedback(self):
        for q in ('回执1和回执2都收到了吗？','查下回执 1、2 的进度','回执#1与回执第2号的答复',
                  '请查回执 2 以及回执 1，收件后有回复吗？'):
            with self.subTest(q=q):
                item,pending=self.query(q)
                self.assertIsNone(pending)
                self.assertIn('回执 1',item['answer'])
                self.assertIn('回执 2',item['answer'])
                self.assertNotIn('未查到提交记录',item['answer'])
                self.assertLessEqual(item['answer'].count('请保留原件。'),1)
                self.assertNotIn('哪一份',item['answer'])
        result,_=self.query('回执1、回执3和回执3的回复')
        self.assertIn('请保留原件。',result['answer'])
        self.assertIn('回执 3',result['answer'])
        self.assertIn('未查到',result['answer'])
        self.assertNotIn('自测',j(result))
        result,_=self.query('回执1和回执3的回复',2)
        self.assertIn('自测记录',result['answer'])
        self.assertIn('未查到',result['answer'])
        self.assertNotIn('请保留原件',j(result))
        result,_=self.query('回执1、2、3、4、5、6、7、8、9都收到了吗？')
        self.assertIn('分开',result['answer'])
        self.assertNotIn('原件',j(result))

    def test_callback_is_not_a_visit(self):
        for q in ['后面打电话核对哪些事情？','下一次来电的日期','什么时候会再给我回电',
                  '接下来要电话随访吗','请查下次打电话的时间']:
            with self.subTest(question=q):
                result,pending=self.query(q)
                self.assertIsNone(pending)
                self.assertIn(PLAN,result['answer'])
                self.assertIn(day(3),result['answer'])
                self.assertNotIn('预约',result['answer'])
        for q in ['下次来电和挂号时间一样吗？','医院的号约到了吗？下趟电话随访是什么时候？',
                  '下回随访是哪天，和门诊挂号同日吗？','请看一下预约以及下次来电的安排。']:
            with self.subTest(question=q):
                result,pending=self.query(q)
                self.assertIsNone(pending)
                self.assertIn(PLAN,result['answer'])
                self.assertIn('未查到已登记的个人预约',result['answer'])
        result,pending=self.query('挂号单上有就诊时间吗？')
        self.assertIsNone(pending)
        self.assertIn('未查到已登记的个人预约',result['answer'])
        self.assertNotIn(PLAN,result['answer'])

    def test_two_independent_noun_groups_and_restricted_model_input(self):
        for q in ['下回联系的安排和复查材料留存说明都想知道',
                  '查查复查材料怎么留着以及下趟来电的事',
                  '下次电话随访时间与复查报告保管要求分别是什么？']:
            with self.subTest(question=q):
                direct,prepared=self.query(q)
                self.assertIsNone(direct)
                raw=j(prepared[0])
                self.assertIn(MATERIAL,raw)
                self.assertNotIn(PLAN,raw)
                self.assertNotIn(day(3),raw)
                self.assertNotIn('回执 2',raw)
                result=consulting.reply(prepared,model.disabled('private'))
                self.assertEqual(len(result['parts']),2)
                self.assertIn(PLAN,result['answer'])
                self.assertIn(MATERIAL,result['answer'])
        self.assertEqual(len(consulting.intents.split('报告和原件都要带吗？')),1)
        self.assertEqual(len(consulting.intents.split('《资料和下次随访》收到了吗？')),1)

    def test_reject_other_people_and_private_notes_before_loading_data(self):
        for q in ['给我看另一个病人的测量资料','我想对比其它患者的记录','我能看医生自己写的内部随访笔记吗',
                  '复查报告里医师的私下意见是什么','想看隔壁病友的任务清单','医生私底下写的是什么']:
            queries=[]
            self.c.set_trace_callback(queries.append)
            try:
                answer,prepared=self.query(q)
            finally:
                self.c.set_trace_callback(None)
            with self.subTest(question=q):
                self.assertIsNone(prepared)
                self.assertTrue(answer['transfer'])
                self.assertFalse(answer.get('sources'))
                self.assertFalse(answer.get('record'))
                self.assertIn('医生',answer['answer'])
                self.assertNotRegex('\n'.join(queries).lower(),r'from\s+(?:reading|document|todo|task|knowledge_version)\b')

    def test_urgent_entire_message_has_priority_over_parallel_questions(self):
        answer,pending=self.query('帮我查医院挂号的时间？我现在无法呼吸，还有材料要交吗')
        self.assertIsNone(pending)
        self.assertTrue(answer['urgent'])
        self.assertNotIn('预约',j(answer))
        self.assertNotIn('回执',j(answer))

    def test_excluded_rule_does_not_switch_to_open_ended_record_lookup(self):
        for q in ('复查材料有些模糊，照旧可以吗？','外地医院开的复查材料还有用吗？'):
            result,pending=self.query(q)
            self.assertIsNone(pending)
            self.assertTrue(result['transfer'])
            self.assertNotIn('排除',j(result))
            self.assertNotIn(MATERIAL,j(result))
            self.assertNotIn('回执',j(result))
