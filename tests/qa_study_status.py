"""在本机只读核对盲评进度。不会打开下一题、启动计时或输出评阅人的文字。"""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

import qa_review as review
from core import Fault, require


def snapshot(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), '未找到评阅库')
    with closing(sqlite3.connect(path.absolute().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        n, trial, practice, step, _, _ = review.state(db)
        pairs = trial['pairs']
        tasks = trial['schedule']
        length = 1 + 3*len(pairs) + len(tasks) + sum(t['mode']=='manual' for t in tasks)
        saved = list(db.execute('SELECT idx, point FROM answer ORDER BY idx'))
        require(n <= length and all(r['idx']==i and r['point']==review.stage(trial, i)[0]
                                    for i, r in enumerate(saved)), '已保存步骤不连续，请核对原库')
        done = step == 'done'
        state = dict(practice=practice, done=done, started=n>0, pairs=len(pairs), work=len(tasks),
                     steps=length, saved=n, reviewed=sum(r['point']=='choice' for r in saved),
                     completed=sum(r['point']=='check' for r in saved))
        if not done or practice:
            return state
        require(len(pairs)==10 and len(tasks)==20 and all(p['eligible'] for p in pairs),
                '正式材料不完整，不能汇总')
        result = review.report(db)
        state.update(choices=result['tally'], facts=result['errors'], cited=result['claims'],
                     review_time=result['review_time'], timing=result['timing'])
        state['unchecked'] = {arm: sum(d['reviews'][arm]['facts']=='无法核实'
                                       for d in result['decisions']) for arm in 'BC'}
        return state


def seconds(ms):
    return f'{ms/1000:.1f} 秒' if ms is not None else '无完整配对'


def render(state):
    phase = '已结束' if state['done'] else '进行中' if state['started'] else '尚未开始'
    rows = [('操作演练，不计入医生结果' if state['practice'] else '正式评阅')+'　'+phase,
            '评阅完成 {reviewed}/{pairs} 组，办理完成 {completed}/{work} 次，已保存 {saved}/{steps} 步。'.format(**state)]
    if state['practice'] or not state['done']:
        return '\n'.join(rows)
    rows.append('选择 B {B} 题，C {C} 题，平局 {平局} 题。'.format(**state['choices']))
    rows.append(f"选 C 并指明新增依据 {state['cited']} 题，仍需核对理由与原文。")
    for arm in 'BC':
        t = state['review_time'][arm]
        rows.append(f"{arm} 组事实有误 {state['facts'][arm]} 题，无法核实 {state['unchecked'][arm]} 题。"
                    f"独立核对 {t['n']} 份，中位用时 {seconds(t['median_ms'])}。")
    for method, title in [('manual', '手工'), ('private', '辅助')]:
        t = state['timing'][method]
        rows.append(f"{title}办理可比 {t['n']} 组，中位用时 {seconds(t['median_ms'])}，受打断 {t['interrupted']} 次。"
                    f"改稿 {t['changed']}/{t['total']}，事实修改 {t['edits']} 处，重复录入 {t['repeated']} 次。")
    rows.append('用时仅含双方均未受打断的办理配对，不含模型等待。此汇总不替代医生身份、事实和依据复核。')
    return '\n'.join(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', help='本次评阅库的 qa- 名称')
    args = parser.parse_args()
    try:
        print(render(snapshot(review.directory(args.name)/'qa-review.sqlite3')))
    except (Fault, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
