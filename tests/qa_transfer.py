"""另行封存的迁移题。复用 V41 业务流程，每次在新的虚构快照上运行，绝不回填原题成绩。"""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from unittest.mock import patch

import qa_exam as runner

HERE = Path(__file__).resolve().parent
DATA = HERE/'transfer'


@contextmanager
def material():
    with patch.object(runner.data, 'DATA', DATA):
        yield


def fingerprint():
    # 只核对文件摘要。运行器不加载计分逻辑，不把判定条件传给业务进程。
    files = [Path(__file__), HERE/'qa_transfer_grade.py', HERE/'qa_judge.py', HERE/'qa_scores.py',
             DATA/'SHA256SUMS']
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def check(root):
    import json
    if fingerprint() != json.loads((root/'protocol.json').read_text()):
        raise ValueError('评测脚本或预定条件已变更，不能接续原轮次')
    return runner.manifest(root)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('stage', choices=('prepare', 'retrieval', 'model'))
    parser.add_argument('size', nargs='?', choices=runner.SIZES, default='14')
    args = parser.parse_args()
    if not args.name.startswith('qa-transfer-'):
        parser.error('此组须用独立的 qa-transfer- 试验名')
    root = runner.folder(args.name)
    with material():
        if args.stage == 'prepare':
            items = runner.data.questions()
            if ({q['id'] for q in items} != {f'{kind}{group}{n}B' for kind in 'FRXG'
                                             for group in 'TE' for n in range(1, 6)}
                    or len({q[v] for q in items for v in ('question', 'alternate')}) != 80):
                raise ValueError('题数、题号或两种问法有误')
            frozen = fingerprint()
            runner.create(args.name)
            runner.save(root/'protocol.json', frozen)
            check(root)
        else:
            check(root)
            runner.run(root, args.size, args.stage)
            check(root)


if __name__ == '__main__':
    main()
