"""首次安装时下载固定的公开 Docling 权重。业务服务和解析作业绝不调用本文件。"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

DEFAULT = Path(__file__).resolve().parents[1] / '.carespan/m5/artifacts'
LAYOUT = 'docling-project/docling-layout-heron'
TABLES = 'docling-project/docling-models'
REVISIONS = {LAYOUT: '8f39ad3c0b4c58e9c2d2c84a38465abf757272d8',
             TABLES: 'fc0f2d45e2218ea24bce5045f58a389aed16dc23'}
TABLE = 'model_artifacts/tableformer/accurate/'
# 文件标识取自各固定修订的 blobs 清单。小文件使用仓库对象号，大文件用 LFS SHA-256。
FILES = [
    (LAYOUT, 'config.json', '98434d37ace2399b824d685b0795ab7a68e53dd2'),
    (LAYOUT, 'preprocessor_config.json', 'fcdff16b42e5ebc51d28f59184490c6eff91a88b'),
    (LAYOUT, 'model.safetensors', '00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c'),
    (TABLES, TABLE + 'tm_config.json', '5036aa114b9393f607440cb0f6cc54229b5b30e1'),
    (TABLES, TABLE + 'tableformer_accurate.safetensors', '2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9'),
]


def verify(path, expected):
    if len(expected) == 40:
        h = hashlib.sha1(f'blob {path.stat().st_size}\0'.encode())
    else:
        h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    if h.hexdigest() != expected:
        raise ValueError('校验值不匹配，请检查文件 ' + path.name)


def prepare(folder, offline):
    for repo, name, digest in FILES:
        path = folder / repo.replace('/', '--') / name
        if offline or path.exists():
            verify(path, digest)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                part = Path(temp) / 'part'
                subprocess.run(['curl', '-q', '-fsSL', '--proto', '=https', '--retry', '3',
                                '--connect-timeout', '20', '--max-time', '900', '-o', str(part),
                                f'https://huggingface.co/{repo}/resolve/{REVISIONS[repo]}/{name}'], check=True)
                verify(part, digest)
                os.link(part, path)
        print('已核对', repo, name, flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--check', action='store_true', help='只检查本地文件，不联网')
    args.add_argument('--dir', type=Path, default=DEFAULT)
    params = args.parse_args()
    prepare(params.dir, params.check)
