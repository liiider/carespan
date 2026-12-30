"""同一件材料有几个问题时，不能把一次命中回填到每一问。"""
import json
import tempfile
import unittest
from unittest.mock import patch

import consulting
from core import Scope
import m5_baseline
import model
import qa_patient_papers as papers

LOCAL = dict(provider='local',deployment_mode='private',model='test-qa',max_tokens=256)
PAIR = '小标签要不要保留？小标签上的字体是哪一种？'


class PaperQuestions(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='qa-paper-')
        self.addCleanup(work.cleanup)
        c,doc = m5_baseline.setup(work.name)
        self.addCleanup(c.close)
        with c:
            papers.seed(doc)
        self.s = Scope(c,None,bound_member=doc.enrollment(1)['member'])

    def ask(self,q,selection):
        with patch.object(model,'complete',return_value=(json.dumps(selection),{})) as call:
            result = papers.inspect(self.s,q,LOCAL)
        call.assert_called_once()
        self.assertNotIn('已提交材料',str(call.call_args.args[0]))
        return result,call.call_args.kwargs['cfg']['_format']['json_schema']['schema']

    def test_repeated_item_and_unrelated_subquestion(self):
        for q,selection,index in ((PAIR,{'引用1':[1],'引用2':[]},0),
                     ('小标签上的字体是哪一种？下次随访安排是什么？小标签要不要保留？',
                         {'引用1':[],'引用2':[1]},2)):
            response,schema = self.ask(q,selection)
            self.assertEqual(schema['required'],['引用1','引用2'])
            self.assertEqual(response['parts'][index]['answer'],papers.LABEL)
            unknown = response['parts'][-1 if not index else 0]
            self.assertTrue(unknown['transfer'])
            self.assertNotIn('sources',unknown)
            self.assertEqual(response['answer'].count(papers.LABEL),1)
            self.assertEqual(len(response['sources']),1)
            self.assertEqual(response['mode'],'matched')
            if index:
                self.assertTrue(response['parts'][1]['record'])

    def test_invalid_or_foreign_number_cannot_answer_another_question(self):
        for wrong in ([2],[1,2],[True],['1'],{},[0],[999]):
            result,_ = self.ask('小标签要保留吗？封套要保管吗？',{'引用1':wrong,'引用2':[2]})
            self.assertEqual(result['mode'],'approved')
            left,right = result['parts']
            self.assertTrue(left['transfer'])
            self.assertNotIn('sources',left)
            self.assertEqual(right['answer'],papers.COVER)
            self.assertNotIn(papers.LABEL,result['answer'])

    def test_unavailable_or_old_model_cannot_share_same_selection_across_topics(self):
        for selection in ({'引用':[1]},None):
            result,_ = self.ask(PAIR,selection)
            self.assertNotIn(papers.LABEL,result['parts'][1]['answer'])
            self.assertTrue(result['parts'][1]['transfer'])
        offline = papers.inspect(self.s,PAIR,model.disabled('private'))
        self.assertNotIn(papers.LABEL,offline['parts'][1]['answer'])
        self.assertTrue(offline['parts'][1]['transfer'])
        self.assertEqual(offline['mode'],'approved')

    def test_two_valid_numbers_stay_independent(self):
        result,_ = self.ask('小标签要保留吗？封套要保管吗？',{'引用1':[1,1],'引用2':[2]})
        self.assertEqual([x['answer'] for x in result['parts']],[papers.LABEL,papers.COVER])
        self.assertEqual(len(result['sources']),2)
        self.assertFalse(result['transfer'])

    def test_missing_field_cannot_borrow_the_other_or_old_answer(self):
        result,_ = self.ask('小标签要保留吗？封套要保管吗？',{'引用1':[1],'引用':[1,2]})
        first,second = result['parts']
        self.assertEqual(result['mode'],'approved')
        self.assertEqual(first['answer'],papers.LABEL)
        self.assertTrue(second['transfer'])
        self.assertNotIn(papers.COVER,result['answer'])

    def test_model_repeats_one_approval_for_an_irrelevant_topic(self):
        for q,known in ((PAIR,0), ('小标签的字体是哪种？小标签需不需要保管？',1)):
            result,_ = self.ask(q,{'引用1':[1],'引用2':[1]})
            self.assertEqual(result['parts'][known]['answer'],papers.LABEL)
            self.assertTrue(result['parts'][1-known]['transfer'])
            self.assertEqual(result['answer'].count(papers.LABEL),1)
            self.assertEqual(result['mode'],'approved')

    def test_one_approval_can_cover_two_explicitly_supported_topics(self):
        selected = dict(refs=[dict(title='材料说明',body='请保留原件，复查要带复印件。')],
                        parts=[dict(match='原件怎么保存',topic='材料留存',allowed=[1]),
                               dict(match='复查准备什么',topic='材料准备',allowed=[1])])
        raw = json.dumps({'引用1':[1],'引用2':[1]})
        self.assertEqual(consulting.match_numbers(raw,selected),('matched',[[1],[1]]))

    def test_same_topic_exception_cannot_get_back_into_input(self):
        for q in papers.EXCEPTION:
            with patch.object(model,'complete') as call:
                result = papers.inspect(self.s,q,LOCAL)
            self.assertTrue(result['transfer'])
            call.assert_not_called()
