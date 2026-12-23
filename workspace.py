import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from catalog import CATALOG, HERE, ROOT, RUNTIME, connect, j, read, scalar, setup
from programs import save_program
from care import EXPERIENCE, add_member, dispatch, join, submission
from core import ARCHIVE_PROGRAM, DEMO_MOBILE, DOCTOR, Scope, phone_owner

SCHEMA_VERSION = '1'


def demo_scopes(c):
    return Scope(c, DOCTOR), Scope(c, phone_owner(DEMO_MOBILE))


def create_case(c, program):
    _, p = demo_scopes(c)
    mid = add_member(p, {'name': '虚构成员小桥', 'mrn': 'LOCAL-DEMO-01', 'sex': '其他'})['id']
    return join(p, {'member': mid, **program})['eid']


def example_dispatch(s, eid):
    return dispatch(s, {**EXPERIENCE, 'eid': eid, 'kind': 'survey', 'confirmed': True})['id']


def load_journey(c, eid):
    observed = read(ROOT / 'case/previous-doctor.json')
    c.execute('UPDATE enrollment SET stage=1,snapshot=1 WHERE id=? AND program=? AND ver=1', (eid, ARCHIVE_PROGRAM))
    c.executemany('INSERT INTO decision(eid,title,reason,basis) VALUES(?,?,?,?)',
                  [(eid, title, reason, basis) for title, reason, basis in observed['decisions']])
    c.execute("UPDATE job SET details=? WHERE eid=? AND kind='旅程更新'",
              (j({'来源': '虚构成员旅程', '旅程版本': 'v7', '关键信息': 4, '已溯源': 4,
                  '说明': '阶段与推荐来自预设资料，问卷结果不改变阶段。'}), eid))
    c.execute('DELETE FROM notice WHERE eid=?', (eid,))


def populate(c, initial):
    if initial not in ('empty', 'joined', 'pending', 'answered'):
        raise ValueError(initial)
    imported = CATALOG.is_file()
    if imported:
        with closing(sqlite3.connect(CATALOG.as_uri() + '?mode=ro', uri=True)) as source:
            source.backup(c)
    else:
        setup(c)
    c.executescript((HERE / 'schema.sql').read_text(encoding='utf-8'))
    with c:
        c.executemany('INSERT INTO meta VALUES(?,?)', [('schema', SCHEMA_VERSION), ('initial', initial)])
        doc, patient = demo_scopes(c)
        if imported:
            program = {'ref': ARCHIVE_PROGRAM, 'ver': 1}
        else:
            program = save_program(doc, {
                'title': '随桥 · 随访体验', 'disease': '虚构演示',
                'description': '医生派发问卷，患者提交后可在两端查看记录。',
                'stages': [{'title': '首次随访', 'body': '# 随访安排\n请在任务中填写体验问卷，反馈文字是否清晰。'}],
            })
        if initial == 'empty':
            return
        eid = create_case(c, program)
        if initial in ('pending', 'answered'):
            tid = example_dispatch(doc, eid)
            if initial == 'answered':
                submission(patient, {'id': tid, 'answers': {'q1': 0}})
                if imported:
                    load_journey(c, eid)


def memory(initial='answered'):
    c = connect(':memory:')
    populate(c, initial)
    return c


def initialize(path, initial='answered'):
    path = Path(path)
    if path.resolve() == CATALOG.resolve():
        raise ValueError('请使用独立的工作数据库')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / 'working.sqlite3'
            with closing(connect(tmp)) as c:
                populate(c, initial)
                if scalar(c, 'PRAGMA integrity_check') != 'ok':
                    raise RuntimeError('工作数据库校验失败')
            tmp.chmod(0o600)
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
    with closing(connect(path)) as c:
        if scalar(c, "SELECT value FROM meta WHERE key='schema'") != SCHEMA_VERSION:
            raise RuntimeError('本地库版本不匹配，请保留旧库并选择新的工作库名')
        c.execute('PRAGMA journal_mode=WAL')
    return path


def working_path(name='main'):
    if not name or not all(ch.isalnum() or ch in '-_' for ch in name):
        raise ValueError('工作库名请用字母、数字、横线或下划线')
    return RUNTIME / (name + '.sqlite3')
