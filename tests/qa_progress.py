"""严格比较同一套题的两个轮次。默认单独核对 14B 的三种文件读取路径。"""
import argparse
import math
from statistics import median

import qa_exam
from qa_judge import Proof, TITLES, VARIANTS, count
from qa_scores import complete, label, strict, table


def retrieval(proof):
    rows = []
    details = {}
    for arm, title in [('old', 'M4.3 片段'), ('C', 'M5 目录与原文'), ('whole', '两份短原文')]:
        pairs = {}
        for key in proof.keys:
            if key.startswith('F'):
                pair = [proof.load('14', arm, key, variant) for variant in VARIANTS]
                if None in pair:
                    raise ValueError('文件对照未完成')
                pairs[key] = {v: proof.grade(item) for v, item in zip(VARIANTS, pair)}
        if len(pairs) != 10:
            raise ValueError('文件题数不符')
        details[title] = pairs
        answers = [x for pair in pairs.values() for x in pair.values()]
        finished = [x['ms'] for x in answers if x['inference']]
        def total(field):
            return sum(x[field] for x in answers)
        rows.append([title, strict(pairs.values(), 'location'), strict(pairs.values(), 'proof'),
                     *(count(p[v]['ok'] for p in pairs.values()) for v in VARIANTS),
                     strict(pairs.values()), count(c for x in answers for c in x['citations']),
                     total('tools'), f"{total('prompts')} / {total('completions')}",
                     f'{len(finished)}/20', f'{math.floor(median(finished)+.5)/1000:.3f}' if finished else '未取得'])
    return '\n\n'.join([
        '### 14B 文件取材对照 · '+proof.info['code'][:8],
        '定位、读全、两问均对按同题交集。来源、工具、实际返回的 Token 和完整流按两种问法合计。'
        '秒数仅统计模型流完整的离线处理时长中位数。旧片段的隔离检索、两份原文的预备时间另计，不能作整页延迟比较。',
        table(['方法', '定位', '读全', '主问答对', '改写答对', '两问均对', '来源核对', '工具次数',
               '输入 / 输出 Token', '完整流', '中位秒'], rows),
        table(['题号', *details], [[key, *[' / '.join(label(pairs[key][v]) for v in VARIANTS)
                                for pairs in details.values()]] for key in next(iter(details.values()))])])


CONDITIONS = ('exam', 'materials', 'limits', 'business_day', 'seed', 'context', 'temperature',
              'max_tokens', 'ids', 'snapshots')


def transition(before, after):
    if not (complete(before) and complete(after) and set(before) == set(after)):
        raise ValueError('题目、数量或问法不一致')
    def qualifies(pair):
        return all(pair[v]['ok'] for v in VARIANTS)
    return {k: (qualifies(before[k]), qualifies(after[k])) for k in before}


def compare(before, after, sizes):
    if any(before.info[k] != after.info[k] for k in CONDITIONS):
        raise ValueError('不能合并不同题集、资料、时钟、模型参数或业务对象')
    rows = []
    for size in sizes:
        left, right = before.result(size), after.result(size)
        changes = transition(left, right)
        for group, title in [*TITLES.items(), ('', '合计')]:
            selected = [v for k, v in changes.items() if k.startswith(group)]
            rows.append([size+'B', title, count(x for x, _ in selected), count(y for _, y in selected),
                         *(selected.count(item) for item in [(True, True), (False, True), (True, False),
                                                             (False, False)])])
    return '\n\n'.join(['### 同题前后变化 · '+before.info['code'][:8]+' → '+after.info['code'][:8],
        '每题只计一次。两种问法都满足才算通过。旧题已经用于定位问题，结果只能反映修复回归。',
        table(['配置', '类别', '前次', '本次', '保持通过', '新增通过', '退步', '均未通过'], rows)])


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name')
    p.add_argument('--before')
    p.add_argument('--sizes', nargs='+', choices=qa_exam.SIZES, default=qa_exam.SIZES)
    args = p.parse_args()
    current = Proof(qa_exam.folder(args.name))
    print(retrieval(current))
    if args.before:
        print()
        print(compare(Proof(qa_exam.folder(args.before)), current, args.sizes))
