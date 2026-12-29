"""医生查阅时按语义标出正文，同时保留标题以外的例外。"""
import json
import unittest
from unittest.mock import patch

import grounding
import model

BOOK='借阅凭证管理'
SOURCES=[{'来源':BOOK+' v2 · 登记','正文':'## 记录位置\n\n先按凭据上的流水记入交接簿。'},
         {'来源':BOOK+' v2 · 扫码','正文':'## 清晰度核验\n\n标记辨认不清，先请经手人核对。\n若印章破损则停止登记。'}]
Q='按《'+BOOK+'》，看着糊的时候怎么办？'
CFG=dict(provider='local',deployment_mode='private',model='qa')


class Relevant(unittest.TestCase):
    def test_heading_cannot_be_marked_as_clinical_evidence(self):
        self.assertEqual([x['quote'] for x in grounding.sentences(SOURCES)],
                         ['先按凭据上的流水记入交接簿。','标记辨认不清，先请经手人核对。','若印章破损则停止登记。'])
        with patch.object(model,'complete',return_value=('{"重点":[2]}',dict(end='stop'))) as api:
            selected,_,reason=grounding.focus(Q,SOURCES,CFG)
        prompt=json.loads(api.call_args.args[0][-1]['content'])
        self.assertIn('清晰度核验',str(prompt))
        self.assertIn('看着糊',prompt['提问'])
        self.assertNotIn(BOOK,prompt['提问'])
        self.assertEqual(reason,'')
        self.assertEqual(selected,[dict(source=1,quote='标记辨认不清，先请经手人核对。')])
        self.assertIn('_format',api.call_args.kwargs['cfg'])
        self.assertNotIn('_format',CFG)
        blocks=grounding.excerpts(SOURCES,selected,Q)
        self.assertIn('印章破损',blocks[0])
        self.assertIn('记入交接簿',blocks[1])

    def test_do_not_remove_terms_that_are_not_the_source_name(self):
        with patch.object(model,'complete',return_value=('{"重点":[]}',{})) as api:
            marked,_,reason=grounding.focus('在《'+BOOK+'》中提到《文件B》吗？',SOURCES,CFG)
        self.assertIn('《文件B》',json.loads(api.call_args.args[0][-1]['content'])['提问'])
        self.assertFalse(marked)
        self.assertTrue(reason)

    def test_empty_body_and_bad_indexes_never_generate_a_quote(self):
        with patch.object(model,'complete',side_effect=AssertionError('只有题名不能用于生成')):
            result,_,gap=grounding.focus(Q,[dict(来源=BOOK,正文='# 没有正文')],CFG)
        self.assertFalse(result)
        self.assertTrue(gap)
        for answer in ('{"重点":[true]}','{"重点":[4]}','{"重点":[1],"回执":222}'):
            with patch.object(model,'complete',return_value=(answer,{})):
                self.assertFalse(grounding.focus(Q,SOURCES,CFG)[0])
