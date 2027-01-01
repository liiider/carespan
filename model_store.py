import stat
import tempfile
import threading
from pathlib import Path

from catalog import PRIVATE
from core import Fault, require

DEMO_FILE = PRIVATE / 'demo-model.json'
lock = threading.RLock()


def config_file(db_path=None):
    if db_path is None:
        return DEMO_FILE
    db = Path(db_path).resolve()
    directory = db.with_suffix('.config') if db.suffix == '.sqlite3' else db.with_name(db.name + '.config')
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        require(stat.S_ISDIR(directory.lstat().st_mode), '模型配置目录无效', 503)
        if directory.stat().st_mode & 0o777 != 0o700:
            directory.chmod(0o700)
    except OSError:
        raise Fault('无法访问模型配置目录', 503)
    return directory / 'demo-model.json'


def contents(path):
    try:
        info = path.lstat()
        mode = info.st_mode
        require(stat.S_ISREG(mode) and info.st_nlink == 1 and not mode & 0o077,
                '模型配置和密钥须保存在仅当前用户可读写的普通文件中', 503)
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise Fault('无法读取本机模型配置，请检查私有目录权限', 503)


def save(files):
    previous = {path: contents(path) for path in files}
    changed = [path for path, data in files.items() if previous[path] != data]
    if not changed:
        return
    try:
        with tempfile.TemporaryDirectory(dir=changed[0].parent) as folder:
            for path in changed:
                pending = Path(folder) / path.name
                pending.write_bytes(files[path])
                pending.chmod(0o600)
                if previous[path] is not None:
                    backup = pending.with_suffix(pending.suffix + '.previous')
                    backup.write_bytes(previous[path])
                    backup.chmod(0o600)
                    backup.replace(path.parent / backup.name)
            written = []
            try:
                for path in changed:
                    (Path(folder) / path.name).replace(path)
                    written.append(path)
            except OSError:
                for path in written:
                    if previous[path] is None:
                        path.unlink()
                    else:
                        path.with_name(path.name + '.previous').replace(path)
                raise
    except OSError:
        raise Fault('无法保存模型配置，请检查本机私有目录的写入权限', 503)


def normalize_key(value, status=400):
    require(isinstance(value, str) and value.strip(), '请填写 API Key', status)
    key = value.strip()
    require(key.isascii() and key.isprintable() and ' ' not in key,
            '密钥格式有误，请检查是否包含空格、换行或非英文字符', status)
    return key


def key_file(provider, db_path=None):
    require(provider in ('openai', 'local', 'custom', 'demo_openai'), '请选择模型服务')
    return config_file(db_path).with_name(provider + '.key')


def stored_key(provider, endpoint, db_path=None):
    raw = contents(key_file(provider, db_path))
    if not raw:
        return None
    if provider != 'openai':
        target, _, raw = raw.partition(b'\n')
        if target != endpoint.encode('utf-8'):
            return None
    return normalize_key(raw.decode('ascii', errors='replace'), 503)


def key_status(provider, endpoint, db_path=None):
    try:
        return 'saved' if stored_key(provider, endpoint, db_path) else 'missing'
    except Fault:
        return 'invalid'


def key_change(provider, endpoint, key, clear, db_path=None):
    require(type(clear) is bool and not (clear and (key or provider == 'openai')), '请检查密钥设置')
    if key == '' and not clear:
        return {}
    raw = b''
    if not clear:
        raw = normalize_key(key).encode('ascii') + b'\n'
        if provider != 'openai':
            raw = endpoint.encode('utf-8') + b'\n' + raw
    return {key_file(provider, db_path): raw}
