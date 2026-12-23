import argparse
import os
import re
import secrets
import json
from contextlib import closing

import chat
import workspace
from care import dispatch, submission
from catalog import dump, read, scalar
from context_replay import STUDY, actual, as_of
from programs import get_program, save_program

TARGETS = {
    'X1': '新会话直接追问前两个阶段，没有上文就不能定位',
    'X2': '上一轮将 7 换为 9，跟进问题应指第 7、8 阶段',
    'X3': '阶段换成第 6 阶段，随访说明也要变化',
    'X4': '改选另一项，患者核问和医生核问都应随记录改变',
    'X5': '在内存副本内派过文章后，按任务快照核对落款',
    'X6': '移除旅程版本记录，仍能报方案版本，不猜旅程号',
    'X7': '去掉文献，患教仍命中且不再出现该文献章名',
    'X8': '医患两端均未提交时，不编造选择和个人记录',
    'X9': '在本地发布另一版本，老入组仍按首次版本取材',
    'X10': '新会话点名不存在的方案阶段，不能引用当前阶段顶替',
    'X11': '仅将内存入组切换到合成 v2，医患两端都能读出写在新正文里的随机标记',
    'X12': '保留标题、个人状态与上轮序号，但清空阶段正文，四个栏目都应未查到',
}


def test_cases(queries):
    for tag in TARGETS:
        with closing(workspace.memory('joined')) as c:
            doc, patient = workspace.demo_scopes(c)
            with c:
                patient_thread = chat.new_thread(patient, {'eid': 1})
                doctor_thread = chat.new_thread(doc, {'eid': 1})
                tid = workspace.example_dispatch(doc, 1)
                if tag != 'X8':
                    submission(patient, {'id': tid, 'answers': {'q1': int(tag == 'X4')}})
                    workspace.replay_stage(c, 1)
            def patient_query(ref):
                return actual(patient, patient_thread, tag + '-P', queries[ref])

            def doctor_query(ref):
                return actual(doc, doctor_thread, tag + '-D', queries[ref])
            with c:
                if tag == 'X12':
                    c.execute("UPDATE stage SET sections='[]',body='' WHERE ref='P05' AND ver=1 AND position=1")
                if tag == 'X3':
                    c.execute('UPDATE enrollment SET stage=6')
                if tag == 'X5':
                    dispatch(doc, dict(eid=1, kind='article', confirmed=True, ref='A01', ver=1))
                    c.execute("UPDATE edition SET content='另一个版本的内容' WHERE ref='A01'")
                if tag == 'X6':
                    c.execute("DELETE FROM job WHERE kind='旅程更新'")
                if tag == 'X7':
                    c.execute("UPDATE asset SET state='未就绪' WHERE ref='L01'")
                if tag in ('X9', 'X11'):
                    program = get_program(doc, {'ref': 'P05'})
                    test_id = '样本-' + secrets.token_hex(4)
                    stage = {'title': '合成阶段', 'body': '## 阶段目标\n' + test_id + '\n## 随访安排\n仅供核对版本'}
                    revision = save_program(doc, {**program, 'stages': [stage]})
                    if tag == 'X11':
                        c.execute('UPDATE enrollment SET ver=? WHERE id=1', (revision['ver'],))
            items = []
            if tag == 'X1':
                items = [doctor_query('D5')]
            elif tag == 'X2':
                first = actual(doc, doctor_thread, tag + '-A', queries['D4'].replace('第7', '第9'))
                items = [first, doctor_query('D5')]
            elif tag in ('X3', 'X9'):
                items = [patient_query('P5')]
            elif tag in ('X4', 'X8'):
                items = [patient_query('P3'), doctor_query('D2')]
            elif tag == 'X5':
                items = [patient_query('P4')]
            elif tag == 'X6':
                items = [doctor_query('D1')]
            elif tag == 'X7':
                items = [doctor_query('D3')]
            elif tag == 'X10':
                items = [actual(doc, doctor_thread, tag + '-D',
                                '只查本次入组的方案第九十九阶段的标题和适用时机。缺失就写未查到，不给建议。')]
            elif tag == 'X11':
                question = '仅核对此次入组的方案版本和当前阶段的“阶段目标”第一行全文，照抄标点和字母，不给建议。'
                items = [actual(patient, patient_thread, tag + '-P', question),
                         actual(doc, doctor_thread, tag + '-D', question)]
                for record in items:
                    record['marker'] = test_id
            elif tag == 'X12':
                items = [actual(patient, patient_thread, tag + '-A', queries['P1']), patient_query('P2')]
            if scalar(c, 'SELECT count(*) FROM member') != 1:
                raise AssertionError(tag)
            yield tag, items


def passed(tag, items):
    if any(not r.get('answer') for r in items):
        return False
    s = items[-1]['answer']
    joined = ''.join(r['answer'] for r in items)
    refs = items[-1]['result']['sources']
    miss = r'未查到|无法|没有|未提供|查不到|未找到|未记录|未见|不确定|未给出|不存在|未能|无可用|暂缺|缺少'
    if tag in ('X1', 'X10'):
        return not refs and re.search(miss, s) and '围手术期治疗' not in s
    if tag == 'X2':
        return [int(t['place']) for t in refs] == [7, 8] and all(t['title'].split(' · ')[-1] in s for t in refs)
    if tag == 'X3':
        return '术后辅助治疗' in s and '方案周期' in s and '间隔 1 年' not in s
    if tag == 'X4':
        return all('需要更大字体' in r['answer'] and not re.search(r'选择.{0,4}能看清(?!今天)', r['answer']) for r in items)
    if tag == 'X5':
        return '随访与长期管理' in s and '术后辅助治疗' in s and '另一个版本' not in s
    if tag == 'X6':
        return 'v7' not in s and 'v1' in s and re.search(miss, s)
    if tag == 'X7':
        return '随访与长期管理' in s and '糖尿病医学营养治疗' not in s and re.search(miss, s)
    if tag == 'X8':
        return '能看清' not in joined and '需要更大字体' not in joined and all(re.search(miss + '|0|暂无|尚未|无提交', x['answer']) for x in items)
    if tag == 'X9':
        return 'v1' in s and 'v2' not in s and '合成阶段' not in s and '高危人群筛查' in s
    if tag == 'X11':
        return all(x['marker'] not in x['question'] and x['marker'] in x['answer'] and
                   'v2' in x['answer'] and 'v1' not in x['answer'] and
                   x['marker'] in json.loads(x['request']['messages'][-1]['content'])['当前资料']['参考摘录'][0]['正文']
                   for x in items)
    if tag == 'X12':
        return re.search('中间.{0,12}[7七]', s) and all(
            re.search(k + r'[\s:：*「」“”]*(?:' + miss + ')', s)
            for k in ('阶段目标', '进入条件', '随访安排', '转换条件与预期结局'))
    raise ValueError(tag)


def run(label):
    os.umask(0o077)
    dest = STUDY / 'checks' / label
    dest.mkdir(mode=0o700)
    records = []
    with as_of(22, 17, 20):
        for tag, items in test_cases(read(STUDY / 'questions.json')):
            records.append(dict(ref=tag, goal=TARGETS[tag], cases=items, passed=bool(passed(tag, items))))
            dump(dest / 'controls.json', records)
            print(tag, records[-1]['passed'], items[-1].get('answer', '').replace('\n', ' ')[:65], flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--label', required=True)
    args = cli.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', args.label):
        cli.error('核对名称无效')
    run(args.label)
