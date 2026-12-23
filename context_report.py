import argparse
import json
import os
import re

from catalog import HERE, dump, read
from context_replay import STUDY
from context_experiment import GROUPS, LABELS, intervention, summarize as material_summary
from context_controls import passed, TARGETS
from context_score import METHODS, TOPICS, STAGES, check, origin, results

VIEW = HERE / 'review'


def summarize(data):
    return {'passed': sum(x['aligned'] for items in data.values() for x in items),
            'total': sum(len(items) for items in data.values()),
            'by_ref': {ref: sum(x['aligned'] for x in items) for ref, items in data.items()}}


def record(item):
    messages = item['request']['messages']
    context = json.loads(messages[-1]['content'])
    r = item['result']
    return {'answer': item['answer'], 'checks': item['checks'], 'context': context,
            'system': messages[0]['content'], 'selector': item.get('selection_request'),
            'history': messages[1:-1], 'selected': item.get('plan', {}).get('names', []),
            'steps': [x['name'] for x in r.get('tools', [])], 'anchors': r.get('locations'),
            'model': r['model'], 'ms': r.get('total_ms'), 'prompt': r.get('prompt_tokens')}


def full_reference(ref):
    original = origin(ref)
    if not all(check(ref, original['answer']).values()):
        raise ValueError('核对标准未能识别原答 ' + ref)
    data = dict(ref=ref, title=TOPICS[ref], question=original['question'], answer=original['answer'],
                note=METHODS[ref], tools=original.get('visible_tools', []))
    if ref.startswith('Q'):
        return data
    d = read(STUDY / 'source' / (ref + '-rea.json'))
    chat = [x for x in d['observed_requests'] if x['format'] == 'text/event-stream']
    types = original['stream'][0]['types']
    if len(data['tools']) != types.get('tool_start', 0) or types.get('tool_start', 0) != types.get('tool_end', 0):
        raise ValueError('工具数量不一致 ' + ref)
    data['network'] = dict(evidence=d['evidence_id'], post=chat, events=types,
                           sent=original['sent_utc'], window=d['window_utc'])
    return data


def experiments(label, source, new):
    data = read(STUDY / 'checks' / label / 'materials.json')
    if data['source'] != source:
        raise ValueError('实验与本轮问题来源不同')
    expected = {(ref, x['trial'], key) for ref in GROUPS for x in new[ref]
                for key in LABELS if key != 'full' or ref.startswith('D')}
    for x in data['records']:
        ref, trial, condition = x['ref'], x['trial'], x['condition']
        expected.remove((ref, trial, condition))
        if (x['request']['messages'] != intervention(new[ref][trial-1], condition) or
                x['checks'] != check(ref, x['answer']) or x['passed'] != all(x['checks'].values())):
            raise ValueError('材料或判据存在差异 ' + ref)
    if expected:
        raise ValueError('材料实验缺少轮次')
    return material_summary(data['records'])


def build(before, after, controls, materials):
    old = results(before)
    new = results(after)
    cases = []
    for ref in TOPICS:
        case = full_reference(ref)
        case.update(old=list(map(record, old[ref])), new=list(map(record, new[ref])))
        cases.append(case)
    observed = origin('D5')['stream'][0]
    matches = observed['plan_matches'][0]
    for match, stage in zip(matches, STAGES):
        if (match['stage'] != stage['position'] or not match['title'] or
                match['sections'] != [s['heading'] or '适用时机' for s in stage['sections'] if s['text']]):
            raise ValueError('方案对应关系变化，请人工复核')
    if len(matches) != len(STAGES):
        raise ValueError('阶段数量不一致')
    compare = read(STUDY / 'checks' / controls / 'controls.json')
    if [x['ref'] for x in compare] != list(TARGETS) or any(
            bool(passed(x['ref'], x['cases'])) != x['passed'] for x in compare):
        raise ValueError('反例不完整或与当前判据不一致')
    tests = [{'ref': x['ref'], 'goal': x['goal'], 'passed': x['passed'],
              'samples': [{'question': i['question'], 'answer': i.get('answer', i.get('error'))}
                          for i in x['cases']]} for x in compare]
    summary = {'before': summarize(old), 'after': summarize(new), 'labels': [before, after, controls],
               'sources': len(cases), 'rounds': len(new['Q1']), 'matched': sum(len(x['sections']) for x in matches),
               'extra': sum(x['passed'] for x in tests), 'controls': len(tests),
               'rea_windows': sum(bool(x.get('network', {}).get('post')) for x in cases)}
    stages = [{'number': m['stage'], 'name': t['title'], 'headings': m['sections']}
              for m, t in zip(matches, STAGES)]
    details = experiments(materials, after, new)
    summary['materials'] = [{k: v for k, v in row.items() if k != 'answers'} for row in details]
    summary['labels'].append(materials)
    payload = {'summary': summary, 'cases': cases, 'stages': stages, 'controls': tests, 'details': details}
    content = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    page = (VIEW / 'context.html').read_text(encoding='utf8')
    for key, extension in [('STYLE', 'css'), ('SCRIPT', 'js')]:
        page = page.replace('@@' + key + '@@', (VIEW / ('context.' + extension)).read_text(encoding='utf8'))
    page = page.replace('@@DATA@@', content)
    target = STUDY / '原版AI上下文对照.html'
    target.write_text(page, encoding='utf-8')
    target.chmod(0o600)
    dump(STUDY / '核对汇总.json', summary)
    print(target)
    print({k: v for k, v in summary.items() if k != 'materials'})


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument('--before', default='reference-local')
    cli.add_argument('--after', default='verified')
    cli.add_argument('--controls', default='controlsFinal')
    cli.add_argument('--materials', default='materialsFinal')
    args = cli.parse_args()
    if any(not re.fullmatch('[a-zA-Z0-9_-]+', x) for x in vars(args).values()):
        cli.error('请传入核对目录名称')
    build(args.before, args.after, args.controls, args.materials)
