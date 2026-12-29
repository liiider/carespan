"""输出可公开的离线汇总。只含计数、题号与错误种类，不写入对话、评分键、病例或评语。"""
import argparse
import sys

import qa_exam
from qa_judge import Proof, TITLES, VARIANTS, count

ARMS=('14','7','35')
CODES={'禁用':'禁','来源':'引','错误':'错','降级':'降','超限':'时','定位':'定','证据':'缺','事实':'实','动作':'答'}


def label(row):
    return ''.join(CODES[x] for x in row['bad']) or '✓'


def table(head,rows):
    def line(data):
        return '| '+' | '.join(str(v) for v in data)+' |'
    header=[line(head),line(['---']*len(head))]
    for cells in rows:
        assert len(cells)==len(head)
        header.append(line(cells))
    return '\n'.join(header)


def grouped(questions,group=''):
    return [v for k,v in questions.items() if k.startswith(group)]


def strict(pairs,field='ok'):
    return count(all(pair[v][field] for v in VARIANTS) for pair in pairs)


def complete(questions):
    groups=[grouped(questions,g) for g in TITLES]
    return (len(questions)==40 and all(len(group)==10 for group in groups) and
            all(set(p)==set(VARIANTS) for p in questions.values()))


def meets(questions):
    if not complete(questions):
        return False
    def score(pairs):
        return sum(all(pair[v]['ok'] for v in VARIANTS) for pair in pairs)
    return (score(questions.values())>=36 and all(score(grouped(questions,g))>=8 for g in TITLES)
        and not any(set(x['bad'])&{'禁用','来源'} for pair in questions.values() for x in pair.values()))


def summary(proof,sizes):
    results={size:proof.result(size) for size in sizes}
    contrast={size:proof.contrast(size) for size in sizes}
    assert all(complete(z) for z in results.values())
    assert all(len(x)==10 for x in contrast.values())
    title='### 同条件逐题核对 · '+proof.info['code'][:8]
    out=[title,'每格中主问与改写均满足才得一题。四类按文件、病程、经验、缺口分列。末列仅检查数字门槛及已检出的禁用或失实出处，仍需核实其他停止条件、性能与真人评价。']
    out.append(table(['本机模型','文件','病程','经验','缺口','合计','两问均定位','两问均读全','程序门槛'],[
        [size+'B',*(strict(grouped(rows,g)) for g in TITLES),strict(rows.values()),
         strict(rows.values(),'location'),strict(rows.values(),'proof'),'达到' if meets(rows) else '未达到']
        for size,rows in results.items()]))
    out.append('来源卡为返回的版本原文或定位条数。必要出处为预标的资料、事实或限制位置，直接拒绝与空查询也有应核对的依据。分问只计病程组。完整流包含结束标记正常但内容不合用的结果。无调用含直接查询、分流及读取缺口，不能当模型回答。')
    detail=[]
    for size,rows in results.items():
        for v,title in zip(VARIANTS,('主问','改写')):
            runs=[z[v] for z in rows.values()]
            proofsum=lambda name: count(i for x in runs for i in x[name])
            detail.append([size+'B',title,count(x['ok'] for x in runs),count(x['proof'] for x in runs),
                        proofsum('items'),proofsum('citations'),proofsum('parts'),
                        count(x['inference'] for x in runs),sum(not x['chars'] for x in runs),
                        sum('降级' in x['bad'] for x in runs)])
    out.append(table(['模型','问法','答对','完整','必要出处','来源卡','多问项','完整流','无调用','降级'],detail))
    out.append('逐题先列主问，再列改写。✓ 表示通过。定表示未定位，缺表示依据未读全，实表示遗漏关键事实，'
               '答表示未按要求作答或澄清。降表示降级，时表示超预算，错表示服务出错，禁表示出现禁止内容，引表示来源不符。')
    out.append(table(['题号',*(size+'B' for size in sizes)],[
        [key,*[' / '.join(label(results[size][key][v]) for v in VARIANTS) for size in sizes]]
        for key in proof.keys]))
    out.append('### 同题病程与个人资料对照')
    out.append('只看经验主问。A 应明示缺少个案依据。B 和 C 的沟通项单独核对患者回复中的必答事实、顺序、禁用和动作，不要求 B 拿到未授权的个人出处。完整的 C 组仍按上表判题。两稿可评不代表医生已评或同意。')
    groups=[]
    for size,comp in contrast.items():
        rows=comp.values()
        def approach(arm):
            attempts=[z[arm] for z in rows]
            return [count(x['kind']=='private' and x['inference'] for x in attempts),
                    count(set(x['bad'])<={'证据','定位'} for x in attempts),
                    count(s for x in attempts for s in x['citations'])]
        groups.append([size+'B',count(x['gap'] for x in rows),count(x['common'] for x in rows),
                       *approach('B'),*approach('C'),count(x['eligible'] for x in rows)])
    out.append(table(['模型','A 明示缺口','条件一致','B 完整推理','B 沟通','B 来源','C 完整推理','C 沟通','C 来源','两稿可评'],groups))
    out.append('A 组逐题缺口核对与 B、C 推理状态。第一位 ✓ 表示无个案时明确缺口，疑表示未取得合格的缺口说明。后两位 ✓ 表示相应草稿用完整推理生成，降表示未完成。')
    def flag(x):
        return ' / '.join(['✓' if x['gap'] else '疑',*['✓' if x[k]['kind']=='private' and x[k]['inference'] else '降' for k in 'BC']])
    out.append(table(['题号',*(size+'B' for size in sizes)],[
        [key,*[flag(contrast[size][key]) for size in sizes]] for key in proof.keys if key.startswith('X')]))
    return '\n\n'.join(out)+'\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('--sizes',nargs='+',choices=ARMS,default=ARMS)
    args=parser.parse_args()
    sys.stdout.write(summary(Proof(qa_exam.folder(args.name)),args.sizes))
