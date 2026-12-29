"""同一次入组中的多项事实分别保留出处。独立开发表达，不触碰评测材料。"""
import json
import tempfile
import unittest
from unittest.mock import patch

from catalog import j
from core import Scope, day
import evidence
import case_review
import care
import gateway
from m5_baseline import setup, upload
import model
import records

LOCAL=dict(provider='local',model='demo',deployment_mode='private')
GUIDE='请逐次核对晨间自测结果和随访记录，再对照已公开的答复。所有项目均不包含未测说明。'


class CaseRead(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(prefix='qa-readcase-')
        self.addCleanup(folder.cleanup)
        self.c,self.doctor=setup(folder.name)
        self.addCleanup(self.c.close)
        with self.c:
            upload(self.doctor,'晨间整理流程',GUIDE)

    def ask(self,q,eid=2,response='{"重点":[1,2]}',valid=True):
        messages,refs=evidence.prepare(self.doctor,eid,q,tools=['search_knowledge_base','get_record_entry'])
        self.assertEqual(refs,[])
        with patch.object(model,'complete',return_value=(response,dict(end='stop'))) as api:
            result,state=gateway.answer(messages,lambda _:None,LOCAL,allow_records=True)
        self.assertEqual(api.call_count,1)
        self.assertNotIn(GUIDE,j(api.call_args.args[0]))
        self.assertNotIn('医生专用',j(api.call_args.args[0]))
        self.assertNotIn('5.9',result)
        if valid:
            self.assertEqual(state.get('boundary'),'病程核对')
        else:
            self.assertEqual(state.get('channel'),'records')
        return result,json.loads(messages[-1]['content'])['当前资料']['系统记录']

    def test_note_and_published_answer_separate_with_links(self):
        for q in ['把上次的医生手记与给患者的答复分列','请分别给出医生记录及公开反馈的内容',
                  '请对照这次随访记录和回执 3 的回复']:
            with self.subTest(question=q):
                text,facts=self.ask(q)
                self.assertIn('已核对最近两次的自测时刻和单位',text)
                self.assertIn('自测记录和外出未测的说明都收到了',text)
                self.assertIn('档案 4',text)
                self.assertIn('回执 3',text)
                self.assertIn('公开回复',text)
                self.assertIn(dict(kind='document',id=4),records.case_sources(facts))
                self.assertNotIn('清单',text)
        text,facts=self.ask('查回执 999 的医生手记和已公开回复')
        self.assertIn('未查到',text)
        self.assertNotIn('外出',j(facts))

    def test_current_readings_provenance_and_gaps(self):
        for q in ['晨间自测两次的变化和更正项','比较最近两条读数，给我订正记录的依据',
                  '最近两次晨间自测哪条由医生修正，请注明出处']:
            with self.subTest(question=q):
                text,facts=self.ask(q,response='{"重点":[1]}')
                for word in ('6.1 mmol/L','5.8 mmol/L',day(-1),day(-2),'患者自述','医生确认','订正','档案 3'):
                    self.assertIn(word,text)
                self.assertNotIn('5.9',j(facts))
                self.assertIn('前次　'+day(-2)+' 07:45\n6.1 mmol/L',text)
                self.assertIn('最近　'+day(-1)+' 07:45\n5.8 mmol/L',text)
                self.assertNotIn('电话核对复查资料',text)
        for q in ['晨间漏测是怎么回事，还安排了什么随访？','看看缺测和下次计划',
                  '没有记录读数的那天是什么情况，随后要联系患者做什么？']:
            with self.subTest(question=q):
                text,_=self.ask(q)
                self.assertIn(day(-3),text)
                self.assertIn('外出未带仪器',text)
                self.assertIn('回顾居家记录和未测原因',text)

    def test_counts_stay_separate_and_evidence_is_not_writable(self):
        for response in ('{"重点":[0]}','{"重点":[99]}','{"重点":[true]}','{"重点":[1],"文字":"不实内容"}'):
            text,_=self.ask('统计未处理、患者未提交和下次计划',1,response,False)
            self.assertNotIn('不实内容',text)
        for eid in (1,2):
            text,facts=self.ask('分别核对未办结事项、患者待交任务数及个人随访安排',eid)
            for field in ('患者待提交数','医生待处理数'):
                self.assertIn(f'{field} {facts[field]} 项',text)
            self.assertIn(day(3) if eid==1 else day(7),text)

    def test_pending_response_in_workload_is_not_a_published_reply(self):
        for question in ('待交、待反馈和待跟进各有多少？','请汇总逾期任务、待办和安排',
                         '工作台要处理哪些待办和回复？','核对未办结和待回复的任务'):
            self.assertEqual(case_review.topics(question),[])

    def test_case_question_does_not_suppress_named_or_general_material(self):
        for q,eid in [('《晨间整理流程》里让医生怎么核对监测变化',2),
                      ('请按我的文件对照晨间自测的变化',2),('晨间自测的反馈该怎么整理',None)]:
            messages,refs=evidence.prepare(self.doctor,eid,q)
            self.assertIn(GUIDE,j(messages))
            self.assertTrue(refs)
        patient=Scope(self.c,None,bound_member=self.doctor.enrollment(2)['member'])
        messages,refs=evidence.prepare(patient,2,'核对医生的手记和公开答复')
        self.assertNotIn('已核对最近两次的自测时刻',j(messages))
        self.assertNotIn(GUIDE,j(messages))

    def test_missing_record_is_not_replaced_by_another_receipt(self):
        q='回执 2 的医生手记和公开回复分别是什么'
        result,facts=self.ask(q,1)
        self.assertIn('已对照复查清单',result)
        self.assertIn('未查到',result)
        self.assertNotIn('请保留原件。',result)
        self.assertNotIn('当前阶段',facts)
        self.assertNotIn('监测序列',facts)
        self.assertNotIn('个人随访安排',facts)
        self.assertEqual(facts['医生公开回复'],[])

    def test_note_end_and_no_model_path_retain_the_same_scope(self):
        with self.c:
            care.confirm_note(self.doctor,dict(eid=2,todo=3,occurred=day(),confirmed=True,
                  content='前段核对。'*330+'末段需要再次查验。',basis='对照材料',request_id='long-note'))
        q='列出回执 3 的医生手记和公开反馈'
        messages,_=evidence.prepare(self.doctor,2,q)
        with patch.object(model,'complete',side_effect=AssertionError('未启用本地模型')):
            output,metrics=gateway.answer(messages,lambda _:None,model.disabled('private'),allow_records=True)
        self.assertEqual(metrics['channel'],'records')
        self.assertIn('末段需要再次查验。',output)
        self.assertNotIn('已对照复查清单',output)
        self.assertIn('末段需要再次查验。',self.ask(q)[0])
