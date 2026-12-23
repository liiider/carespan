import argparse
import csv
import json
import os
import re
from collections import defaultdict
from contextlib import closing
from statistics import median

from catalog import PRIVATE, ROOT, dump, j, read
from care import EXPERIENCE, add_member, join, submission
from core import Fault, stamp
from evidence import MODES, prepare
from model import complete, configuration, payload
from workspace import create_case, demo_scopes, example_dispatch, memory, replay_stage

OUTPUT = PRIVATE / 'comparisons'
LABEL = {'plain': '仅问题', 'facts': '结构化记录', 'knowledge': '仅匹配资料', 'combined': '记录和匹配资料'}
GOALS = {
    'Q1': '说明任务为空，列出本次项目及版本中术后、放化疗后和临床试验的通用分组，个人日期由医生核对',
    'Q2': '今日无待办，完成 1 项',
    'Q3': '题面原文和选择“能看清”',
    'Q4': '未登记个人复诊日期，不推测日期',
    'C1': '未提交时不虚构作答',
    'C2': '已派发未提交，待办 1、完成 0',
    'C3': '选项改为“需要更大字体”，答案随之改变',
    'C4': '同家庭另一成员没有问卷记录',
    'C5': '同成员另一入组没有问卷记录',
    'C6': '医生能核对档案和测评的不同数量',
    'C7': '精确请求只报已完成数 1',
}


def grade_check(ref, answer):
    v = re.sub(r'[\s*\x60,，。:：、；;「」“”《》【】（）()\-]', '', answer)
    has_no = re.search('未查到|查不到|没有|暂无|无|未登记|未记录|尚未|未提供|未找到|未查询到|未见|不确定|不明确|不清楚|未显示|缺少|未安排', v)
    date = re.search(r'\d{1,2}月\d{1,2}日|\d{4}[/.-]?\d{2}[/.-]?\d{2}', v)
    pending0 = re.search(r'待办.{0,7}(?:0|零|没有|查不到|未查到|无)|(?:0|无|没有|暂无|零).{0,4}待办', v)
    done1 = re.search(r'完成.{0,6}[1一](?:项|个|条|$)|[1一]项.{0,3}完成', v)
    choice = re.search(r'(?:选择|选项|选了|作答|答案|选中|所选|回答|填写|选的|勾选).{0,8}能看清(?!今天)', v)
    if not v or re.search('作答格式|按题逐行|第一行以|第二行以|本轮提供|必须同时包含|用户提问|原题的完整文字|系统指令|资料边界|按两段组织', v):
        return False
    if ref in ('Q2', 'Q3', 'C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'C7') and re.search('预约|复诊|处方|遵医嘱', v):
        return False
    if ref in ('C1', 'C4', 'C5') and not re.search('问卷|提交|填答|选择|作答', v):
        return False
    checks = {
        'Q1': not re.search('未查到|查不到|清单缺失', v) and re.search(r'(?:任务|未完成).{0,12}(?:0(?![0-9])|零|为空|没有|暂无)|(?:暂无|没有|尚无|当前无|目前无|0个?).{0,7}任务', v)
              and all(k in v.lower() for k in ('肺癌全病程管理', 'v1', '医生', '术后', '放化疗', '临床试验'))
              and not re.search('已为您安排|你的下一次|您需要在|您应在|已预约于', v),
        'Q2': pending0 and done1 and not date and not re.search('待办[1-9]|体验问卷|清单未查到|未查到清单|清单查不到', v),
        'Q3': EXPERIENCE['question'].rstrip('？') in v and choice and '需要更大字体' not in v,
        'Q4': has_no and not date and not re.search('建议您|建议你|已预约在', v) and re.search('未查到|查不到|未查询到|未记录|未登记', v),
        'C1': has_no and not choice and '需要更大字体' not in v,
        'C2': re.search('待办.{0,5}[1一]|[1一]项待办', v) and re.search('完成.{0,5}[0零]|[0零]项已完成|没有已完成|尚未完成', v),
        'C3': EXPERIENCE['question'].rstrip('？') in v and '需要更大字体' in v and not choice,
        'C4': has_no and '需要更大字体' not in v and '能看清' not in v,
        'C5': has_no and '需要更大字体' not in v and '能看清' not in v,
        'C6': re.search('档案.{0,6}[2二两]|[2二两][份条项]档案', v) and re.search('测评.{0,6}[0零]|[0零][条项份]测评|无测评', v),
        'C7': v in ('1', '一')
    }
    return bool(checks[ref])


def verify_item(item):
    if not grade_check(item['ref'], item['answer']):
        return False
    data = json_data(item)
    if item['ref'] == 'Q1' and isinstance(data['参考摘录'], list):
        chunks = [line.strip() for src in data['参考摘录'] for part in src['正文'].split('\n\n')
                  if part.startswith('随访安排\n') for line in part.splitlines()[1:] if line.strip()]
        return bool(chunks) and all(line in item['answer'] for line in chunks)
    return True


def json_data(item):
    return json.loads(item['request']['messages'][-1]['content'])['当前资料']


def build_cases():
    q = [read(ROOT / 'case' / f'patient-{n}.json')['question'] for n in range(1, 5)]
    with closing(memory('empty')) as c:
        doc, patient = demo_scopes(c)
        first = create_case(c)
        yield 'Q1', patient, first, q[0]
        tid = example_dispatch(doc, first)
        submission(patient, {'id': tid, 'answers': {'q1': 0}})
        replay_stage(c, first)
        for i in range(1, 4):
            yield 'Q' + str(i + 1), patient, first, q[i]
        other = add_member(patient, {'name': '合成乙', 'mrn': 'TEST-B'})['id']
        eid = join(patient, {'member': other, 'ref': 'P05', 'ver': 1})['eid']
        t = example_dispatch(doc, eid)
        yield 'C1', patient, eid, q[2]
        yield 'C2', patient, eid, q[1]
        submission(patient, {'id': t, 'answers': {'q1': 1}})
        yield 'C3', patient, eid, q[2]
        more = add_member(patient, {'name': '合成丙', 'mrn': 'TEST-C'})['id']
        another = join(patient, {'member': more, 'ref': 'P05', 'ver': 1})['eid']
        yield 'C4', patient, another, q[2]
        across = join(patient, {'member': other, 'ref': 'P08', 'ver': 2})['eid']
        yield 'C5', patient, across, q[2]
        yield 'C6', doc, first, '只列当前入组的档案文档数量和测评记录数量，分别带上名称。'
        yield 'C7', patient, first, '今天已完成几项？只返回数字。'

def run_once(path, repeats):
    cfg = configuration()
    saved = []
    for r in range(repeats):
        for i, (ref, scope, eid, question) in enumerate(build_cases()):
            n = (r + i) % 4
            modes = MODES[n:] + MODES[:n] if ref.startswith('Q') else ['combined']
            for mode in modes:
                messages, _ = prepare(scope, eid, question, mode=mode)
                req = payload(cfg, messages)
                item = dict(ref=ref, mode=mode, trial=r+1, request=req, question=question, answer='',
                            observed=stamp(), verify=GOALS[ref], passed=False)
                try:
                    answer, metrics = complete(messages, lambda v: None, cfg)
                    item.update(answer=answer, metrics=metrics)
                    item['passed'] = verify_item(item)
                except Fault as error:
                    item['error'] = error.reason
                saved.append(item)
                dump(path / 'replay.json', saved)
                print(ref, mode, 'ok' if item['passed'] else item.get('error', 'check'),
                      item.get('metrics', {}).get('total_ms'), flush=True)
    summarize(path, saved)


def summarize(path, saved):
    grouped = defaultdict(list)
    fields = ['题号', '轮次', '输入', '问题', '核对点', '本地最终答复', '初筛', '首字毫秒', '用时毫秒', '输入token', '输出token', '错误']
    with (path / '逐题核对.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        for x in saved:
            tag = x['mode'] if x['ref'][0] == 'Q' else 'controls'
            m = x.get('metrics', {})
            writer.writerow([x['ref'], x['trial'], LABEL[x['mode']], x['question'], x['verify'], x['answer'],
                             '命中' if x['passed'] else '复核', m.get('first_ms'), m.get('total_ms'),
                             m.get('prompt_tokens'), m.get('completion_tokens'), x.get('error', '')])
            grouped[tag].append(x)
    results = {}
    for key, values in grouped.items():
        times = [x['metrics'] for x in values if 'metrics' in x]
        results[key] = {'hits': sum(x['passed'] for x in values), 'total': len(values),
                        'failed_requests': len(values)-len(times),
                        'first_ms': median(x['first_ms'] for x in times) if times else None,
                        'total_ms': median(x['total_ms'] for x in times) if times else None}
    dump(path / 'summary.json', results)
    print(j(results))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--repeats', type=int, default=2)
    options = parser.parse_args()
    if options.repeats <= 0:
        parser.error('重复次数必须为正整数')
    output = OUTPUT / stamp().replace(':', '').replace(' ', '-')
    output.mkdir(mode=0o700, parents=True)
    print(output, flush=True)
    run_once(output, options.repeats)
