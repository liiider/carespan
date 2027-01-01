"""离线从冻结请求、原稿和独立评阅生成 R1 五组对照页。无推理、无工作库访问。"""
import argparse
import json
import os
from pathlib import Path
import re
from statistics import median

import qa_r1_factors as trial
from qa_r1_factors import load, digest, SOURCE, SCENES, GROUPS
from qa_r1_review import document

TITLE = 'R1-六场景五组对照.html'
TEMPLATE = Path(__file__).with_name('qa_r1_factor_view.html')
# 按原稿字符位置标示显式编号。绝不从正文内容补推引用。
ID = re.compile(r'(?<![a-zA-Z0-9])(?:[A-Z][0-9]+(?:\.[0-9]+|N)?|Z)(?![a-zA-Z0-9])')


def pieces(text):
    spans = {m.span() for m in ID.finditer(text)}
    # 裸数字若位于明确的引用列表也原样保留，绝不猜测应补的前缀。
    for bracket in re.finditer(r'[\[【]([^\[\]\n】]+)[\]】]', text):
        part = bracket[1]
        if re.fullmatch(r'[0-9A-Z. ,、，;；]+', part):
            for n in re.finditer(r'(?<![.0-9A-Z])[0-9]+(?![.0-9A-Z])', part):
                spans.add((bracket.start(1) + n.start(), bracket.start(1) + n.end()))
    result, cursor = [], 0
    for start, end in sorted(spans):
        assert cursor <= start
        result.append([text[cursor:start], text[start:end]])
        cursor = end
    result.append([text[cursor:], ''])
    assert ''.join(a + b for a, b in result) == text
    return result


def listed(text):
    return [v for _, v in pieces(text) if v]


def explicit(group, raw):
    if group != 'A':
        return listed(raw)
    result = json.loads(raw)
    return [x for p in result['要点'] for x in p['依据']] + result['短消息依据']


def validate_notes(key, group, mark, have, items):
    assert type(mark['task']) is bool
    assert mark['proof'] is None if group == 'B' else type(mark['proof']) is bool
    assert not mark['warning'] or not mark['task']
    assert mark['checks'] and mark['note']
    for check in mark['checks']:
        assert check['why'] and set(check['ids']) <= set(items), (key, group, check)
        assert set(check['ids']) <= set(have), (key, group, check)


def previous(key):
    mark = load(SOURCE / 'review.json')['notes'][key]
    reviews = mark['points'] + ([mark['reply']] if mark['reply'] else [])
    return dict(task=mark['task'], proof=mark['proof'], note=mark['why'],
                warning=mark['caution'], checks=[
                    dict(ids=p['check'], why=p['note'], grade=p['grade']) for p in reviews])


def signature(folder):
    return dict(protocol=digest(folder / 'protocol.json'), results=digest(folder / 'end.json'))


def stats(cases, group):
    all_rows = [s['arms'][group] for s in cases.values()]
    rows = [r for r in all_rows if r['met']]
    def typical(metric):
        return median([r['met'][metric] for r in rows]) if rows else None
    return dict(n=len(rows), task=sum(r['review']['task'] for r in rows),
                proof=None if group == 'B' else sum(r['review']['proof'] for r in rows),
                joint=None if group == 'B' else sum(r['review']['proof'] and r['review']['task'] for r in rows),
                blocks=[r['key'] for r in rows if r['review']['warning']],
                first=typical('first_ms'), total=typical('total_ms'),
                prompt=typical('prompt_tokens'), output=typical('completion_tokens'),
                within=sum(r['met']['total_ms'] <= cases[r['key']]['task']['target'] * 1000 for r in rows),
                labels=sum(len(r['mentions']) for r in rows),
                missing=sum(len(r['invalid']) for r in rows))


def row_data(key, group, row, mark, folder, sub):
    request, = row['requests']
    call, = row['responses']
    met = call.get('metrics')
    raw = call.get('raw', call.get('incomplete', ''))
    ids = list(trial.triples(request))
    validate_notes(key, group, mark, ids, sub['items'])
    assert not mark['task'] or met
    refs = explicit(group, raw)
    if group == 'A':
        assert listed(raw) == refs
    invalid = [v for v in refs if v not in ids]
    assert not invalid or not mark['proof']
    path = (SOURCE / 'rows' / (key + '-direct.json') if group == 'A'
            else folder / 'rows' / (key + '-' + group + '.json'))
    return dict(key=key, group=group, ids=ids, met=met, time=row['ms'], request=request, raw=raw,
                error=row.get('error'), spans=pieces(raw), mentions=refs, invalid=invalid, hash=digest(path), review=mark)

def pairwise(cases, left, right):
    changes = []
    for sub in cases.values():
        x, y = [sub['arms'][c]['met'] for c in (left, right)]
        if x and y:
            changes.append({f: y[f] - x[f] for f in ('first_ms', 'total_ms', 'prompt_tokens', 'completion_tokens')})
    return dict(n=len(changes), faster=sum(x['total_ms'] < 0 for x in changes),
                median={k: median(d[k] for d in changes) for k in changes[0]} if changes else {})


def dataset(folder):
    rows = trial.audit(folder)
    spec = load(folder / 'protocol.json')
    source = load(SOURCE / 'frozen.json')
    review = load(folder / 'review.json')
    assert review['bind'] == signature(folder)
    assert set(review['notes']) == set(spec['schedule'])
    cases, docs = {}, {}
    for k in SCENES:
        sub = source['subjects'][k]
        for doc, meta in sub['pdfs'].items():
            if doc not in docs:
                docs[doc] = document(doc, meta)
            assert docs[doc]['sha'] == meta['sha']
        arms = {}
        for g in GROUPS:
            tag = k + '-' + g
            mark = previous(k) if g == 'A' else review['notes'][tag]
            arms[g] = row_data(k, g, rows[tag], mark, folder, sub)
        cases[k] = dict(arms=arms, task=sub['task'], items=sub['items'], expected=source['checks'][k][1],
                        anchors=source['checks'][k][0].split(), filter=spec['keep'][k][-1],
                        observation=review['findings'][k])
    summary = {arm: stats(cases, arm) for arm in GROUPS}
    pairs = {pair: pairwise(cases, *pair) for pair in ('AC', 'BC', 'CD', 'DE', 'AB')}
    log = [dict(**load(p), **load(p.with_suffix('.ready'))) for p in sorted(folder.glob('load-*.json'))]
    return dict(cases=cases, order=SCENES, summary=summary, pairs=pairs, docs=docs, rules=spec['protocol'],
                setup=spec['control'], baseline=spec['baseline'], revision=spec['revision'],
                orderRun=spec['schedule'], index=load(folder / 'tokens.json'), log=log,
                attempts=review['attempts'], summaryNote=review['summary'], bind=review['bind'],
                reviewHash=digest(folder / 'review.json'))


def assemble(folder):
    data = dataset(folder)
    js = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    for c in '<>&':
        js = js.replace(c, '\\u%04x' % ord(c))
    marker = '<!--FACTORS-->'
    assert not any(x in js for x in ('Authorization', 'Bearer ', '/Users/', 'service.key', '127.0.0.1'))
    template = TEMPLATE.read_text()
    assert template.count(marker) == 1
    return template.replace(marker, js)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('--dest', type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error('保持验证断言开启')
    os.umask(0o077)
    dest = args.dest or args.root / TITLE
    content = assemble(args.root)
    with dest.open('x', encoding='utf-8') as handle:
        handle.write(content)
    print(dest, digest(dest), dest.stat().st_size)
