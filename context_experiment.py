import argparse
import copy
import json
import os
import re
from statistics import median

import model
from catalog import dump, j, read
from context_replay import STUDY
from context_score import STAGES, check, results
from evidence import excerpts

GROUPS = {'P2': '当前阶段四栏', 'P5': '重问随访任务', 'D4': '跨阶段取材', 'D5': '省略序号追问'}
LABELS = {'removed': '去掉正文', 'scoped': '本地选段', 'full': '医生整版'}


def intervention(item, condition):
    messages = copy.deepcopy(item['request']['messages'])
    value = json.loads(messages[-1]['content'])
    context = value['当前资料']
    selected = context['参考摘录']
    if not selected or not isinstance(selected, list):
        raise ValueError(item['ref'] + ' 没有本地选段')
    if condition == 'removed':
        context['参考摘录'] = '未提供'
    elif condition == 'full':
        facts = context['系统记录']
        if item['actor'] != 'doctor' or facts['方案版本'] != 'v1':
            raise ValueError('整版组仅限本次 v1 医生读档对照')
        refs = [{'kind': 'stage', 'title': facts['当前项目'] + ' · ' + s['title'], 'version': 1,
                 'place': s['position'], 'body': s['body']} for s in STAGES]
        context['参考摘录'] = excerpts(refs, True)
    elif condition != 'scoped':
        raise ValueError(condition)
    messages[-1]['content'] = j(value)
    if condition == 'scoped' and messages != item['request']['messages']:
        raise ValueError('本地对照的生成输入改变')
    return messages


def summarize(records):
    rows = []
    for ref, topic in GROUPS.items():
        for key, label in LABELS.items():
            group = [x for x in records if x['ref'] == ref and x['condition'] == key]
            if group:
                rows.append({'ref': ref, 'topic': topic, 'condition': key, 'label': label,
                             'passed': sum(x['passed'] for x in group), 'n': len(group),
                             'tokens': median([x['metrics']['prompt_tokens'] for x in group]),
                             'answers': [x['answer'] for x in group]})
    return rows


def run(label, source):
    folder = STUDY / 'checks' / label
    folder.mkdir(mode=0o700)
    data = results(source)
    archive = folder / 'materials.json'
    cfg = model.configuration()
    rows = []
    for trial in range(len(data['D5'])):
        for ref in GROUPS:
            conditions = list(LABELS)[:2 if ref.startswith('P') else 3]
            pivot = trial % len(conditions)
            item = data[ref][trial]
            if item['request']['model'] != cfg['model']:
                raise ValueError('请先在同一模型上回放题目')
            for key in conditions[pivot:] + conditions[:pivot]:
                messages = intervention(item, key)
                answer, metrics = model.complete(messages, lambda token: None, cfg)
                checks = check(ref, answer)
                result = {'ref': ref, 'trial': trial+1, 'condition': key, 'answer': answer, 'metrics': metrics,
                          'checks': checks, 'passed': all(checks.values()), 'request': model.payload(cfg, messages)}
                rows.append(result)
                dump(archive, {'source': source, 'records': rows})
                print(trial+1, ref, key, metrics['prompt_tokens'], result['passed'], flush=True)
    report = summarize(read(archive)['records'])
    dump(folder / 'materials-summary.json', report)
    for row in report:
        print(row['ref'], row['label'], row['passed'], '/', row['n'], row['tokens'])


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument('--label', required=True)
    cli.add_argument('--source', required=True)
    args = cli.parse_args()
    if any(not re.fullmatch(r'[a-zA-Z0-9_-]+', v) for v in vars(args).values()):
        cli.error('请提供有效实验目录名称')
    run(args.label, args.source)
