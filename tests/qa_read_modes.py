"""V41 定位对照。旧算法只在基线目录运行，完整原文为同一库中两份材料，不按评分位置挑选。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from budgets import READ, timed
from catalog import j
from core import require
import grounding
import m5_baseline
import qa_exam_data as data


OLD = r"""
import base64, json, sys
from pathlib import Path
from unittest.mock import patch
import library, workspace, evidence
from core import DOCTOR, Scope
from lookup import Trace

payload=json.load(sys.stdin)
with patch.object(workspace,'CATALOG',Path.cwd()/'absent.sqlite3'):
    c=workspace.memory('empty')
s=Scope(c,DOCTOR)
for title, body in payload['books']:
    library.upload(s,dict(name=title+'.txt',data=base64.b64encode(body.encode()).decode()))
out=[]
for q, tools in payload['items']:
    trace=Trace()
    messages,refs=evidence.prepare(s,None,q,tools=tools,trace=trace)
    items=json.loads(messages[-1]['content'])['当前资料']['参考摘录']
    content=[]
    if isinstance(items,list):
        for ref,item in zip(refs,items):
            if ref['kind']=='literature':
                content.append(dict(title=ref['title'],version=ref['version'],place=ref['place'],body=item['正文']))
    out.append([content,[x['name'] for x in trace.calls]])
print(json.dumps(out))
c.close()
"""


def old(inputs):
    docs=data.materials()['documents']
    books=[(x['title'],data.manuscript(x)) for x in docs.values()]
    with tempfile.TemporaryDirectory(prefix='qa-read-v9-') as root:
        m5_baseline.checkout(root)
        reply=subprocess.run([sys.executable,'-B','-s','-E','-c',OLD],cwd=root,timeout=60,
                             input=j(dict(books=books,items=inputs)),text=True,stdout=subprocess.PIPE,check=True)
        return json.loads(reply.stdout)


def complete():
    all_rows=[]
    for doc in data.materials()['documents'].values():
        for number,(heading,body) in enumerate(doc['sections'],1):
            all_rows.append(dict(title=doc['title'],version=1,place='1',section=number,path=heading,
                                 body='## '+heading+'\n\n'+body))
    return all_rows


@timed(READ)
def compare(q, references, cfg):
    records=[]
    for r in references:
        label=f"{r['title']} v{r['version']} · 页区 {r['place']}"
        if r.get('path'):
            label+=' · '+r['path']
        records.append(dict(来源=label,正文=r['body']))
    require(sum(len(x['正文']) for x in records)<=READ.rounds[1],'完整原文超过冻结的正文预算')
    highlights,metrics,reason=grounding.focus(q,records,cfg)
    result=grounding.excerpts(records,highlights,q,metrics.get('coverage'))
    return dict(answer='\n\n'.join(result),refs=references,selected=highlights,metrics=metrics,
                reason=reason,mode='grounded' if highlights else 'none')
