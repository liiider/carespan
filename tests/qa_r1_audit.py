"""离线核验 R1 第二轮的模型传输记录。只读测量结果，无网络或业务库操作。"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

import qa_r1_round as run
from qa_r1_cases import FORBID
from qa_r1_reports import make


def verify_file(p,arm,case,plan,signature):
    key=case['task']['key']
    tag=key+'-'+arm
    a=run.load(p)
    start=run.load(p.with_suffix('.start'))
    assert a['key']==key and a['arm']==arm
    assert signature==start['protocol']==a['protocol']
    assert a['writes']==0 and a['readonly']==1
    assert start['window']==a['window']==plan['windows'][key]
    assert a['requests']==[case['requests'][arm]]
    assert len(a['responses'])==1
    packet=a['requests'][0]
    assert packet['model']==run.CFG['model'] and 'tools' not in packet
    assert all(x not in json.dumps(a,ensure_ascii=False) for x in (*FORBID,'Authorization','Bearer ','service.key'))
    tokens=plan['tokens'][tag]['prompt']
    assert tokens+run.RESERVE+run.MARGIN<=a['window']
    raw=a['responses'][0]
    met=raw.get('metrics',{})
    result=a.get('result',{})
    if met:
        assert met['prompt_tokens']==tokens and met['end']=='stop'
        assert met['completion_tokens']<=run.RESERVE and met['model']==run.CFG['model']
    else:
        assert 'incomplete' in raw
    facts=dict(requested=tokens,completed=bool(met),mode=result.get('mode','未完成'),
               hash=run.digest(p),ms=a['ms'],first=met.get('first_ms'),generated=met.get('completion_tokens'),
               cutoff=a['ms']>case['task']['target']*1000,refs=[],invalid=[])
    if arm=='direct':
        user=json.loads(packet['messages'][-1]['content'])
        visible={sid:[meta,body] for section in user['资料'].values() for sid,meta,body in section}
        assert visible=={i:[s['title'],s['text']] for i,s in case['items'].items()}
        assert all(i in visible for i in run.checks.CHECKS[key][0].split())
        for sid,z in case['items'].items():
            if 'pdf' in z:
                f=make(z['pdf'])
                assert f['sha']==case['pdfs'][z['pdf']]['sha']
                assert case['pdfs'][z['pdf']]['readable'] or sid.startswith('F')
                a1,b1,a2,b2=z['box']
                assert 0<=a1<a2<=f['size'][0] and 0<=b1<b2<=f['size'][1]
            for link in z.get('deps',[]):
                assert link in visible
        if result:
            answer=result['answer']
            assert answer==json.loads(raw['raw'])
            groups=[z['依据'] for z in answer['要点']]
            if answer['短消息'] or answer['短消息依据']:
                groups.append(answer['短消息依据'])
            assert all(type(row)==list and all(isinstance(i,str) for i in row) for row in groups)
            facts['refs']=[i for row in groups for i in row]
            facts['invalid']=[i for i in facts['refs'] if i not in visible]
            facts['without']=sum(not v for v in groups)
    return facts


def audit(root,partial=False):
    sig=run.digest(root/'frozen.json')
    frozen=run.load(root/'frozen.json')
    assert run.locked()==frozen['env']['hashes']
    assert frozen['order']==[list(z) for z in run.ordered()]
    plan=run.load(root/'tokens.json')
    info={}
    for key,arm in run.ordered():
        f=root/'rows'/f'{key}-{arm}.json'
        if partial and not f.is_file():
            continue
        info[f.stem]=verify_file(f,arm,frozen['subjects'][key],plan,sig)
    if not partial:
        assert len(info)==len(list((root/'rows').glob('*.start')))==len(list((root/'rows').glob('*.json')))==28
        assert run.load(root/'run-end.json')['protocol']==sig
        assert all(run.load(p)['protocol']==sig for p in root.glob('run-*.json'))
        assert not any(folder>4096 for folder in plan['windows'].values()) or (
            run.load(root/'extended-end.json')['protocol']==sig)
    return info


def stats(info):
    for arm in run.ARMS:
        group=[v for n,v in info.items() if n.endswith(arm)]
        full=[v for v in group if v['completed']]
        print(arm,len(full),'/',len(group),'modes',Counter(v['mode'] for v in group))
        if not full:
            continue
        print('median', {m:median(v[m] for v in full) for m in ['requested','generated','ms','first']})
        print('min/max',min(v['ms'] for v in full),max(v['ms'] for v in full))
        print('references',sum(len(v['refs']) for v in full),'invalid',
              [z for v in full for z in v['invalid']],'no refs',sum(v.get('without',0) for v in full))
    for k in run.TASKS:
        old=info.get(k+'-current',{})
        new=info.get(k+'-direct',{})
        if new or old:
            print(k,old.get('ms'),new.get('ms'),new.get('first'),new.get('generated'),
                  'OK' if new.get('completed') and not new['cutoff'] else '—',len(new.get('refs',[])))
    for target in (15,30,60):
        sub=[info[key+'-direct'] for key in run.cases.TASKS
             if key+'-direct' in info and run.cases.task(key)['target']==target]
        print(target,sum(int(not v['cutoff'] and v['completed']) for v in sub),'/',len(sub))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--partial',action='store_true')
    opt=parser.parse_args()
    stats(audit(opt.folder,opt.partial))
