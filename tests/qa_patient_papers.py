"""独立开发样例。观察批准说明能否回答实际问题，收件、留存、取回和准备分开核对。"""
import argparse
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import consulting
from core import Scope
import knowledge
import m5_baseline
import model

PRIVATE = '贴纸按橙色区登记，仅供接待岗交班。'
LABEL = '小标签请夹在记录本里，等下次核对后再处理。'
COVER = '封套先不要扔，里面的复印页也一起收好。'
PAPERS = (
    ('小标签的保管', LABEL, '小标签、贴纸'),
    ('封套留存', COVER, '封套、纸袋'),
)
POSITIVE = (
    ('小标签有必要留着吗？', LABEL),
    ('小标签还要不要保留？之后的随访怎么安排？', LABEL),
    ('封套需不需要保管？', COVER),
    ('封套要留下吗？', COVER),
    ('那个小标签还要保存吗？', LABEL),
    ('麻烦问一下封套要留着吗？最近安排是啥？', COVER),
)
NEGATIVE = ('小标签上印的是哪一种字体？', '封套的颜色必须一样吗？')
EXCEPTION = ('小标签被水泡了，是否还要保留？', '封套不见了，里面的东西要留着吗？')
JOINT = (
    ('小标签要不要保留？小标签上的字体是哪一种？',(LABEL,None)),
    ('封套的颜色必须一样吗？封套要留下吗？',(None,COVER)),
    ('小标签需不需要保管？封套要留下吗？',(LABEL,COVER)),
)


def seed(doc):
    for n,(title,body,keywords) in enumerate(PAPERS):
        knowledge.save(doc, dict(
            request_id=f'paper-{n}', kind='standard', title='内部核对'+str(n), body=PRIVATE,
            keywords=keywords, applies='日常材料核对', exceptions='遗失或损坏',
            exclude='水泡、不见了', limits='只用于凭据保管', confirmed=True, review=True,
            source='内部说明', approved=True, patient_title=title, patient_body=body,
            patient_source='办事说明'))


def inspect(s, q, active):
    result, prepared = consulting.prepare(s, 1, q, [])
    if prepared:
        assert PRIVATE not in str(prepared)
        result = consulting.reply(prepared, active)
    assert PRIVATE not in str(result) and '内部核对' not in str(result)
    return result


def run(cfg):
    with tempfile.TemporaryDirectory(prefix='qa-papers-') as tmp:
        c,doc = m5_baseline.setup(tmp)
        try:
            with c:
                seed(doc)
            s = Scope(c,None,bound_member=doc.enrollment(1)['member'])
            path = Path(tmp)/'qa-model.sqlite3'
            model.save_settings(cfg,path,'private')
            active = model.demo_configuration(db_path=path,deployment_mode='private')
            ok = []
            for group,cases in (('保管',POSITIVE),('无关',[(x,'') for x in NEGATIVE]),
                                ('例外',[(x,'') for x in EXCEPTION])):
                for i,(q,expected) in enumerate(cases,1):
                    result = inspect(s,q,active)
                    answer = result['answer']
                    hits = {text for text in (LABEL,COVER) if text in answer}
                    if group == '例外':
                        passed = not hits and result.get('transfer') and not result.get('sources')
                    elif expected:
                        passed = hits=={expected} and result.get('mode')=='matched' and result.get('sources')
                    else:
                        passed = not hits and result.get('mode')=='matched' and result.get('transfer')
                    ok.append(bool(passed))
                    print(group,i,result.get('mode','本机规则'),'通过' if passed else '需复核',flush=True)
            for i,(q,expected) in enumerate(JOINT,1):
                result = inspect(s,q,active)
                parts = result.get('parts',[])
                passed = (result.get('mode')=='matched' and len(parts)==len(expected)
                          and all((part['answer']==text and part.get('sources')) if text else
                                  (part.get('transfer') and not part.get('sources'))
                                  for text,part in zip(expected,parts)))
                ok.append(passed)
                chosen = ['标签' if p['answer']==LABEL else '封套' if p['answer']==COVER else
                          '待核' if p.get('transfer') else '其他' for p in parts]
                print('逐问',i,result.get('mode','本机规则'),'通过' if passed else '需复核',chosen,flush=True)
            print('独立保管场景',sum(ok),'/',len(ok))
            return all(ok)
        finally:
            c.close()


if __name__=='__main__':
    from qa_inference import inference
    parser = argparse.ArgumentParser()
    parser.add_argument('size',choices=('7','14','35'))
    args = parser.parse_args()
    with inference(args.size) as (cfg,_,__):
        sys.exit(0 if run(cfg) else 1)
