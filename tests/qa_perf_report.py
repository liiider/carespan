"""从每次尝试重新计算 V42 表格。非完整矩阵、重复编号、模型流缺失或预热混入均不得放行。"""
import argparse
import json
from pathlib import Path
import sys

import qa_exam
import qa_latency
from qa_scores import table

NAMES={'consult':'短咨询','read':'长资料','draft':'待办'}
MODES={'consult':'matched','read':'助手整理','draft':'private'}


def validate(condition,run,stats,size,lanes):
    options=condition['options']
    if not (options['warmup'] and options['count']>=20 and options['count']%lanes==0
            and condition['slots']==options['lanes']==lanes and condition['context']==4096*lanes
            and options['tasks']==list(NAMES)
            and options['seconds']=={'consult':15,'read':90,'draft':75}):
        raise ValueError('运行条件与 V42 正式计时不符')
    total=options['count']
    expect={(task,i,k) for task in NAMES for i in range(-1,total//lanes) for k in range(lanes)}
    if (len(run)!=len(expect) or set((r['task'],r['index'],r['lane']) for r in run)!=expect or
            len({r['id'] for r in run})!=len(run)):
        raise ValueError('尝试或预热缺失、重复')
    for r in run:
        if r['lanes']!=lanes or r['size']!=size:
            raise ValueError('不能混入其他档位')
        if r['success'] and not (r['painted'] and r['status']==200 and not r['issue']
                and r['mode']==MODES[r['task']] and 0<r['elapsed']<=options['seconds'][r['task']]*1000
                and r['events'] and all(x.get('end')=='stop' and x.get('total_ms',0)<=r['elapsed']+2
                                          for x in r['events'])):
            raise ValueError('成功样本缺少完整推理、页面完成或预算依据')
    recomputed=[]
    for task in NAMES:
        group=[r for r in run if r['index']>=0 and r['task']==task]
        datum=qa_latency.summarize(group)
        for step in range(total//lanes):
            current=[r for r in group if r['index']==step]
            if max(x['started'] for x in current)>=min(x['started']+x['elapsed'] for x in current):
                raise ValueError('同轮页面请求未并发')
        recomputed.append(datum)
    if stats!=recomputed:
        raise ValueError('统计结果与原始尝试不符')
    return recomputed


def data(root,size,lanes):
    folder=Path(root)/f'{size}-{lanes}'
    def load(key):
        return json.loads((folder/(key+'.json')).read_text())
    config,rows,stats=map(load,['conditions','attempts','stats'])
    return config,validate(config,rows,stats,size,lanes)


def pair(record,key,scale=1):
    p50,p95,observed=record[key]
    if not observed:
        return '未取得'
    def show(v):
        return str(v) if scale==1 else f'{v/scale:.3f}'
    return f'{show(p50)} / {show(p95)}'+(f'（{observed}次）' if observed!=record['n'] else '')


def summary(root,sizes,counts=(1,3)):
    cold=[]
    speeds=[]
    volume=[]
    fails=[]
    code=set()
    setup=None
    for size in sizes:
        for lanes in counts:
            config,results=data(root,size,lanes)
            code.add(config['runtime'])
            common={k:v for k,v in config['options'].items() if k!='lanes'}
            if setup is None:
                setup=common
            elif common!=setup:
                raise ValueError('不同并发的材料或问题设置不一致')
            if len(code)>1:
                raise ValueError('请分别报告不同版本的测试')
            rss=max(x['peak_rss'] for x in results)
            physical=max(x['peak_physical'] for x in results)
            mem=lambda n:f'{n/(1024**3):.3f}' if n else '未测'
            cold.append([size+'B',lanes,config['code'][:8],config['context'],f"{config['cold_ms']/1000:.3f}",
                       mem(rss),mem(physical),'通过' if all(r['meets'] for r in results) else '未达到'])
            for r in results:
                identity=[size+'B',lanes,NAMES[r['task']]]
                speeds.append(identity+[f"{r['success']}/{r['n']}",f"{100*r['success']/r['n']:.1f}%",
                         *(pair(r,k,1000) for k in ('first_ms','total_ms','elapsed')),
                         r['per_minute'],'通过' if r['meets'] else '未达到'])
                volume.append(identity+[*(pair(r,k) for k in ('prompt_tokens','completion_tokens','tools','round_count')),
                                       mem(r['peak_rss']),mem(r['peak_physical'])])
                if r['failures']:
                    fails.append(identity+[r['n']-r['success'],
                                 '、'.join(f'{reason} {n}' for reason,n in sorted(r['failures'].items()))])
    return '\n\n'.join([
        '### 本地载入与峰值',
        table(['模型','并发','代码','总上下文','冷启动秒','驻留 GiB','物理占用 GiB','全部任务'],cold),
        '### 提交至页面可核对',
        '时长单位为秒，每格为 P50 / P95。观测数少于总尝试数时附实际次数。所有超时和失败保留在达标率分母。',
        table(['模型','并发','任务','达标 / 尝试','比例','模型首字','模型完整流','页面完整结果','成功次/分','结论'],speeds),
        '### 输入量、工具与分任务峰值',
        '输入、输出为一次请求的 Token，工具为服务端记录的次数，轮为实际占用取材预算的轮次。上述四项均列 P50 / P95。',
        table(['模型','并发','任务','输入','输出','工具','轮','驻留 GiB','物理占用 GiB'],volume),
        '### 未达标逐格归因',
        table(['模型','并发','任务','未达标','原因与次数'],fails) if fails else '上述各格均无失败、超时或降级。'])+'\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('--sizes',nargs='+',choices=qa_exam.SIZES,default=qa_exam.SIZES)
    parser.add_argument('--lanes',nargs='+',type=int,choices=(1,3),default=(1,3))
    args=parser.parse_args()
    sys.stdout.write(summary(qa_exam.folder(args.name),args.sizes,args.lanes))
