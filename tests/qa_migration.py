"""V40 用基线代码创建 v9 完整双专科样本，模拟进程被中断，再校验升级、重建与独立恢复。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT))
import m5_baseline as baseline
from catalog import connect, j, scalar
import files
import knowledge
import qa_recovery
import qa_reindex
import workspace
from core import DOCTOR, Scope

# 该段只在提取的旧源码目录内启动，不从当前业务目录导入任何运行模块。
SEED = """
from pathlib import Path
import care,drafts,knowledge,model,workspace
from catalog import scalar
import m5_baseline as sample
assert workspace.SCHEMA_VERSION=='9'
c,s=sample.setup(Path.cwd())
with c:
    ref=sample.upload(s,'历史凭据','先查签发单位。另有附页时请一同核对。')
    base=dict(kind='experience',title='签发单位核对',body='回单留存先查签发单位。',
             applies='凭据清点',exceptions='章印模糊时另行复查',exclude='模糊',keywords='签发单位、回单留存',
             limits='仅核对原件',review=True,approved=True,source='虚构凭据说明',
             patient_title='原件提示',patient_source='凭据清点',patient_body='请保留签发单位信息。',
             program=s.enrollment(1)['program'], when='report',origin=dict(ref=ref,version=1,page=1))
    saved=knowledge.save_version(s,base)
    knowledge.save_version(s,dict(base,id=saved['id'],revision=saved['revision'],approved=False,
        review=False,body='原文待审新增备注，不能当作经验。'))
    care.end_care(s,dict(eid=2,state='已完成'))
    earlier=s.enrollment(2,False)
    assert care.join(s,dict(member=earlier['member'],ref=earlier['program'],ver=earlier['ver']))['eid']==3
d=drafts.create(s,dict(eid=1,todo=2,confirmed=True,request_id='old-draft',
        question='复查要带哪些材料？如何核对签发单位？'),model.disabled('private'))
assert any(x['ref']==str(saved['id']) for x in d['knowledge'])
with c:
    drafts.edit(s,dict(id=d['id'],eid=1,version=1,confirmed=True,reply='请带上门诊清单。',request_id='old-edit'))
assert scalar(c,'SELECT count(*) FROM draft_reference')>0
workspace.check_database(c)
c.close()
"""
FAIL_UPGRADE = """
import os,workspace
from pathlib import Path
real = workspace.upgrade_section
def interrupt(c,target):
    real(c,target)
    if str(target)==workspace.SCHEMA_VERSION:
        os._exit(41)
workspace.upgrade_section=interrupt
workspace.migrate(Path('qa-m5.sqlite3'))
"""
FAIL_INDEX = """
import os,qa_reindex
from pathlib import Path
def interrupt(phase,rows):
    if phase=='writing' and rows>=2:
        os._exit(42)
qa_reindex.rebuild(Path('qa-m5.sqlite3'),interrupt)
"""
ROLLBACK = """
from pathlib import Path
import workspace,drafts,knowledge
from core import DOCTOR, Scope
from catalog import connect
path=Path('qa-rollback.sqlite3')
workspace.migrate(path)
with connect(path) as c:
    assert workspace.schema_version(c)=='9'
    workspace.check_database(c)
    s=Scope(c,DOCTOR)
    assert drafts.detail(s,dict(eid=1,id=1))['reply']=='请带上门诊清单。'
    assert knowledge.select(s,s.enrollment(1),'签发单位',audience='patient')['refs'][0]['body']=='请保留签发单位信息。'
"""


def run_child(root,code,expected=0,legacy=False):
    path = [str(root if legacy else ROOT),str(HERE)]
    result = subprocess.run([sys.executable,'-IB','-c','import sys;sys.path[:0]='+repr(path)+'\n'+code],
                            cwd=root,timeout=50,env=dict(PATH=os.environ['PATH'], HOME=str(root),TMPDIR=str(root)),
                            text=True,capture_output=True)
    if result.returncode!=expected:
        raise RuntimeError(result.stderr[-1200:] or f'独立进程未在指定步骤退出，返回 {result.returncode}')


PRESERVE = ['member','enrollment','task','document','attachment','reading','todo','todo_action','followup_plan',
            'uploaded_library','asset','edition','page','knowledge_item','knowledge_version','knowledge_action',
            'assist_draft','assist_edit','assist_use','draft_reference','reuse_event','message','comparison',
            'comparison_review','program','version','stage','article_draft','assessment','write_receipt']


def snapshot(path):
    data = {}
    with closing(connect(path)) as c:
        workspace.check_database(c)
        for table in PRESERVE:
            count, m = 0,hashlib.sha256()
            for row in c.execute('SELECT * FROM '+table+' ORDER BY rowid'):
                count+=1
                m.update(j([('blob',hashlib.sha256(v).hexdigest()) if isinstance(v,bytes) else v
                            for v in row]).encode())
            data[table]=(count,m.hexdigest())
    return data


def verify(c):
    import drafts
    s=Scope(c,DOCTOR)
    assert workspace.schema_version(c)==workspace.SCHEMA_VERSION
    assert scalar(c,'SELECT count(*) FROM kb_version')==1
    assert scalar(c,'SELECT count(*) FROM wiki_scan')==1
    assert scalar(c,'SELECT count(*) FROM wiki_entry')==1
    version=files.version_info(c,scalar(c,'SELECT ref FROM uploaded_library'),1)
    assert files.original(c,version)[1].decode()=='先查签发单位。另有附页时请一同核对。'
    assert not scalar(c,"SELECT count(*) FROM chunks WHERE instr(body,'原文待审新增备注')")
    patient=lambda q: knowledge.select(s,s.enrollment(1),q,audience='patient')['refs']
    assert patient('回单留存')[0]['body']=='请保留签发单位信息。'
    assert not patient('签发单位模糊')
    assert not knowledge.select(s,s.enrollment(3),'签发单位',audience='patient')['refs']
    assert s.enrollment(2,False)['member']==s.enrollment(3)['member']
    assert not drafts.listing(s,dict(eid=3))
    assert drafts.detail(s,dict(eid=1,id=1))['reply']=='请带上门诊清单。'
    assert scalar(c,'SELECT count(*) FROM draft_reference WHERE version=1')>0
    assert not scalar(c,'PRAGMA foreign_key_check')


def exercise(destination=None):
    with tempfile.TemporaryDirectory(prefix='qa-m5-migration-') as folder:
        root = Path(folder)
        baseline.checkout(root)
        live=root/'qa-m5.sqlite3'
        restored=root/'qa-recovered.sqlite3'
        run_child(root,SEED,legacy=True)
        before=snapshot(live)
        run_child(root,FAIL_UPGRADE,41)
        assert snapshot(live)==before
        with closing(connect(live)) as c:
            assert workspace.schema_version(c)=='9'
        workspace.migrate(live)
        assert snapshot(live)==before
        backups=list(root.glob('*.v9-*.sqlite3'))
        assert len(backups)>=2
        for backup in backups:
            assert snapshot(backup)==before and backup.stat().st_mode & 0o777==0o600
        old=root/'qa-rollback.sqlite3'
        with backups[0].open('rb') as archived, old.open('xb') as target:
            shutil.copyfileobj(archived,target)
        old.chmod(0o600)
        run_child(root,ROLLBACK,legacy=True)
        assert snapshot(old)==before
        workspace.migrate(live)
        assert snapshot(live)==before
        with closing(connect(live)) as c:
            verify(c)
            prior=list(c.execute('SELECT * FROM chunks ORDER BY rowid'))
        run_child(root,FAIL_INDEX,42)
        assert snapshot(live)==before
        with closing(connect(live)) as c:
            assert list(c.execute('SELECT * FROM chunks ORDER BY rowid'))==prior
        first=qa_reindex.rebuild(live)
        assert first['resumed']==first['documents'] and snapshot(live)==before
        again=qa_reindex.rebuild(live)
        assert first['sha256']==again['sha256']
        with closing(connect(live)) as c:
            verify(c)
        counts=qa_recovery.copy_verified(live,restored)
        assert snapshot(restored)==before and snapshot(live)==before
        with closing(connect(restored)) as c:
            verify(c)
            assert not scalar(c,'SELECT count(*) FROM device_binding WHERE revoked IS NULL')
            assert not scalar(c,'SELECT count(*) FROM sessions')
            assert not restored.with_suffix('.config').exists()
        if destination is not None:
            qa_recovery.copy_verified(restored,destination)
            assert snapshot(destination)==before
        return dict(baseline=baseline.BASE[:7],schema=workspace.SCHEMA_VERSION,backups=len(backups),
                    checked_tables=len(before),counts=counts,records={k:before[k][0] for k in
                      ('task','uploaded_library','knowledge_version','draft_reference','reading')},index=first)


if __name__=='__main__':
    os.umask(0o077)
    print(json.dumps(exercise(),ensure_ascii=False,indent=2))
