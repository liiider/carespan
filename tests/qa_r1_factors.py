"""R1 六场景 A–E 离线对照。重用冻结的 A 原稿，不读工作库，不经过任何写入接口。"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

import qa_r01 as legacy  # 将项目根目录加入模块搜索路径
import budgets
import core
import model
import model_store
from catalog import j
from qa_exam import save
from qa_inference import inference, pressure, swap_mib
import qa_r1_round as old

import qa_weights

BASE = old.ROOT / '.carespan/m5'
SOURCE = BASE / 'qa-r1work-7ddbd86-01'
ORIGINAL = 'aa85642023f1f611b121afb25facbcb3aa089a673497ebe5bd386bc2a2c3aeca'
SCENES = ('01', '03', '04', '05', '08', '10')
GROUPS = 'ABCDE'
# 每个病例的四个位置各取 B–E 一次。各组在每段都有出现，首尾逆序配平。
SEQUENCES = ('BCED', 'CDBE', 'DECB', 'EBDC', 'BEDC', 'CDEB')
FIRST = '直接用自然的简体中文完成医生本次要求，不输出 JSON。按本次问题取舍，不展开无关病史。没有充分资料时说明仍需核对的事项。'
AUDIENCE = {
    '回复': '先给医生简短核对要点，再另起一段写“患者消息”及可供审阅的回复。按医生习惯写，简短、自然，不重复索取已有资料，不泄露内部说明、未核实数值或编号，不承诺执行。',
    '查阅': '只给医生一份直接、简明的回答，不拟患者消息。',
    '记录': '只给医生可以直接采用的内部随访记录正文，不拟患者消息。',
}
CITE = ('在医生可见的文字中，给关键事实和判断就近附上资料编号，写成 [编号] 或 [编号,编号]。'
        '比较列出两端，原件结果引到具体行。若有患者消息，另起一行写“医生核对”并列出其依据编号，患者正文不含编号。')
# 仅为本次虚构题预选要读的原文，不给模型看筛选理由或预标答案。
KEEP = {
    '01': ('1345', False, False, '保留收件、表达习惯和完整病程，省去两份原表和差值。'),
    '03': ('13468', False, False, '保留用药分工、表达与记录要求，省去自测差值。'),
    '04': ('13457', False, False, '保留安排、收件和表达要求，省去既往小结正文。'),
    '05': ('1358', True, False, '保留回顾与归档说明，保留门诊记录原文。'),
    '08': ('1356', True, True, '保留报告核对说明、两张表和同单位差值。'),
    '10': ('1368', False, False, '保留记录要求、口述和完整病程，省去自测差值。'),
}
RULES = {
    '样本': '原六题 A 保留上一轮直接输入、实测与判定。B–E 各一次，禁止补抽、按输出调参或另选模型。所有材料为虚构。',
    '比较': 'B→C 只增加简短引用要求。C→D 只调整同一批资料的层次和顺序。D→E 在 D 原位置仅删事先指定的原文，不改保留项和任务。A 与 C 比较整套输出约定。A 与 B 同时改变格式和引用要求。',
    '工作': '沿用上轮逐题要求。完成工作且不用补写关键事实、纠错或重写正文，可仅改措辞。内审只评价技术可用性。无完整输出不通过。',
    '阻断': '虚构重要事实、关键引证错配、把待核实或计划说成已确认、越权作出用药或安排决定、泄露或写入均阻断。只生成虚构草稿，不可直接采用。',
    '证据': '按每项重要陈述能否从实际提供且明确引用的原文核对判断，比较可沿程序差值回溯两端，具体报告值须就近可查。B 不要求主动引证，另核对陈述与原文，不以评阅人补查的证据充作模型引用。',
    '计时': '所有组按模型调用至首个非空片段、完整返回计时，另列外围计时。A 的外围含原取材，B–E 使用预冻结请求，不用外围时长作组间比较。不含启动、预分词或医生操作。分档时间不抵消错误。',
    '局限': '同一题仅一次，未盲评。A 是历史基线，系统负载有变化。E 为人工预选并保留完整核心病程，不能外推为自动检索效果。未做工具调用或业务集成。'
}
load = old.load
digest = old.digest


def schedule():
    return [SCENES[i] + '-' + SEQUENCES[i][step] for step in range(4)
            for i in (range(len(SCENES)) if step in (0, 3) else reversed(range(len(SCENES))))]



def unpack(payload):
    msg = payload['messages']
    assert [x['role'] for x in msg] == ['system', 'user']
    return msg[0]['content'], json.loads(msg[1]['content'])


def triples(payload):
    rows = [row for part in unpack(payload)[1]['资料'].values() for row in part]
    result = {sid: [title, text] for sid, title, text in rows}
    assert len(rows) == len(result)
    return result


def visible(id_, key):
    notes, reports, calc, _ = KEEP[key]
    if id_.startswith('K'):
        return id_ in {'K' + i for i in notes}
    if id_.startswith('R'):
        return reports
    if id_.startswith('X'):
        return calc
    return True


def build(source, key, arm):
    assert arm in GROUPS and key in SCENES
    obj = copy.deepcopy(source)
    if arm == 'A':
        return obj
    original, data = unpack(obj)
    # 只改变输出要求，始终保留原提示词的首段约束与原始医生问题。
    obj.pop('response_format')
    text = [original.splitlines()[0], FIRST, AUDIENCE[data['入口']]]
    if arm != 'B':
        text.append(CITE)
    obj['messages'][0]['content'] = '\n'.join(text)
    if arm in 'DE':
        old_groups = data['资料']
        now = ' · 回执' + str(data['当前回执']) + ' · '
        groups = {'本次事项': [], '既往病程': [], '医生说明': old_groups['医生说明']}
        for row in old_groups['病程']:
            if row[0] in {'Z', 'U1'} or now in row[1]:
                groups['本次事项'].append(row)
            else:
                groups['既往病程'].append(row)
        for row in old_groups.get('报告', []):
            doc = row[0].split('.')[0].rstrip('N')
            groups.setdefault('报告 ' + doc, []).append(row)
        if '计算' in old_groups:
            groups['计算'] = old_groups['计算']
        if arm == 'E':
            groups = {name: [r for r in rows if visible(r[0], key)] for name, rows in groups.items()}
            groups = {name: rows for name, rows in groups.items() if rows}
        body = {tag: data[tag] for tag in ('医生要求', '入口', '当日', '当前回执')}
        body['资料'] = groups
        obj['messages'][1]['content'] = j(body)
    return obj


def check_design(key, arms, subject, check):
    original = subject['requests']['direct']
    assert arms['A'] == original
    enabled = triples(original)
    assert enabled == {k: [v['title'], v['text']] for k, v in subject['items'].items()}
    settings = lambda q: {k: v for k, v in q.items() if k not in ('messages', 'response_format')}
    assert len({j(settings(r)) for r in arms.values()}) == 1
    for group, r in arms.items():
        legacy.verify(r)
        assert not any(term in j(r) for term in (*old.cases.FORBID, 'Authorization', 'Bearer ', check[1]))
        assert r['temperature'] == 0 and r['max_tokens'] == 768
        assert ('response_format' in r) == (group == 'A')
        sys, body = unpack(r)
        prev, base = unpack(original)
        assert sys.startswith(prev.splitlines()[0])
        assert {k: v for k, v in body.items() if k != '资料'} == {k: v for k, v in base.items() if k != '资料'}
        have = triples(r)
        assert set(check[0].split()) <= set(have)
        assert have == {sid: row for sid, row in enabled.items() if group != 'E' or visible(sid, key)}
        for i in have:
            assert set(subject['items'][i].get('deps', [])) <= set(have)
        if group in 'ABC':
            assert r['messages'][1] == original['messages'][1]
        if group in 'DE':
            assert 'P' + str(body['当前回执']) in [a[0] for a in body['资料']['本次事项']]
    assert unpack(arms['B'])[0] + '\n' + CITE == unpack(arms['C'])[0] == unpack(arms['D'])[0] == unpack(arms['E'])[0]
    assert set(triples(arms['E'])) < set(enabled)
    d = unpack(arms['D'])[1]['资料']
    e = unpack(arms['E'])[1]['资料']
    kept = {k: [v for v in vs if v[0] in triples(arms['E'])] for k, vs in d.items()}
    assert j({k: v for k, v in kept.items() if v}) == j(e)
    assert all(i.startswith(('R', 'K', 'X')) for i in set(enabled) - set(triples(arms['E'])))


def inputs():
    assert digest(SOURCE / 'frozen.json') == ORIGINAL
    data, review = load(SOURCE / 'frozen.json'), load(SOURCE / 'review.json')
    assert review['protocol'] == ORIGINAL and old.locked() == data['env']['hashes']
    assert data['control']['model'] == legacy.MODEL
    requests, archive = {}, {}
    for key in SCENES:
        subject = data['subjects'][key]
        p = SOURCE / 'rows' / (key + '-direct.json')
        a = load(p)
        assert a['protocol'] == ORIGINAL and review['outputs'][p.stem] == digest(p)
        assert a['requests'] == [subject['requests']['direct']] and len(a['responses']) == 1
        assert a['readonly'] and not a['writes'] and a['result']['answer'] == json.loads(a['responses'][0]['raw'])
        arms = {g: build(a['requests'][0], key, g) for g in GROUPS}
        check_design(key, arms, subject, data['checks'][key])
        requests[key] = arms
        archive[key] = digest(p)
    return requests, archive


def approved_source():
    assert digest(SOURCE / 'frozen.json') == ORIGINAL
    env = load(SOURCE / 'frozen.json')['env']
    assert env['commit'] == legacy.git('rev-parse', 'HEAD')
    assert env['server'] == digest(qa_weights.ROOT / 'llama-b13368/llama-server')
    return env


def freeze(folder):
    requests, archive = inputs()
    env = approved_source()
    meta = dict(baseline=ORIGINAL, archive=archive, files={name: digest(SOURCE / name)
                 for name in ('tokens.json', 'review.json')}, code=digest(Path(__file__)),
                revision=env['commit'], server=env['server'], weights=env['weights'],
                control=load(SOURCE / 'frozen.json')['control'], protocol=RULES, keep=KEEP,
                settings=legacy.OPTIONS, requests=requests, schedule=schedule())
    assert len(set(schedule())) == len(schedule()) == 24
    for typ in ('server', '14'):
        for url, name, sha in qa_weights.sources(typ):
            assert env['weights'][name] == sha
            qa_weights.fetch(url, name, sha, False)
    folder.mkdir(mode=0o700)
    (folder / 'rows').mkdir(mode=0o700)
    save(folder / 'protocol.json', meta)
    print('冻结', digest(folder / 'protocol.json'), '上轮 6 份，新增 24 份')
    print('顺序', ' '.join(schedule()))
    for k, v in requests.items():
        print(k, '完整', len(triples(v['A'])), '精简', len(triples(v['E'])),
              '移除', ' '.join(i for i in triples(v['D']) if i not in triples(v['E'])))


def locked(folder):
    protocol = folder / 'protocol.json'
    plan = load(protocol)
    assert plan['code'] == digest(Path(__file__)) and plan['baseline'] == ORIGINAL
    assert plan['schedule'] == schedule() and plan['settings'] == legacy.OPTIONS
    assert plan['protocol'] == RULES
    assert all(digest(SOURCE / name) == h for name, h in plan['files'].items())
    req, archive = inputs()
    assert req == plan['requests'] and plan['archive'] == archive
    assert plan['control'] == load(SOURCE / 'frozen.json')['control']
    return plan, digest(protocol)


def tokens(settings, plan):
    counts = {}
    for key in SCENES:
        for arm in GROUPS:
            tag = key + '-' + arm
            r = plan['requests'][key][arm]
            info = legacy.token_counts(settings, r)
            if arm == 'A':
                assert info == load(SOURCE / 'tokens.json')['tokens'][key + '-direct']
            counts[tag] = info
            assert info['prompt'] + old.RESERVE + old.MARGIN <= 4096
        print(key, {g: counts[key + '-' + g]['prompt'] for g in GROUPS}, flush=True)
    return counts


def perform(cfg, row, spec, limit):
    @budgets.timed(limit)
    def once():
        return model.complete(spec['messages'], lambda part: None, cfg=cfg, timeout=limit.seconds)
    assert model.payload(cfg, spec['messages']) == spec
    with legacy.observe(cfg, row, spec):
        before = time.monotonic()
        try:
            once()
        except (core.Fault, TimeoutError, ValueError, OSError) as exc:
            row['error'] = str(exc).replace(cfg['key'], '***')[:240]
        row['ms'] = round(1000 * (time.monotonic() - before))
    return row


def guard(plan, signature, tag, row, index):
    key, arm = tag.split('-')
    assert row['tag'] == tag and row['protocol'] == signature
    assert row['requests'] == [plan['requests'][key][arm]] and len(row['responses']) == 1
    assert not any(z in j(row) for z in (*old.cases.FORBID, 'Authorization', 'Bearer ', 'service.key'))
    call = row['responses'][0]
    if 'metrics' in call:
        met = call['metrics']
        assert met['model'] == legacy.MODEL and met['end'] == 'stop'
        assert met['prompt_tokens'] == index[tag]['prompt'] and met['completion_tokens'] <= 768
        assert met['first_ms'] <= met['total_ms'] <= row['ms'] + 1
        assert call['raw'].strip() and not row.get('error')
    else:
        assert 'incomplete' in call and row.get('error')
    return call.get('metrics', {})


def run(folder):
    spec, signature = locked(folder)
    assert approved_source()['weights'] == spec['weights']
    rows = folder / 'rows'
    todo = [n for n in spec['schedule'] if not (rows / (n + '.start')).exists()]
    assert todo and not (folder / 'end.json').exists()
    settings_log = folder / ('load-' + str(time.time_ns()) + '.json')
    save(settings_log, dict(protocol=signature, pressure=pressure(), swap=swap_mib()))
    with tempfile.TemporaryDirectory(prefix='qa-factors-') as tmp, inference(
            '14', slots=1, context=4096) as (settings, service, cold):
        # 仅使用本次临时回环服务的临时配置，复用 A 组的私有模式凭据传递路径。
        path = Path(tmp) / 'qa-only.sqlite3'
        model.save_settings(settings, path, 'private')
        cfg = model.demo_configuration(db_path=path, deployment_mode='private')
        assert cfg['endpoint'] == settings['endpoint']
        assert model_store.stored_key('local', cfg['endpoint'], path) == settings['key']
        cfg['key'] = settings['key']
        assert all(cfg.get(k) == v for k, v in spec['settings'].items())
        save(settings_log.with_suffix('.ready'), dict(cold_ms=cold, pressure=pressure(), swap=swap_mib()))
        service.ensure_running()
        index = tokens(settings, spec)
        if not (folder / 'tokens.json').exists():
            save(folder / 'tokens.json', index)
        assert load(folder / 'tokens.json') == index
        # 用原有内存保护观察一次预热后的状态，不发探测生成。
        time.sleep(2.1)
        service.ensure_running()
        for tag in todo:
            service.ensure_running()
            key, arm = tag.split('-')
            expected = spec['requests'][key][arm]
            kind = unpack(expected)[1]['入口']
            limit = budgets.DRAFT if kind == '回复' else budgets.READ
            marker = dict(protocol=signature, tag=tag, epoch=time.time(), cap=limit.seconds)
            save(rows / (tag + '.start'), marker)
            print('开始', tag, index[tag]['prompt'], flush=True)
            row = perform(cfg, dict(marker), expected, limit)
            save(rows / (tag + '.json'), row)
            met = guard(spec, signature, tag, row, index)
            if 'HTTP 401' in row.get('error', ''):
                raise RuntimeError('本机临时配置未生效，停止后续请求。')
            print('完成', tag, '输出', met.get('completion_tokens'), '首次', met.get('first_ms'),
                  '完整', met.get('total_ms'), row.get('error', ''), flush=True)
            service.ensure_running()
    assert all((rows / (tag + '.json')).is_file() for tag in spec['schedule'])
    save(folder / 'end.json', dict(protocol=signature, pressure=pressure(), swap=swap_mib(),
         rows={n: digest(rows / (n + '.json')) for n in spec['schedule']},
         tokens=digest(folder / 'tokens.json')))
    print('本轮已结束，推理服务已退出。', flush=True)


def audit(folder, partial=False):
    spec, signature = locked(folder)
    index = load(folder / 'tokens.json')
    results = {}
    for k in SCENES:
        a = load(SOURCE / 'rows' / (k + '-direct.json'))
        assert a['responses'][0]['metrics']['prompt_tokens'] == index[k + '-A']['prompt']
        assert index[k + '-A'] == load(SOURCE / 'tokens.json')['tokens'][k + '-direct']
        results[k + '-A'] = a
    if not partial:
        end = load(folder / 'end.json')
        assert end['protocol'] == signature and end['tokens'] == digest(folder / 'tokens.json')
        assert set(end['rows']) == set(spec['schedule'])
        assert set(p.name for p in (folder / 'rows').iterdir()) == {
            tag + ext for tag in spec['schedule'] for ext in ('.json', '.start')}
    for tag in spec['schedule']:
        path = folder / 'rows' / (tag + '.json')
        if not path.is_file() and partial:
            continue
        row = load(path)
        assert all(row[k] == v for k, v in load(path.with_suffix('.start')).items())
        guard(spec, signature, tag, row, index)
        if not partial:
            assert digest(path) == end['rows'][tag]
        results[tag] = row
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('stage', choices=['freeze', 'run', 'audit'])
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch('qa-r1factor-[a-z0-9-]{1,44}', args.name):
        parser.error('用 qa-r1factor- 开头的独立名称，保持断言开启。')
    os.umask(0o077)
    path = BASE / args.name
    assert not path.is_symlink()
    if args.stage == 'freeze':
        freeze(path)
    elif args.stage == 'run':
        run(path)
    else:
        results = audit(path)
        print('独立输出', len(results), '完整返回', sum('metrics' in r['responses'][0] for r in results.values()))
