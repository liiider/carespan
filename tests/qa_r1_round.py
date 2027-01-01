"""R1 第二轮，只运行隔离的本地 14B 单次对照，原始证据保存在未跟踪的 qa- 目录。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
import time
from unittest.mock import patch

import qa_r01 as legacy
import budgets
import core
import draft_context
import evidence
import gateway
import model
from catalog import j
from qa_exam import save
from qa_inference import inference,pressure,swap_mib
import qa_r1_cases as cases
import qa_r1_checks as checks
import qa_r1_packet as packet
import qa_weights

ROOT=legacy.ROOT
CFG=legacy.OPTIONS
RESERVE=768
MARGIN=64
TASKS=[*cases.TASKS,*cases.VARIANTS]
ARMS=('current','direct')
PLAN='docs/M5-R1医生工作与证据核对.md'


def ordered():
    for index,key in enumerate(TASKS):
        for arm in (ARMS if not index%2 else ARMS[::-1]):
            yield key,arm


def load(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def locked():
    names=['qa_r1_round','qa_r1_checks','qa_r1_cases','qa_r1_packet','qa_r1_reports',
           'qa_r01','qa_r01_cases','qa_inference','qa_weights','qa_exam']
    paths=list(ROOT.glob('*.py'))+list(ROOT.glob('*.sql'))+[ROOT/'tests'/(s+'.py') for s in names]+[ROOT/PLAN]
    return {str(f.relative_to(ROOT)):digest(f) for f in sorted(paths)}


def current(doc,eid,tid,t,cfg):
    if t['kind']=='回复':
        view=draft_context.collect(doc,eid,tid,t['question'])
        ans=draft_context.generate(doc,eid,view,cfg)
        return {k:ans[k] for k in ('reply','plan','summary','mode','metrics') if k in ans}
    prompt,_=evidence.prepare(doc,eid,t['question'])
    body,m=gateway.answer(prompt,lambda _:None,cfg,allow_records=True)
    return dict(answer=body,mode=m.get('boundary','个案回答'),metrics=m)


def preview(doc,eid,tid,t):
    # 只截取待发消息，不开启服务、不产生模拟答案。
    class Ready(Exception):
        pass
    def capture(messages,emit,*args,**kwargs):
        raise Ready(model.payload(kwargs['cfg'],messages))
    with patch.object(model,'complete',capture):
        try:
            current(doc,eid,tid,t,CFG)
        except Ready as done:
            return done.args[0]
    raise AssertionError('本批预检应找到一个待发请求')


def snapshot(t,tmp):
    with cases.example(t,tmp) as (d,e,n):
        items,pdfs,msgs,schema=packet.direct(d,e,n,t)
        requests=dict(current=preview(d,e,n,t),direct=packet.request(msgs,schema,CFG))
        for wire in requests.values():
            legacy.verify(wire)
            assert all(a not in j(wire) for a in cases.FORBID)
        assert set(checks.CHECKS[t['key']][0].split())<=items.keys()
        assert all(row['text'] in str(json.loads(msgs[-1]['content'])) or
                   j(row['text']) in msgs[-1]['content'] for row in items.values())
        assert 1000<=len(cases.preferences(t))<=3000
        return dict(task=t,items=items,pdfs=pdfs,requests=requests)


def differences(items,other):
    return sorted(k for k in set(items)|set(other) if items.get(k)!=other.get(k))


def projections():
    with tempfile.TemporaryDirectory(prefix='qa-r1-check-') as tmp:
        out={k:snapshot(cases.task(k),tmp) for k in TASKS}
    changes={}
    for key,base in cases.VARIANTS.items():
        a,b=out[base],out[key]
        assert a['task']['question']==b['task']['question']
        changes[key]=differences(a['items'],b['items'])
    assert changes=={'A':['F3','R3','R3.1','R3.2','R3N','Z'],
                     'B':['F1','R1','R1.1','R1.2','R1.3','R1N'],
                     'C':['M8','X1'],'D':['K4']},changes
    assert out['07']['pdfs']['A1']['sha']==out['B']['pdfs']['A1']['sha']
    for arm in ARMS:
        text=j(out['B']['requests'][arm])
        assert all(x not in text for x in ('未见溶血','6.8','6.2','尿酮体'))
        assert '6.9' not in j(out['C']['requests'][arm])
    return out,changes


def freeze(folder):
    import fitz, reportlab
    subjects,delta=projections()
    assets={}
    for choice in ['server','14']:
        for url,name,sha in qa_weights.sources(choice):
            qa_weights.fetch(url,name,sha,False)
            assets[name]=sha
    folder.mkdir(mode=0o700,parents=True)
    (folder/'rows').mkdir(mode=0o700)
    env=dict(commit=legacy.git('rev-parse','HEAD'),tree=legacy.git('-c','core.quotePath=false','status','--porcelain'),
             python=platform.python_version(),system=platform.platform(),reportlab=reportlab.Version,fitz=fitz.VersionBind,
             hashes=locked(),weights=assets,server=digest(qa_weights.ROOT/'llama-b13368/llama-server'))
    control=dict(**CFG,window=4096,conditional=8192,seed=45,slots=1,reserve=RESERVE,margin=MARGIN,
                 max_calls=1,tool_calls=0,draft_timeout=75,read_timeout=90)
    save(folder/'frozen.json',dict(env=env,control=control,subjects=subjects,delta=delta,
         checks=checks.CHECKS,criteria=checks.CRITERIA,order=list(ordered())))
    print('冻结完成',digest(folder/'frozen.json'),delta,flush=True)


def token_plan(cfg,subjects):
    tokens={}
    for key,arm in ordered():
        spec=subjects[key]['requests'][arm]
        tokens[key+'-'+arm]=legacy.token_counts(cfg,spec)
    large={cases.VARIANTS.get(key,key) for key,arm in ordered()
           if tokens[key+'-'+arm]['prompt']+RESERVE+MARGIN>4096}
    windows={k:8192 if cases.VARIANTS.get(k,k) in large else 4096 for k in TASKS}
    return dict(tokens=tokens,windows=windows)


def infer_once(doc,eid,tid,t,arm,cfg):
    cap=budgets.DRAFT if t['kind']=='回复' else budgets.READ
    @budgets.timed(cap)
    def generate():
        if arm=='current':
            return current(doc,eid,tid,t,cfg)
        _,_,msgs,schema=packet.direct(doc,eid,tid,t)
        raw,metrics=model.complete(msgs,lambda _:None,cfg=model.structured(cfg,'doctor_review',schema),
                                   timeout=cap.seconds)
        data=json.loads(raw)
        assert set(data)=={'要点','短消息','短消息依据'}
        return dict(mode='一次生成',answer=data,metrics=metrics)
    return generate()

def run(folder,stage):
    spec_path=folder/'frozen.json'
    spec=load(spec_path)
    signature=digest(spec_path)
    assert spec['env']['hashes']==locked() and spec['env']['commit']==legacy.git('rev-parse','HEAD')
    assert spec['env']['server']==digest(qa_weights.ROOT/'llama-b13368/llama-server')
    subjects,delta=projections()
    assert subjects==spec['subjects'] and delta==spec['delta']
    index=folder/'tokens.json'
    window=4096 if stage=='run' else 8192
    rows=folder/'rows'
    if window>4096:
        assert (folder/'run-end.json').exists() and window in load(index)['windows'].values()
    done=lambda key,arm:(rows/(key+'-'+arm+'.start')).exists()
    if index.exists() and not any(load(index)['windows'][k]==window and not done(k,a) for k,a in ordered()):
        raise RuntimeError('本阶段无未开始的任务')
    log=folder/(stage+'-'+str(time.time_ns())+'.json')
    save(log,dict(stage=stage,window=window,protocol=signature,free=pressure(),swap=swap_mib()))
    with tempfile.TemporaryDirectory(prefix='qa-r1-new-') as tmp, inference(
            '14',slots=1,context=window) as (settings,service,cold):
        path=Path(tmp)/'qa-only.sqlite3'
        model.save_settings(settings,path,'private')
        cfg=model.demo_configuration(db_path=path,deployment_mode='private')
        assert all(cfg[k]==v for k,v in CFG.items())
        save(log.with_suffix('.ready'),dict(cold_ms=cold,free=pressure(),swap=swap_mib()))
        plan=token_plan(settings,subjects)
        if not index.exists():
            save(index,plan)
        assert plan==load(index)
        print('窗口',plan['windows'],'输入范围',min(t['prompt'] for t in plan['tokens'].values()),
              max(t['prompt'] for t in plan['tokens'].values()),flush=True)
        for key,arm in ordered():
            if plan['windows'][key]!=window or done(key,arm):
                continue
            service.ensure_running()
            name=key+'-'+arm
            sub=subjects[key]
            t=sub['task']
            tokens=plan['tokens'][name]['prompt']
            with cases.example(t,tmp) as (doc,eid,tid):
                before=doc.db.total_changes
                save(rows/(name+'.start'),dict(protocol=signature,window=window,started=time.time()))
                row=dict(key=key,arm=arm,window=window,protocol=signature)
                start=time.monotonic()
                with legacy.observe(cfg,row,sub['requests'][arm]):
                    if tokens+RESERVE+MARGIN>window:
                        row['error']='输入超出预算'
                    else:
                        try:
                            row['result']=infer_once(doc,eid,tid,t,arm,cfg)
                        except (core.Fault,TimeoutError,ValueError,OSError) as exc:
                            row['error']=str(exc)[:220]
                row['ms']=round((time.monotonic()-start)*1000)
                row['writes']=doc.db.total_changes-before
                row['readonly']=doc.db.execute('PRAGMA query_only').fetchone()[0]
                save(rows/(name+'.json'),row)
                met=(row['responses'] or [{}])[0].get('metrics',{})
                print(name,tokens,met.get('completion_tokens'),row['ms'],row.get('result',{}).get('mode'),
                      row.get('error',''),flush=True)
                assert len(row['requests'])<=1 and len(row['responses'])<=1
                assert not row['writes'] and row['readonly']==1
                if met:
                    assert met['prompt_tokens']==tokens and met['model']==CFG['model']
                service.ensure_running()
    save(folder/(stage+'-end.json'),dict(protocol=signature,free=pressure(),swap=swap_mib()))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('stage',choices=['freeze','run','extended'])
    args=parser.parse_args()
    if not __debug__ or not re.fullmatch(r'qa-r1work-[a-z0-9-]{1,45}',args.name):
        parser.error('请给本轮使用独立 qa-r1work- 名称，保持断言开启')
    os.umask(0o077)
    folder=ROOT/'.carespan/m5'/args.name
    if folder.is_symlink():
        raise ValueError('不接受链接目录')
    if args.stage=='freeze':
        freeze(folder)
    else:
        run(folder,args.stage)
