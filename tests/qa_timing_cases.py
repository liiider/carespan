"""与独立题集分开的十对虚构病例。两种办理方式交替，辅助草稿均须来自选中环境。"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import j
from core import DOCTOR, Scope, require
import draft_context
import model
import qa_exam
import qa_exam_data as clinical
from qa_inference import inference
from qa_review import citation
import workspace

TOPICS=(
  ('寄存回单','领用回单','请告知收件状态，向对方问清是否还有另一张凭据。'),
  ('联系记录','签收凭证','写一句收件回复，再询问是否需要核对原件。'),
  ('预约登记表','门诊登记表','请说明只收到了资料，提醒对方核实扫码页的清晰度。'),
  ('信息核对单','资料登记单','请说明本次登记情况，询问能否补充第二联。'),
  ('缴费票据','收款凭证','简要确认收件，另问是否一并保留了电子版。'),
  ('步行时长','散步时长','请核对记录的两个时点，追问未记录当天的情况。'),
  ('午休时长','小睡时长','请核对已经订正的条目，提醒对方确认原单位。'),
  ('阅读时长','书写时长','请分别说明有记录和未记录的情况，不推断原因。'),
  ('整理时长','归档时长','请按时间先后核对两个记录，标明哪次已订正。'),
  ('学习时长','练习时长','请说明已收到记录，询问是否需要再次校对计量单位。'),
)


def build(i,side,cfg=None):
    group='T' if i<5 else 'E'
    title,question=TOPICS[i][side],TOPICS[i][2]
    case=dict(name='演练甲' if side==0 else '演练乙',phone=f'1300010{i:03d}{side}',source=title,task=title)
    if group=='T':
        case.update(file=title+'.pdf',note='只核对过一张表的封面，其余信息待核实。')
    else:
        n=15+i*2+side
        case.update(field=title,values=[str(n),str(n+4)],corrected=str(n+2),
                    unit='分钟',missing='当天未带记录本',note='已核对后一次时长，按记录本上的数值订正。')
    with tempfile.TemporaryDirectory(prefix='qa-timing-') as tmp,clinical.fixed(),\
            patch.object(workspace,'CATALOG',Path(tmp)/'absent.sqlite3'),closing(workspace.memory('empty')) as c:
        doc=Scope(c,DOCTOR)
        with c:
            record=clinical.register(doc,group,case)
        view=draft_context.collect(doc,record['eid'],record['todo'],question)
        job=dict(id=i+1,question=question,mode='manual',business=[citation(x) for x in view['sources']])
        if cfg:
            result=draft_context.generate(doc,record['eid'],view,cfg)
            job.update(mode=result['mode'],initial=result['reply'],metrics=result['metrics'])
        return job


def prepare(root,size):
    meta=qa_exam.manifest(root)
    require(meta['runtime']==qa_exam.sources_digest(),'请使用与盲评相同的提交')
    target=root/('timing-'+size+'.json')
    require(not target.exists(),'该档位计时材料已存在')
    with tempfile.TemporaryDirectory(prefix='qa-trial-') as tmp,inference(size) as (raw,process,_):
        path=Path(tmp)/'qa-model.sqlite3'
        model.save_settings(raw,path,'private')
        cfg=model.demo_configuration(db_path=path,deployment_mode='private')
        pairs=[]
        for i in range(len(TOPICS)):
            side=secrets.randbits(1)
            manual=build(i,side)
            process.ensure_running()
            draft=build(i,1-side,cfg)
            process.ensure_running()
            require(len(manual['business'])==len(draft['business']),'配对记录条数不同')
            pairs.append(dict(manual=manual,assisted=draft))
            print(i+1,draft['mode'],draft['metrics'].get('total_ms','—'),flush=True)
        qa_exam.save(target,dict(model=cfg['model'],code=meta['code'],pairs=pairs))
        print('完整模型草稿',sum(x['assisted']['mode']=='private' for x in pairs),'/',len(pairs),flush=True)


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('size',choices=qa_exam.SIZES)
    args=parser.parse_args()
    prepare(qa_exam.folder(args.name),args.size)
