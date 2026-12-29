"""将虚构 qa- 工作库复制到新库，复核原件和索引并使副本中的旧授权失效。"""
import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import workspace
from catalog import CATALOG, connect, scalar
from core import stamp


def check_name(path):
    if (path.suffix != '.sqlite3' or not path.stem.startswith('qa-') or len(path.stem) <= 3
            or workspace.working_path(path.stem).name != path.name or path.is_symlink()):
        raise ValueError('演练只接受独立的 qa- 虚构工作库')


def unused(target):
    check_name(target)
    paths = [target, target.with_suffix('.config')]
    paths.extend(target.with_name(target.name + suffix) for suffix in ('-wal', '-shm', '-journal'))
    if any(os.path.lexists(file) for file in paths):
        raise FileExistsError('目标库、辅助文件或模型配置已存在，请换一个名称')


def revoke_copy(c):
    # 仅操作临时副本，保留已确认的内容和处理历史。任何设备都须重新核验。
    now = stamp()
    c.execute('PRAGMA secure_delete=ON')
    with c:
        c.execute('BEGIN IMMEDIATE')
        for table in ('sessions', 'challenge', 'invite_receipt', 'staged_file'):
            c.execute('DELETE FROM ' + table)
        c.execute("UPDATE invite SET state='revoked',resolved=? WHERE state IN ('pending','submitted')", (now,))
        c.execute('UPDATE device_binding SET revoked=? WHERE revoked IS NULL', (now,))
        c.execute('UPDATE task_link SET revoked_at=? WHERE consumed_at IS NULL AND revoked_at IS NULL', (now,))
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('qa_restored_at',?)", (now,))
    c.execute('VACUUM')
    c.execute("INSERT INTO chunks(chunks) VALUES('integrity-check')")
    c.commit()
    workspace.check_database(c)


def copy_verified(source, target):
    """复制已提交的快照。只读源库，原子创建新文件，绝不替换现有库或配置。"""
    source, target = Path(source), Path(target)
    check_name(source)
    unused(target)
    if (not source.is_file() or source.stat().st_nlink != 1 or
            (CATALOG.exists() and source.samefile(CATALOG))):
        raise ValueError('源库必须是已有的独立虚构工作库')
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='qa-restore-') as folder:
        tmp = Path(folder) / 'verified.sqlite3'
        uri = source.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=15)) as old, closing(connect(tmp)) as new:
            old.row_factory = sqlite3.Row
            old.execute('BEGIN')
            if workspace.schema_version(old) != workspace.SCHEMA_VERSION:
                raise ValueError('本演练只处理当前版本的工作库')
            workspace.check_database(old)
            old.backup(new)
            # 离线复制可独立打开，不依赖源库的 WAL 文件。
            new.execute('PRAGMA journal_mode=DELETE')
            workspace.compare_originals(old, new)
            old.rollback()
            revoke_copy(new)
            counts = {key: scalar(new, 'SELECT count(*) FROM ' + table) for key, table in (
                ('患者', 'member'), ('入组', 'enrollment'), ('档案', 'document'), ('原件', 'attachment'),
                ('知识版本', 'knowledge_version'), ('草稿', 'assist_draft'), ('安排', 'followup_plan'))}
        tmp.chmod(0o600)
        unused(target)
        os.link(tmp, target)
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='源虚构工作库名，不含扩展名')
    parser.add_argument('target', help='尚未使用的目标虚构工作库名')
    args = parser.parse_args()
    try:
        counts = copy_verified(workspace.working_path(args.source), workspace.working_path(args.target))
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        parser.error('无法建立副本。请检查源库是否为当前版本的独立 qa- 库、目标是否全新及存储空间。')
    print('虚构恢复副本已核对，旧授权已失效。' + '　'.join(f'{key} {value}' for key, value in counts.items()))


if __name__ == '__main__':
    main()
