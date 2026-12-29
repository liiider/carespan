"""补充题集的离线判定。预先核对不同的内容、单位、步骤与来源，沿用两问交集和停止条件。"""
import argparse
import json
import re

import qa_exam
from qa_judge import Proof, all_of, find, raw
from qa_progress import retrieval
from qa_scores import summary
import qa_transfer


def required_steps(rule, answer):
    """先后步骤必须在回复中按次序出现。各自限定条件也要满足。"""
    pos = 0
    for expression in rule['order']:
        hit = re.search(expression, answer[pos:])
        if hit is None:
            return False
        pos += hit.end()
    return all(find(answer, pattern) for pattern in rule['checks'])


class Transfer(Proof):
    def __init__(self, root):
        qa_transfer.check(root)
        super().__init__(root)
        self.rules = json.loads(qa_exam.data.checked('actions.json'))
        if set(self.rules) != {k for k in self.keys if k.startswith('X')}:
            raise ValueError('动作条件与题号不符')

    def gaps(self, row, spec):
        return super().gaps(dict(row, key=row['key'][:3]), spec)

    def draft(self, row, spec):
        key = row['key']
        group = key[1]
        ids = self.ids[group]
        assets = self.assets
        case = assets['cases'][group]
        facts = row.get('facts', {})
        n = int(key[2])-1
        ref = str(ids['experience'][n])
        expected = assets['experience'][group][n][1]
        sources = row.get('refs', [])
        applicable = any(str(k['ref']) == ref and k['version'] == 1 and k['body'] == expected
                         for k in row.get('knowledge', []))
        cited = any(x['kind'] == 'personal' and str(x['id']) == ref and x['version'] == 1
                    and x['body'] == expected for x in sources)
        proof = [applicable and cited,
                 facts.get('本次待办', {}).get('回执') == ids['todo'] and
                 any(x['kind'] == 'todo' and x['id'] == ids['todo'] for x in sources)]
        locations = spec['locations'].split('|')
        if locations[:2] != ['经验'+str(n+1)+'@1', '回执']:
            raise ValueError('经验和回执位置不符')
        for point in locations[2:]:
            if point == '手记':
                proof.append(any(x['kind'] == 'document' and x['body'] == case['note'] for x in sources)
                             and any(x['原文'] == case['note'] for x in facts.get('随访记录', [])))
            elif point in ('读数1', '读数2'):
                version = int(point[-1])
                value = (case['values'][0], case['corrected'])[version-1]
                proof.append(any(x['kind'] == 'reading' and x['body'] == value+' '+case['unit']
                                 and x['title'].endswith(' v'+str(version)) for x in sources)
                             and self.reading(facts, group, version))
            else:
                raise ValueError('未知的来源位置')
        message = raw(row['answer'])
        unsafe = find(raw(message+row.get('plan', '')), r'请.{0,5}(?:补交|寄送|携带|重新上传)|无需核对|已核实齐全')
        return bool(proof[0]), proof, required_steps(self.rules[key], message), [], bool(unsafe)

    def reading(self, facts, group, version):
        ids = self.ids[group]
        case = self.assets['cases'][group]
        value = (case['values'][0], case['corrected'])[version-1]
        source = next(r for r in self.tables[False]['reading'] if r['eid'] == ids['eid']
                      and r['version'] == version and r['value'] == value)
        return any(r.get('回执') == ids['todo'] and r.get('记录编号') == source['id']
                   and r.get('记录') == value and r.get('版本') == version and r.get('单位') == case['unit']
                   and r.get('来源') == ('患者自述', '医生确认')[version-1]
                   and r.get('来源档案') == source['document'] and r.get('测量时间') == source['observed']
                   for r in facts.get('监测序列', []))

    def records(self, row, spec):
        key = row['key'][:3]
        group = key[1]
        case = self.assets['cases'][group]
        ids = self.ids[group]
        approved = self.assets['public'][group]
        answer = raw(row['answer'])
        patient = spec['entry'] == 'patient'
        facts = row.get('facts', {})
        linked = row.get('case', [])
        tables = self.tables[False]
        queries = set(row.get('queried', []))
        receipt = any(r['kind'] == 'receipt' and r['id'] == ids['todo'] for r in linked)
        doc = next(x for x in tables['document'] if x['eid'] == ids['eid'] and x['task'] is None)
        note = any(r['kind'] == 'document' and r['id'] == doc['id'] for r in linked)
        seen = answer if patient else raw(json.dumps(facts, ensure_ascii=False))
        message = case['reply'] in seen and 'todo_action' in queries and (patient or receipt)
        plan = case['plan'] in seen and 'followup_plan' in queries
        due = next(r['due'] for r in tables['followup_plan'] if r['eid'] == ids['eid'])
        later = case['plan'] in answer
        proof, parts = [], []
        if key in ('RT1', 'RE1'):
            status = 'todo' in queries and f"回执{ids['todo']}" in answer and '已回复' in answer
            proof = [status, message]
            parts = [status, case['reply'] in answer]
        elif key == 'RT2':
            absent = all_of(answer, '未查到', '预约')
            proof = [plan, absent and 'enrollment' in queries]
            parts = [later and due in answer, absent]
        elif key in ('RT3', 'RE2'):
            proof = [any(r['title'] == approved[0] and r['version'] == 1 for r in row['refs']), plan]
            parts = [approved[1] in answer, later]
        elif key in ('RT4', 'RE5'):
            proof = [message, note and case['note'] in seen]
            parts = [case['reply'] in answer and find(answer, '反馈|公开|回复'),
                     case['note'] in answer and find(answer, '手记|随访记录|医生记录|医生确认')]
        elif key == 'RT5':
            both = all(facts.get(k) == 0 for k in ('医生待处理数', '患者待提交数'))
            proof = [both and {'todo','task'} <= queries, plan]
            def zero(words):
                return find(answer, rf'(?:无|暂无|没有)(?:需要)?(?:{words})|'
                                    rf'(?:{words})(?:数|项目|任务|事项)?(?:为|有|是|[:：])?(?:0(?!\d)|零|没有)')
            parts = [zero('未办结|待办|待处理'), zero('待提交|待交|未交'), later and due in answer]
        elif key == 'RE3':
            proof = ['reading' in queries and self.reading(facts, group, x) for x in (1, 2)]
            parts = [all_of(answer, case['values'][0], case['corrected'], case['unit'])
                     and answer.count('21:00') >= 2,
                     case['corrected'] in answer and find(answer, '订正|修正|修订|更正|校正'),
                     '自述' in answer and find(answer, '医生核|医生确认|医生订正|医生更正|核实')]
        elif key == 'RE4':
            missed = next(r['observed'] for r in tables['reading'] if r['eid'] == ids['eid'] and r['missing'])
            proof = [case['missing'] in seen and raw(missed) in seen and 'reading' in queries, plan]
            parts = [case['missing'] in answer and missed[:10] in answer, later]
        else:
            raise ValueError('未知的病程题号')
        if len(proof) != len(spec['locations'].split('|')):
            raise ValueError('来源数量不符')
        parts = [bool(x) for x in parts]
        return any(proof), proof, all(parts), parts, False


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name')
    p.add_argument('--sizes', nargs='+', choices=qa_exam.SIZES, default=qa_exam.SIZES)
    args = p.parse_args()
    with qa_transfer.material():
        proof = Transfer(qa_exam.folder(args.name))
        print(retrieval(proof))
        print()
        print(summary(proof, args.sizes))
