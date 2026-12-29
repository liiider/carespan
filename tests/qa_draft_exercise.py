"""真实配置的沟通开发样例。使用独立虚构材料，不读取受测题或医生评阅。"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comparison
import draft_context as context
import knowledge
import m5_baseline
import model
from qa_inference import inference

METHODS = (
 (1, '扫码', '先询问是否看得清扫码角标，再确认可用的联络方式。', '按扫码习惯给对方补问两个问题。', ('角标|扫码', '联系|联络')),
 (1, '凭条', '先问凭条是否还在手里，再问能否看清领用日期。', '请按凭条沟通习惯，写一条确认回复。', ('凭条', '日期')),
 (1, '照片', '先区分横拍和竖拍，再问有没有反光。', '对方发来照片，按我的做法起草一个核对问题。', ('横', '竖', '反光')),
 (2, '笔色', '先问是否有两种笔色，再问哪一种对应早餐后的项目。', '请按笔色的习惯帮我拟一段追问。', ('颜色|笔色', '早餐|早饭')),
 (2, '夹层', '先确认记录本有无夹层，再请对方看看能否辨认封面月份。', '新个案想知道夹层要怎么查，帮我拟几句。', ('夹层', '月份')),
 (2, '晨测', '逐个核对有效记录和计量单位，不要把遗漏的当天计作零。', '按晨测习惯起草一段监测值与单位的核实问题。', ('6.1 mmol/L', '5.8 mmol/L', '单位')),
)


def run(cfg):
    with tempfile.TemporaryDirectory(prefix='qa-correspondence-') as tmp:
        c, doc = m5_baseline.setup(tmp)
        try:
            with c:
                for i, (_, keyword, rule, _, _) in enumerate(METHODS):
                    knowledge.save(doc, dict(request_id='sample-'+str(i), kind='experience', title=keyword+'沟通要点',
                        body=rule, keywords=keyword, source='演练资料', applies='仅核对本次情况',
                        exceptions='无', limits='不作其他推断', confirmed=True, review=True))
                m5_baseline.upload(doc, '照片制作手册', '校对展览用照片的清晰程度。')
            source = Path(tmp)/'qa-model.sqlite3'
            model.save_settings(cfg, source, 'private')
            active = model.demo_configuration(db_path=source, deployment_mode='private')
            results = []
            for i, (eid, keyword, rule, question, expect) in enumerate(METHODS):
                todo = 1 if eid == 1 else 3
                views = comparison.controlled(doc, eid, todo, question)
                b, v = views['professional'], views['personal']
                assert b['facts'] == v['facts'] and b['patient'] == v['patient']
                assert not any(x['body'] == rule for x in b['knowledge'])
                assert any(x['body'] == rule for x in v['knowledge'])
                for part in ('personal', 'professional') if i in (1, 4) else ('personal',):
                    view = views[part]
                    draft = context.generate(doc, eid, view, active)
                    reply = draft['reply']
                    assert not any(word in reply for word in (rule, '小桥', '小宁', '5.9', '照片制作手册'))
                    passed = (draft['mode'] == 'private' and draft['metrics'].get('end') == 'stop'
                            and ('1 份报告' if eid == 1 else '晨间自测记录') in reply
                            and not re.search('重复上传|上次的清单|临床表现|另做检查|检查方法|还要复查|'
                                              '未测.{0,5}原因|为什么.{0,6}(?:未测|没测|没有测)|'
                                              r'是否.{0,4}注明|\d\s*mmol/L\s*是否一致', reply)
                            and (part == 'professional' or all(re.search(term, reply) for term in expect)))
                    results.append(passed)
                    stats = draft['metrics']
                    print(i+1, part, draft['mode'], passed, stats.get('total_ms'), stats.get('prompt_tokens'),
                          stats.get('completion_tokens'), json.dumps(reply, ensure_ascii=False), flush=True)
            assert not c.execute('SELECT 1 FROM assist_draft').fetchone()
            print('开发样例', sum(results), '/', len(results), flush=True)
            return all(results)
        finally:
            c.close()


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('size', choices=('7', '14', '35'))
    args = parser.parse_args()
    with inference(args.size) as (cfg, process, _):
        sys.exit(0 if run(cfg) else 1)
