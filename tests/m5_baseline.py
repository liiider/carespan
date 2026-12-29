"""V27–V28。默认在 94e7be2 源码副本运行。--current 对照当前代码，--full 展示虚构正文。"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

BASE = '94e7be2c10dc4b5acd143601a5d2e533d0f421a1'
ROOT = Path(__file__).resolve().parents[1]
NOTE_TITLE = '演练收件手册'
NOTE = '收件时，先核对报告日期和页数，再按青栎签逐件登记。已经收到的清晰原件，无需重复上传。'
TITLE = '复查收件核对手册'
RULE = '复查收件时按回执核对材料。已交清晰的本院报告无需重复上传。'
EXCEPTION = '外院报告需先由医生核对。'
FILL = '核实记录时注明纸张是否清楚、日期能否辨认。联系登记与提交分开记录。'
MANUAL = RULE + (FILL * 20)[:546-len(RULE)] + EXCEPTION
SIMILAR = [
    ('复查收件核对手册附录', '复查收件核对手册附录。外院报告是否重复上传，先看收件手册。仅解释封面。'),
    ('复查收件核对手册索引', '复查收件核对手册索引。别的医院复查材料和外院报告重复上传，请查收件手册。'),
]
POINTED = '请查《演练收件手册》原文，复查要带哪些材料？'
ORDINARY = '按《复查收件核对手册》已交清晰的报告还要重复上传吗？'
QUESTIONS = ['按' + book + '，复查收件时' + outside + '报告需要重复上传吗？'
             for book in ('《' + TITLE + '》', '知识库的收件指南')
             for outside in ('外院', '别的医院')]
PATIENT = [
    (1, '复查要带哪些材料？'), (1, '下次随访计划是什么？'),
    (1, '复查要带哪些材料？下次随访计划是什么？'),
    (1, '外院的复查材料需要重复上传吗？'), (1, '别的医院的复查材料需要重复上传吗？'),
    (2, '早上忘了测，怎么填？'), (1, '按我的收件笔记，复查要带哪些材料？'),
]


def check_samples():
    assert len(NOTE) == 42 and len(MANUAL) == 558 and MANUAL.index(EXCEPTION) == 546
    return hashlib.sha256(json.dumps([NOTE_TITLE, NOTE, TITLE, MANUAL, SIMILAR, POINTED, ORDINARY, QUESTIONS,
                                      PATIENT], ensure_ascii=False).encode()).hexdigest()


def upload(doc, title, body):
    import library
    return library.upload(doc, dict(name=title + '.txt', data=base64.b64encode(body.encode()).decode()))['ref']


def setup(folder):
    import qa_demo
    import workspace
    from catalog import connect
    from core import DOCTOR, Scope
    from unittest.mock import patch
    path = Path(folder) / 'qa-m5.sqlite3'
    # 不继承本机扩展资料。所有源文件和知识都由演练创建。
    with patch.object(workspace, 'CATALOG', Path(folder) / 'absent.sqlite3'):
        qa_demo.create(path)
    c = connect(path)
    return c, Scope(c, DOCTOR)


def survey(folder):
    import care
    import consulting
    import draft_context
    import evidence
    import knowledge
    import model
    import workspace
    from catalog import j, scalar
    from core import Scope
    from lookup import Trace

    sample = check_samples()
    c, doctor = setup(folder)
    tests = []

    def ask(label, question, mode='通用'):
        trace = Trace()
        if mode == '起草':
            view = draft_context.collect(doctor, 1, 2, question)
            records = json.loads(draft_context.messages(doctor, 1, view)[-1]['content'])
            items = records.get('原文参考', []) + records['专业依据']
            assert records['业务事实']['本次待办']['回执'] == 2
            cites = view['sources']
        else:
            msgs, cites = evidence.prepare(doctor, 1 if mode == '个案' else None, question, trace=trace)
            records = json.loads(msgs[-1]['content'])['当前资料']
            if mode == '通用':
                assert '上次的清单我已经交过了' not in j(records)
            items = records['参考摘录']
            items = items if isinstance(items, list) else []
        bodies = [x['正文'] for x in items]
        tests.append(dict(label=label, entry=mode, question=question,
                          source=[(x['title'], x.get('version'), x.get('place')) for x in cites
                                  if x.get('kind') in ('literature', 'personal')],
                          location=[x['来源'] for x in items], body=bodies, note=any(NOTE in b for b in bodies),
                          rule=any(RULE in b for b in bodies), exception=any(EXCEPTION in b for b in bodies),
                          read=[x['result'] for x in trace.calls if x['name'] == 'read']))

    note = upload(doctor, NOTE_TITLE, NOTE)
    for entry in ('通用', '个案', '起草'):
        ask('短文', POINTED, entry)
    upload(doctor, TITLE, MANUAL)
    ask('普通定位', ORDINARY)
    ask('反向漏读', QUESTIONS[0])
    ask('明确页区', '请查《' + TITLE + '》第 1 页原文')
    for title, body in SIMILAR:
        upload(doctor, title, body)
    for q in QUESTIONS:
        ask('近似文件', q)
    for eid, q in PATIENT:
        s = Scope(c, None, bound_member=doctor.enrollment(eid)['member'])
        direct, prepared = consulting.prepare(s, eid, q, [])
        visible = direct or consulting.reply(prepared, model.disabled('private'))
        assert all(x not in j([prepared, visible]) for x in (NOTE_TITLE, '青栎签', TITLE, '已交材料不重复催收'))
        tests.append(dict(label='患者', entry=eid, question=q, answer=visible['answer'],
                          source=[x['title'] for x in visible.get('sources', [])],
                          transfer=bool(visible.get('transfer'))))
    knowledge.save(doctor, dict(confirmed=True, request_id='frozen-note', review=True, kind='note',
                               source='演练收件手册第 1 页', title='经审核的收件提示', body=NOTE,
                               applies='复查准备', exceptions='无', limits='收件核对', keywords='复查要带',
                               origin=dict(ref=note, version=1, page=1)))
    ask('另审后', POINTED, '起草')
    # 同人并行与重入。重入后回执与安排均须隔离。
    case = doctor.enrollment(1)
    other = doctor.enrollment(2)
    for plan in (other, case):
        if plan is case:
            care.end_care(doctor, dict(eid=1, state='已完成'))
        eid = care.join(doctor, dict(ref=plan['program'], ver=plan['ver'], member=case['member']))['eid']
        direct, prepared = consulting.prepare(Scope(c, None, bound_member=case['member']), eid,
                                               '下次随访计划是什么？', [])
        assert '电话核对复查资料' not in j([direct, prepared])
        assert not scalar(c, 'SELECT count(*) FROM todo WHERE eid=?', eid)
    workspace.check_database(c)
    version = workspace.schema_version(c)
    c.commit()
    c.close()
    return dict(sample=sample, schema=version, rows=tests)


def checkout(folder):
    # 只从指定提交取运行此脚本需要的顶层源码，不加载用户目录、配置或工作库。
    out = Path(folder)
    files = subprocess.check_output(['git', 'ls-tree', '--name-only', BASE], cwd=ROOT, text=True).splitlines()
    for path in files:
        if path.endswith(('.py', '.sql')) and Path(path).name == path:
            (out / path).write_bytes(subprocess.check_output(['git', 'show', BASE + ':' + path], cwd=ROOT))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--current', action='store_true')
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    with TemporaryDirectory(prefix='qa-m5-replay-') as folder:
        if not args.current:
            checkout(folder)
        sys.path.insert(0, str(ROOT if args.current else folder))
        result = survey(folder)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return
    print('当前代码' if args.current else BASE, 'v' + result['schema'], result['sample'])
    for row in result['rows']:
        print(row['label'], row['entry'], row['question'], row['source'])
        if 'answer' in row:
            print(' ', row['answer'], '转交', row['transfer'])
        else:
            print(' ', row['location'], '原文长度', [len(x) for x in row['body']],
                  '短文', row['note'], '规则', row['rule'], '例外', row['exception'])
            if args.full:
                print(*row['body'], sep='\n')


if __name__ == '__main__':
    run()
