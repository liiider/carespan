"""同一待办核对历史回复与当前取材。只使用临时库、虚构病例和自编原文。"""
from catalog import j
from test_drafts import DraftCase
from test_files import file_data
from test_knowledge import note
from test_wiki import ADDED, ASK, CHANGED, NEW, OLD, ORIGINAL, TOPIC, VISIBLE


class Replies(DraftCase):
    def test_reply_remains_traceable_with_original_when_source_replaced(self):
        ref = self.doctor('asset-upload',file_data('复查凭据.md',OLD))['ref']
        rule = self.doctor('knowledge-save',note(
            body=ORIGINAL, title=TOPIC, keywords='专科回单、门诊章', source='收件说明',
            origin=dict(ref=ref,page=1,version=1),approved=True,patient_title='回单提示',
            patient_body=VISIBLE, patient_source='门诊须知'))
        self.consult('handoff',question=ASK,confirmed=True)
        before = self.generate(question='对照《复查凭据》核对专科回单')
        self.assertEqual(before['knowledge'][0]['body'],ORIGINAL)
        self.assertIn(VISIBLE,before['reply'])
        self.act_on(before,'reply',visible_to_patient=True)
        self.doctor('asset-upload',file_data('复查凭据.md',NEW,replace=ref,head=1))
        current = self.doctor('case-brief?eid=1&todo=1')
        self.assertFalse(current['knowledge'])
        self.assertNotIn(VISIBLE,j(self.consult('chat',content=ASK)))
        items = self.doctor('wiki?ref='+ref)['changes']
        self.assertEqual({x['kind'] for x in items},{'冲突','新增','重复'})
        def choose(row,action,**edits):
            return self.doctor('wiki-review',dict(id=row['id'],revision=row['revision'],confirmed=True,
                         request_id=action+'-item',action=action,**edits))
        choose(next(x for x in items if x['body']==CHANGED),'reject')
        accepted = choose(next(x for x in items if x['body']==ADDED),'adopt',
                          fields={'keywords':'专科回单','title':'门诊附表'})
        self.assertEqual(self.doctor('case-brief?eid=1&todo=1')['knowledge'][0]['body'],ADDED)
        self.assertNotIn(ADDED,j(self.consult('chat',content=ASK)))
        choose(accepted,'disable')
        self.assertFalse(self.doctor('case-brief?eid=1&todo=1')['knowledge'])
        historic = self.doctor(f"draft-detail?eid=1&id={before['id']}")
        self.assertTrue(historic['stale'])
        for key in ('reply','knowledge','sources','facts','reading'):
            self.assertEqual(historic[key],before[key])
        citation = historic['knowledge'][0]
        self.assertEqual((citation['ref'],citation['version']),(str(rule['id']),1))
        old = self.doctor(f'asset?ref={ref}&version=1&page=1')
        self.assertEqual(old['page']['body'],OLD)
        self.assertTrue(historic['uses'][0]['visible'])
        self.assertIn(VISIBLE,j(self.session(self.cookie)['replies']))
        self.assertNotIn(CHANGED,j(self.session(self.cookie)))
