"""在独立 qa- 演练库重建可再生的全文索引。中断后沿用已校验的定位词，不改业务原文和审批。"""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

import catalog
from core import DOCTOR
import qa_recovery
import workspace

FORMAT = 'carespan-fts5-v1'
APPLICATION = 0x43534654


def documents(c):
    """只认业务表。覆盖在用版本和题面，不把未启用手稿、停用文件或未审草稿混入。"""
    yield from c.execute("""SELECT 'stage',p.ref,p.current,s.title,cast(s.position AS text),s.body
        FROM program p JOIN stage s ON p.ref=s.ref AND p.current=s.ver ORDER BY p.ref,s.position""")
    yield from c.execute("""SELECT a.kind,a.ref,a.current,a.title,'1',e.content
        FROM asset a JOIN edition e ON a.ref=e.ref AND a.current=e.ver
        WHERE (a.kind='article' AND a.state='已发布') OR (a.kind='scale' AND a.state='启用')
        ORDER BY a.kind,a.ref""")
    yield from c.execute("""SELECT 'literature',a.ref,a.current,v.title,cast(p.page AS text),p.body
        FROM asset a JOIN kb_file f ON f.ref=a.ref AND f.owner=? AND NOT f.disabled
        JOIN kb_version v ON v.ref=f.ref AND v.version=a.current AND v.state IN ('可查阅','部分可读')
        JOIN kb_page p ON p.ref=v.ref AND p.version=v.version
        WHERE a.kind='literature' AND a.state IN ('已就绪','部分可读') ORDER BY a.ref,p.page""",(DOCTOR,))
    yield from c.execute("""SELECT 'personal',cast(i.id AS text),i.active,v.title,'1',
        coalesce(json_extract(v.scope,'$.keywords'),'') || char(10) || v.body
        FROM knowledge_item i JOIN knowledge_version v ON i.id=v.item AND i.active=v.version
        WHERE i.owner=? AND v.reviewer IS NOT NULL ORDER BY i.id""",(DOCTOR,))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def checkpoint(path):
    return path.with_name(path.name+'.reindex.sqlite3')


@contextmanager
def progress(path):
    """续跑文件只含位置词，以库外文件保存，导出的目录、备份和服务器均不会读取它。"""
    path = checkpoint(path)
    old = os.path.lexists(path)
    if not old:
        os.close(os.open(path,os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600))
    prev = path.lstat()
    if (not stat.S_ISREG(prev.st_mode) or prev.st_nlink!=1 or
            (os.name=='posix' and (prev.st_uid!=os.getuid() or prev.st_mode & 0o077))):
        raise ValueError('续跑文件不安全，请另取独立演练库。')
    with closing(sqlite3.connect(path,timeout=5)) as step:
        step.execute('PRAGMA trusted_schema=OFF')
        if not old:
            step.execute(f'PRAGMA application_id={APPLICATION}')
            step.execute('CREATE TABLE completed(key TEXT PRIMARY KEY,encoded TEXT,checksum TEXT)')
            step.commit()
        if (catalog.scalar(step,'PRAGMA application_id')!=APPLICATION or
                list(step.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")) !=
                [('table','completed')]):
            raise ValueError('目标旁存在未知文件，请另取独立演练库。')
        yield step
    if os.path.samestat(prev,path.lstat()):
        path.unlink()


def encode(step, item, *, existing=False):
    kind,ref,version,title,place,body = item
    key = digest(catalog.j([FORMAT,kind,ref,version,title,place,body]))
    cached = step.execute('SELECT encoded,checksum FROM completed WHERE key=?',(key,)).fetchone()
    parts = list(catalog.index_parts(body))
    hit = cached and digest(key + cached[0])==cached[1]
    if hit:
        tokens = json.loads(cached[0])
        hit = isinstance(tokens,list) and len(tokens)==len(parts) and all(isinstance(t,str) for t in tokens)
    if not hit:
        if existing:
            raise RuntimeError('业务资料或续跑文件有变化，请重新运行。')
        tokens = [catalog.index_tokens(title, part) for part in parts]
        data = catalog.j(tokens)
        with step:
            step.execute('INSERT OR REPLACE INTO completed VALUES(?,?,?)',(key,data,digest(key+data)))
    values = [(word,kind,ref,version,title,place,part) for part,word in zip(parts,tokens)]
    return key,values,bool(hit)


def rebuild(path, notify=lambda phase, n: None):
    """分段暂存，重新取证，事务内切换。旧索引在所有校验通过前对外保持可见。"""
    path = Path(path)
    qa_recovery.check_name(path)
    if (not path.is_file() or path.stat().st_nlink!=1 or
            (workspace.CATALOG.exists() and path.samefile(workspace.CATALOG))):
        raise ValueError('只允许已有的独立虚构工作库')
    prepared = []
    total = reused = 0
    with closing(catalog.connect(path)) as c:
        if workspace.schema_version(c)!=workspace.SCHEMA_VERSION:
            raise ValueError('请先在演练副本上完成升级')
        workspace.check_database(c)
        with progress(path) as step:
            for row in documents(c):
                key,values,hit = encode(step,row)
                prepared.append(key)
                reused += int(hit)
                total += len(values)
                notify('prepared',len(prepared))
            notify('ready',total)
            with c:
                c.execute('BEGIN IMMEDIATE')
                current = [digest(catalog.j([FORMAT,*row])) for row in documents(c)]
                if current!=prepared:
                    raise RuntimeError('重建期间业务资料有更新，请重试。')
                c.execute('DELETE FROM chunks')
                written = 0
                fingerprint = hashlib.sha256()
                for row in documents(c):
                    _, values, _ = encode(step,row,existing=True)
                    c.executemany('INSERT INTO chunks VALUES(?,?,?,?,?,?,?)',values)
                    for record in values:
                        fingerprint.update(catalog.j(record).encode())
                    written += len(values)
                    notify('writing',written)
                saved = hashlib.sha256()
                count = 0
                for record in c.execute('SELECT * FROM chunks ORDER BY rowid'):
                    saved.update(catalog.j(list(record)).encode())
                    count+=1
                if (total,written,fingerprint.digest())!=(count,count,saved.digest()):
                    raise RuntimeError('索引条数或源位置不匹配。')
                c.execute("INSERT INTO chunks(chunks) VALUES('integrity-check')")
                workspace.check_database(c)
                notify('verified',count)
    return dict(documents=len(prepared),resumed=reused,entries=total,sha256=saved.hexdigest())


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name',help='现有虚构演练库名称，须以 qa- 开头')
    args=parser.parse_args()
    print(catalog.j(rebuild(workspace.working_path(args.name))))
