"""V41 专用。只从独立素材构建原始病例，业务过程不知道题目和评分要求。"""
import base64
from contextlib import closing, contextmanager
import csv
import datetime
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import care
import core
import course
import followup
import knowledge
import library
import programs
import qa_demo
import workspace
from catalog import connect, scalar
from core import DOCTOR, Scope, day

DATA = Path(__file__).with_name('acceptance')
# 只固定虚构业务时钟，真实服务、预算与耗时一律使用实际时间。
FIXED = datetime.datetime(2026,12,29,12,0,0,tzinfo=core.ZONE)


class ClinicalDay(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED.astimezone(tz) if tz is not None else FIXED.replace(tzinfo=None)


@contextmanager
def fixed():
    calendar = SimpleNamespace(**{**vars(datetime),'datetime':ClinicalDay})
    with patch.object(core,'dt',calendar):
        yield


def checked(name):
    hashes = {filename:digest for digest,filename in
              (line.split() for line in (DATA/'SHA256SUMS').read_text().splitlines())}
    content=(DATA/name).read_bytes()
    if hashlib.sha256(content).hexdigest()!=hashes[name]:
        raise ValueError('保留材料校验失败')
    return content.decode()


def questions():
    # 评分字段只由另一个离线程序读取。推理请求从来不包含编号、入口或组别。
    return [dict(zip(('id','entry','question','alternate'), row[:4]))
            for row in list(csv.reader(io.StringIO(checked('exam.tsv')),delimiter='\t'))[1:]]


def materials():
    return json.loads(checked('sources.json'))


def manuscript(document):
    return '\n\n'.join('## '+title+'\n\n'+body for title,body in document['sections'])


def file_upload(doc, document):
    return library.upload(doc,dict(name=document['title']+'.txt',
                          data=base64.b64encode(manuscript(document).encode()).decode()))['ref']


def register(doc, specialty, case):
    c=doc.db
    title={'T':'胸外科','E':'内分泌'}[specialty]
    plan=programs.save_program(doc,dict(title=title+'随访',disease=title+'（虚构）',description='虚构病例',
            stages=[dict(title='回顾随访',body='医生核对本次随访记录。')]))
    if 'field' in case:
        programs.save_metrics(doc,dict(ref=plan['ref'],metrics=[
             dict(key='metric',type='number',label=case['field'],enabled=1,unit=case['unit'],position=1)]))
    user,cookie=qa_demo.register(doc,plan,case['name'],case['phone'])
    eid=user['eid']
    args=dict(kind='report') if 'file' in case else dict(kind='monitor',fields=course.monitor_fields(doc,dict(eid=eid)))
    task=followup.create(doc,dict(eid=eid,title=case['task'],due=day(),confirmed=True,**args))
    followup.change_link(doc,dict(id=task['link_id'],action='forwarded'))
    token=task['link'].split('/')[-1]
    submission=dict(token=token,request_id='receipt-'+specialty)
    if 'file' in case:
        attachment=followup.public_task(c,'task-upload',dict(token=token,name=case['file'],
                      data=base64.b64encode(qa_demo.sample_pdf(day(-2))).decode()),cookie)
        submission.update(files=[attachment['id']],file_dates={str(attachment['id']):day(-2)})
    else:
        submission['readings']=[dict(key='metric',observed=day(i-3)+'T21:00',value=value,
                                      missing='' if value else case['missing'])
                                for i,value in enumerate(['',*case['values']])]
    followup.public_task(c,'task-submit',submission,cookie)
    todo=scalar(c,'SELECT id FROM todo WHERE eid=? AND task=?',eid,task['id'])
    if 'field' in case:
        item=course.series(c,eid)[0]
        assert item['value']==case['values'][-1]
        course.review(doc,dict(id=item['id'],eid=eid,value=case['corrected'],basis='对照提交记录',
                    request_id='verify-'+specialty,confirmed=True))
    care.confirm_note(doc,dict(eid=eid,todo=todo,occurred=day(),content=case['note'],basis=case['source'],
                     request_id='verify-note-'+specialty,confirmed=True))
    return dict(eid=eid,todo=todo,program=plan['ref'])


def sources(doc, data, group, program):
    def save(num, fields, **more):
        title,body,keywords,exclude=fields
        return knowledge.save(doc,dict(request_id=f'qa-{group}-{num}',confirmed=True,review=True,
                  title=title,body=body,source=title,keywords=keywords,program=program,exclude=exclude,
                  exceptions=exclude,applies='本专科随访时核对',limits='只用于沟通核对',**more))['id']
    public=data['public'][group]
    shared=save(0,public,kind='standard',approved=True,patient_title=public[0],patient_body=public[1],
                patient_source=public[0])
    experience=[save(i,x,kind='experience') for i,x in enumerate(data['experience'][group],1)]
    ref=file_upload(doc,data['documents'][group])
    return dict(ref=ref,shared=shared,experience=experience)


def prepare(folder):
    """所有模型复用同一对静态快照。起草在反馈前，其余问题在反馈与办结后。"""
    root=Path(folder)
    before,after=root/'qa-pending.sqlite3', root/'qa-finished.sqlite3'
    if before.exists() or after.exists():
        raise FileExistsError('须使用全新目录')
    data=materials()
    with fixed(),patch.object(workspace,'CATALOG',root/'absent.sqlite3'):
        workspace.initialize(before,'empty')
        with closing(connect(before)) as c:
            doc=Scope(c,DOCTOR)
            ids={}
            with c:
                for group,case in data['cases'].items():
                    record=register(doc,group,case)
                    ids[group]={**record,**sources(doc,data,group,record['program'])}
            workspace.check_database(c)
            assert not scalar(c,"SELECT count(*) FROM todo_action WHERE kind='public_reply'")
            with closing(connect(after)) as saved:
                c.backup(saved)
        with closing(connect(after)) as c,c:
            for group,case in data['cases'].items():
                qa_demo.received(Scope(c,DOCTOR),ids[group]['todo'],case['reply'],case['plan'],case['days'])
            workspace.check_database(c)
        return ids


@contextmanager
def actor(folder, before=False):
    path=Path(folder)/('qa-pending.sqlite3' if before else 'qa-finished.sqlite3')
    if not path.is_file():
        raise FileNotFoundError(path)
    with fixed(),closing(connect(':memory:')) as isolated:
        with closing(connect(path)) as master:
            master.backup(isolated)
        yield Scope(isolated,DOCTOR)
