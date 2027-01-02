import json
import os
import sqlite3
import tempfile
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

from catalog import CATALOG, HERE, ROOT, RUNTIME, connect, j, read, scalar, setup
from programs import save_program
from care import EXPERIENCE, add_member, dispatch, join, submission
from core import ARCHIVE_PROGRAM, DEMO_MOBILE, DOCTOR, DOCTOR_DEFAULTS, Scope, member_code, phone_owner, stamp

SCHEMA_VERSION = '14'
SNAPSHOT = {'来源': '虚构成员旅程', '旅程版本': 'v7', '关键信息': 4, '已溯源': 4,
            '说明': '阶段与推荐来自预设资料，问卷结果不改变阶段。'}
PROTECTED = ('member', 'enrollment', 'task', 'document', 'attachment', 'conversation', 'message', 'notice',
             'action_request', 'decision', 'assessment', 'job', 'observation', 'article_draft', 'uploaded_library',
             'program', 'version', 'stage', 'metric', 'asset', 'edition', 'page', 'source')


def save_journey(c, eid, info, updated):
    c.execute("""INSERT INTO journey_state(eid,version,source,key_info,traced,plan,note,updated)
                 VALUES(?,?,?,?,?,?,?,?)""",
              (eid, info.get('旅程版本'), info.get('来源'), info.get('关键信息', 0), info.get('已溯源', 0),
               info.get('个人随访安排'), info.get('说明'), updated))


def recover_journeys(c):
    saved = set()
    snapshots = dict(c.execute('SELECT id,started FROM enrollment WHERE snapshot=1'))
    for eid, created, raw in c.execute("""SELECT eid,created,details FROM job
            WHERE kind='旅程更新' AND eid IS NOT NULL AND (state='完成' OR state IS NULL)
            ORDER BY created DESC,id DESC"""):
        if eid in saved:
            continue
        try:
            info = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(info, dict):
            continue
        fields = {k: v for k, v in info.items() if isinstance(v, str) and v.strip()}
        if not ('旅程版本' in fields or '个人随访安排' in fields):
            continue
        for key in ('关键信息', '已溯源'):
            if type(info.get(key)) is int and 0 <= info[key] <= 2**63 - 1:
                fields[key] = info[key]
        if eid in snapshots and fields.get('旅程版本', SNAPSHOT['旅程版本']) == SNAPSHOT['旅程版本']:
            fields = {**SNAPSHOT, **fields}
        save_journey(c, eid, fields, created)
        saved.add(eid)
    for eid, started in snapshots.items():
        if eid not in saved:
            save_journey(c, eid, SNAPSHOT, started)


def check_database(c):
    if scalar(c, 'PRAGMA integrity_check') != 'ok' or c.execute('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('工作数据库完整性或外键校验失败')


def schema_version(c):
    version = scalar(c, "SELECT value FROM meta WHERE key='schema'")
    if version not in {str(x) for x in range(1, int(SCHEMA_VERSION) + 1)}:
        raise RuntimeError('本地库版本不匹配，请保留旧库并选择新的工作库名')
    return version


def upgrade_v2(c):
    c.execute('ALTER TABLE notice ADD COLUMN task INTEGER REFERENCES task')
    c.execute('ALTER TABLE task ADD COLUMN terminated TEXT')
    c.execute('ALTER TABLE task ADD COLUMN termination_reason TEXT')
    c.execute("""CREATE TABLE journey_state(eid INTEGER PRIMARY KEY REFERENCES enrollment ON DELETE CASCADE,
        version TEXT,source TEXT,key_info INTEGER DEFAULT 0,traced INTEGER DEFAULT 0,plan TEXT,note TEXT,updated TEXT)""")
    c.execute("""UPDATE task SET (terminated,termination_reason)=(
                 SELECT ended,'随入组终止（'||state||'）' FROM enrollment WHERE id=task.eid)
                 WHERE submitted IS NULL AND eid IN (SELECT id FROM enrollment WHERE state!='在管')""")
    recover_journeys(c)
    c.execute("UPDATE meta SET value='2' WHERE key='schema'")


def upgrade_v3(c):
    # 与新库共用结构。逐条执行，避免 executescript 隐式提交。
    ddl = (HERE / 'schema.sql').read_text(encoding='utf-8').split('-- v3 identity')[1].split('-- v4 followup')[0]
    sequence = scalar(c, "SELECT seq FROM sqlite_sequence WHERE name='member'") or 0
    c.execute('CREATE TEMP TABLE old_member AS SELECT * FROM member')
    c.execute('DROP TABLE member')
    for statement in ddl.split(';'):
        if statement.strip():
            c.execute(statement)
    for row in c.execute('SELECT id,family,name,mrn,sex,birth,phone,created FROM old_member'):
        c.execute('INSERT INTO member VALUES(?,?,?,?,?,?,?,?,?)', (*row, member_code(c)))
    c.execute('DROP TABLE temp.old_member')
    c.execute("DELETE FROM sqlite_sequence WHERE name='member'")
    c.execute("INSERT INTO sqlite_sequence VALUES('member',?)", (sequence,))
    c.executemany('INSERT OR IGNORE INTO meta VALUES(?,?)', DOCTOR_DEFAULTS.items())
    c.execute("UPDATE meta SET value='3' WHERE key='schema'")


def upgrade_v4(c):
    schema = (HERE / 'schema.sql').read_text(encoding='utf-8')
    # 旧 UNIQUE(task,kind) 会拒绝同次提交的第二份报告。其他来源仍按任务去重。
    seq = scalar(c, "SELECT seq FROM sqlite_sequence WHERE name='document'") or 0
    c.execute('CREATE TEMP TABLE old_document AS SELECT * FROM document')
    c.execute('DROP TABLE document')
    for statement in schema.split(';'):
        if statement.strip().startswith(('CREATE TABLE document(', 'CREATE UNIQUE INDEX task_source ',
                                         'CREATE INDEX doc_eid ')):
            c.execute(statement)
    c.execute('INSERT INTO document SELECT * FROM temp.old_document')
    c.execute('DROP TABLE temp.old_document')
    c.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='document'", (seq,))
    for statement in schema.split('-- v4 followup')[1].split('-- v5 course')[0].split(';'):
        if statement.strip():
            c.execute(statement)
    c.execute("UPDATE meta SET value='4' WHERE key='schema'")


def upgrade_section(c, version):
    schema = (HERE / 'schema.sql').read_text(encoding='utf-8')
    section = schema.split(f'-- v{version} ')[1].partition('\n')[2].split('-- v' + str(version+1) + ' ')[0]
    for statement in section.split(';'):
        if statement.strip():
            c.execute(statement)
    if version == 8:
        for rid, basis in c.execute('SELECT id,basis FROM assist_draft'):
            for ref in json.loads(basis)['knowledge']:
                c.execute('INSERT INTO draft_reference VALUES(?,?,?)', (rid, ref['ref'], ref['version']))
    if version == 10:
        import files
        files.import_legacy(c)
    if version == 11:
        import wiki
        wiki.initialize(c)
    c.execute("UPDATE meta SET value=? WHERE key='schema'", (str(version),))


def upgrade_v12(c):
    upgrade_section(c, 12)


def upgrade(c):
    version = schema_version(c)
    if version == SCHEMA_VERSION:
        return
    c.execute('SAVEPOINT upgrade_schema')
    deferred = scalar(c, 'PRAGMA defer_foreign_keys')
    try:
        check_database(c)
        if version == '1':
            upgrade_v2(c)
        # 重建父表时延后检查引用，直到所有原主键已还原。
        c.execute('PRAGMA defer_foreign_keys=ON')
        if version in ('1', '2'):
            upgrade_v3(c)
        if int(version) < 4:
            upgrade_v4(c)
        for target in range(max(5, int(version) + 1), 12):
            upgrade_section(c, target)
        if int(version) < 12:
            upgrade_v12(c)
        for target in range(max(13, int(version)+1), int(SCHEMA_VERSION)+1):
            upgrade_section(c, target)
        check_database(c)
    except BaseException:
        c.execute('ROLLBACK TO upgrade_schema')
        raise
    finally:
        if not deferred:
            c.execute('PRAGMA defer_foreign_keys=OFF')
        c.execute('RELEASE upgrade_schema')


def compare_originals(original, upgraded):
    # 逐行核对旧列，涵盖主键、归属、派发快照、会话及二进制原件。缺行和多行也会失败。
    version = schema_version(original)
    tables = PROTECTED + ('sessions', 'challenge')
    if version != '1':
        tables += ('journey_state',)
    if int(version) >= 3:
        tables += ('invite', 'invite_receipt', 'device_binding')
    if int(version) >= 4:
        tables += ('task_link', 'staged_file', 'handoff', 'followup_plan', 'todo', 'todo_action')
    if int(version) >= 5:
        tables += ('document_detail', 'reading', 'write_receipt')
    if int(version) >= 6:
        tables += ('knowledge_item', 'knowledge_version', 'knowledge_action')
    if int(version) >= 7:
        tables += ('assist_draft', 'assist_edit', 'assist_use', 'reading_candidate')
    if int(version) >= 8:
        tables += ('reuse_event', 'comparison', 'comparison_review', 'draft_reference')
    if int(version) >= 10:
        tables += ('kb_file', 'kb_version', 'kb_page', 'kb_job', 'kb_change')
    if int(version) >= 11:
        tables += ('wiki_topic','wiki_scan','wiki_entry','wiki_impact','wiki_action','knowledge_proposal')
    if int(version) >= 12:
        tables += ('attachment_extract','work_artifact')
    if int(version) >= 13:
        tables += ('metric_template','attachment_envelope')
    for table in tables:
        before = original.execute(f'SELECT * FROM {table} ORDER BY rowid')
        columns = ','.join('"' + field[0].replace('"', '""') + '"' for field in before.description)
        after = upgraded.execute(f'SELECT {columns} FROM {table} ORDER BY rowid')
        if any(a != b for a, b in zip_longest(before, after)):
            raise RuntimeError(f'迁移前后 {table} 的记录不一致')


def migrate(path):
    path = Path(path)
    if not path.is_file() or (CATALOG.is_file() and path.samefile(CATALOG)):
        raise ValueError('请使用已有的独立工作数据库')
    with closing(connect(path)) as c, c:
        if schema_version(c) == SCHEMA_VERSION:
            return
        c.execute('BEGIN IMMEDIATE')
        if schema_version(c) == SCHEMA_VERSION:
            return
        # 锁住写入后从另一只读连接备份，包含 WAL 内已提交的记录。切勿直接拷贝或替换主文件。
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / 'original.sqlite3'
            source = path.resolve().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(source, uri=True)) as src, closing(connect(tmp)) as backup:
                src.backup(backup)
                check_database(backup)
            tmp.chmod(0o600)
            os.link(tmp, path.with_name(f'{path.name}.v{schema_version(c)}-{Path(folder).name}.sqlite3'))
            with closing(connect(tmp)) as backup:
                upgrade(c)
                if schema_version(c) != SCHEMA_VERSION:
                    raise RuntimeError('工作数据库版本升级未完成')
                compare_originals(backup, c)


def demo_scopes(c):
    return Scope(c, DOCTOR, legacy_qa=True), Scope(c, phone_owner(DEMO_MOBILE), legacy_qa=True)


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
    save_journey(c, eid, SNAPSHOT, stamp())
    c.execute("UPDATE job SET details=? WHERE eid=? AND kind='旅程更新'", (j(SNAPSHOT), eid))
    c.execute('DELETE FROM notice WHERE eid=?', (eid,))


def populate(c, initial, specialty='all'):
    if initial not in ('demo', 'blank', 'empty', 'joined', 'pending', 'answered'):
        raise ValueError(initial)
    imported = initial not in ('blank', 'demo') and CATALOG.is_file()
    if imported:
        with closing(sqlite3.connect(CATALOG.as_uri() + '?mode=ro', uri=True)) as source:
            source.backup(c)
    else:
        setup(c)
    c.executescript((HERE / 'schema.sql').read_text(encoding='utf-8'))
    with c:
        c.executemany('INSERT INTO meta VALUES(?,?)', [('schema', SCHEMA_VERSION), ('initial', initial)])
        c.executemany('INSERT INTO meta VALUES(?,?)', DOCTOR_DEFAULTS.items())
        if initial == 'demo':
            import demo_seed
            demo_seed.seed(c, specialty)
            return
        if initial == 'blank':
            return
        doc, patient = demo_scopes(c)
        if imported:
            import files
            import wiki
            files.import_legacy(c)
            wiki.initialize(c)
            program = {'ref': ARCHIVE_PROGRAM, 'ver': 1}
        else:
            program = save_program(doc, {
                'title': '随访体验', 'disease': '虚构演示',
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


def initialize(path, initial='answered', specialty='all'):
    path = Path(path)
    if path.resolve() == CATALOG.resolve():
        raise ValueError('请使用独立的工作数据库')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / 'working.sqlite3'
            with closing(connect(tmp)) as c:
                populate(c, initial, specialty)
                check_database(c)
            tmp.chmod(0o600)
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
    migrate(path)
    with closing(connect(path)) as c:
        c.execute('PRAGMA journal_mode=WAL')
    return path


def working_path(name='main'):
    if not name or not all(ch.isalnum() or ch in '-_' for ch in name):
        raise ValueError('工作库名请用字母、数字、横线或下划线')
    return RUNTIME / (name + '.sqlite3')
