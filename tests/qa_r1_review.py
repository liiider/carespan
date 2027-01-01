"""将已结束的一轮生成静态、离线、可复核的 HTML，不启动模型或写入业务数据。"""
import argparse
import base64
import json
import os
from pathlib import Path
from statistics import median

from qa_r1_audit import audit
from qa_r1_reports import make
from qa_r1_round import load,digest,TASKS
from qa_r1_cases import VARIANTS, TASKS as MAIN

VIEW='14B医生工作与证据核对.html'


def document(ref,meta):
    import fitz
    content=make(ref)
    assert content['sha']==meta['sha']
    with fitz.open(stream=content['pdf'],filetype='pdf') as pdf:
        px=pdf[0].get_pixmap(matrix=fitz.Matrix(2.2,2.2),alpha=False).tobytes('png')
    return dict(name=content['name'],size=content['size'],sha=content['sha'],
                page=base64.b64encode(px).decode(),pdf=base64.b64encode(content['pdf']).decode())


def validate_marks(a,report,items):
    fields=a.get('result',{}).get('answer',{})
    assert len(fields.get('要点',[]))==len(report['points'])
    assert bool(fields.get('短消息'))==bool(report.get('reply'))
    for p in report['points']+([report['reply']] if report.get('reply') else []):
        assert p['grade'] in ('ok','part','no')
        assert all(i in items for i in p['check'])
    if report['caution']:
        assert not (report['task'] and report['proof'])


def dataset(root,review_file):
    proof=audit(root)
    frozen=load(root/'frozen.json')
    review=load(review_file)
    sig=digest(root/'frozen.json')
    assert review['protocol']==sig and review['outputs']=={n:v['hash'] for n,v in proof.items()}
    assert set(review['notes'])==set(TASKS)
    cases={}
    docs={}
    for k in TASKS:
        item=frozen['subjects'][k]
        marks=review['notes'][k]
        row=dict(task=item['task'],items=item['items'],pdfs=item['pdfs'],review=marks,
                 expected=frozen['checks'][k][1],anchors=frozen['checks'][k][0].split())
        for fk,p in item['pdfs'].items():
            if fk not in docs:
                docs[fk]=document(fk,p)
            assert docs[fk]['sha']==p['sha']
        for arm in ('direct','current'):
            name=k+'-'+arm
            row[arm]=load(root/'rows'/(name+'.json'))
            row[arm]['facts']=proof[name]
        validate_marks(row['direct'],marks,item['items'])
        row['pair']=VARIANTS.get(k) or next((v for v,b in VARIANTS.items() if b==k),None)
        row['ok']=marks['task'] and marks['proof'] and not marks['caution'] and bool(row['direct'].get('result'))
        if k in VARIANTS:
            assert isinstance(marks['contrast'],bool)
        cases[k]=row
    score={f:sum(cases[k]['review'][f] for k in MAIN) for f in ('task','proof')}
    score.update(joint=sum(cases[k]['ok'] for k in MAIN),
                 pairs=sum(cases[k]['review']['contrast'] for k in VARIANTS),
                 blocks=[k for k in TASKS if cases[k]['review']['caution']])
    for arm in ('current','direct'):
        allrows=[cases[k][arm]['facts'] for k in TASKS]
        rows=[z for z in allrows if z['completed']]
        score[arm]=dict(n=len(rows),p50=median(z['ms'] for z in rows) if rows else None,
                        first=median(z['first'] for z in rows) if rows else None,
                        fallback=sum(z['mode']=='records' or '按记录整理' in z['mode'] for z in allrows),
                        refs=sum(len(z['refs']) for z in rows),
                        invalid=sum(len(z['invalid']) for z in rows))
    return dict(cases=cases,order=TASKS,variants=VARIANTS,changes=frozen['delta'],
                docs=docs,settings=frozen['control'],revision=frozen['env']['commit'],
                protocol=sig,score=score)


def build(root,review_file,dest):
    data=dataset(root,review_file)
    body=Path(__file__).with_name('qa_r1_view.html').read_text()
    assert body.count('<!--CARESPAN_DATA-->')==1
    bundle=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    bundle=bundle.replace('&',r'\u0026').replace('<',r'\u003c').replace('>',r'\u003e')
    result=body.replace('<!--CARESPAN_DATA-->',bundle)
    with dest.open('x',encoding='utf-8') as f:
        f.write(result)
    print(json.dumps(data['score'],ensure_ascii=False))
    print(dest,digest(dest),dest.stat().st_size)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--destination',type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    build(args.root,args.root/'review.json',args.destination or args.root/VIEW)
