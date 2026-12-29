"""V34。只读自编 18 页 PDF，在隔离沙箱内本地解析、构树，比较相同原文的读取范围。"""
import hashlib
import json
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import docling_samples
import reading_samples as sample
import parse_jobs
import files
import reader
from catalog import j, search
from core import Scope, DOCTOR
import workspace


def pdf():
    pages = []
    for p in sample.long_pages():
        lines = p.splitlines()
        fields = [(55,780,20,lines[0].removeprefix('## '))]
        y = 745
        for line in lines[1:]:
            if not line:
                continue
            while line:
                fields.append((55,y,12,line[:38]))
                line = line[38:]
                y -= 25
            assert y > 15
        pages.append(fields)
    return docling_samples.make_pdf(page_lines=pages)


def pageindex(raw):
    if sys.platform != 'darwin':
        raise RuntimeError('V34 对照需 macOS 的离线沙箱。')
    py = ROOT/'.carespan/m5/pageindex/bin/python'
    script = ROOT/'tests/pageindex_worker.py'
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='qa-pageindex-') as name:
        folder = Path(name).resolve()
        env = dict(PATH='/usr/bin:/bin', HOME=str(folder), TMPDIR=str(folder), LANG='en_US.UTF-8',
                   HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', DO_NOT_TRACK='1',
                   LITELLM_LOCAL_MODEL_COST_MAP='True', OPENBLAS_NUM_THREADS='1')
        cmd = ['/usr/bin/sandbox-exec', '-D', 'WORK='+str(folder), '-D', 'VENV='+str(py.parent.parent),
               '-D', 'PYHOME='+str(py.resolve().parent.parent), '-D', 'MODELS='+str(folder),
               '-D', 'SCRIPT='+str(script), '-f', str(parse_jobs.SERVICE/'worker.sb'),
               str(py), '-IB', str(script)]
        subprocess.run(cmd, cwd=folder, env=env, input=raw, check=True, timeout=90, close_fds=True)
        result = json.loads((folder/'tree.json').read_text())
        result['cold_ms'] = round((time.monotonic()-start)*1000)
        return result



def navigation(tree, pages, parent=''):
    """同一阅读器，只将分节位置替换为 Flash 的叶节点定义。只用提供的页号，不用自动摘要。"""
    items = []
    for node in tree:
        a, b = node['start_index'], node['end_index']
        assert 1 <= a <= b <= len(pages)
        title = (parent+' / ' if parent else '') + node['title']
        if node.get('nodes'):
            items.extend(navigation(node['nodes'], pages, title))
        else:
            items.append(dict(page=a, paragraph=1, path=title,
                              body='\n'.join(p['body'] for p in pages[a-1:b])))
    return [dict(i, id=n) for n,i in enumerate(items, 1)]


def with_pages(tree, pages):
    """树只辅助标题定位。保留 Docling 实际小节，不把目录节点整体视作一节。"""
    by_page = {x['page']:x['path'] for x in navigation(tree,pages)}
    return [dict(x,path=by_page.get(x['page']) or x['path']) for x in native_sections(pages)]


native_sections = files.sections


def trial():
    raw = pdf()
    print('PDF', len(raw), hashlib.sha256(raw).hexdigest(), flush=True)
    idx = pageindex(raw)
    print(j(idx)[:1800], flush=True)
    start = time.monotonic()
    doc = parse_jobs.parse('pdf', raw)
    assert not doc.get('error') and not doc.get('uncertain') and len(doc['pages']) == 18, doc.get('error')
    print('Docling', doc['engine'], len(doc['pages']), '页', round((time.monotonic()-start)*1000), 'ms')
    assert all(text in doc['pages'][n-1] for n,text in sample.EXPECTED.items())
    print('共',sum(map(len,doc['pages'])),'字')
    with closing(workspace.memory('blank')) as c, c:
        s = Scope(c, DOCTOR)
        ref = files.import_file(s, {}, '流转长指南.pdf', raw)['ref']
        files.finish(c,ref,1,doc['pages'],doc['engine'])
        def measure(name, hits, start, why, rounds, calls):
            positions = [n for n, phrase in sample.EXPECTED.items() if any(phrase in x['body'] for x in hits)]
            print(j(dict(method=name, keys=positions, pages=[int(x['place']) for x in hits],
                         chars=sum(len(x['body']) for x in hits), calls=calls,
                         rounds=rounds, query_ms=round((time.monotonic()-start)*1000,2), gaps=why)))
            return positions
        start = time.monotonic()
        hits = search(c, sample.Q, ['literature'], limit=3, scope=ref)
        # 旧版指名场景同 scope 的 Page hits 直接返回前三个命中片段。
        measure('94e7be2 BM25 回读片段', hits, start, [], [], 2+len(hits))
        def run(name):
            start = time.monotonic()
            r = reader.read(s, sample.Q)
            assert len(r.located)==1 and r.located[0]['ref']==ref and r.located[0]['version']==1
            return measure(name,r.refs,start,r.gaps,r.rounds,len(r.calls)),r
        keys,r = run('随桥目录')
        assert set(keys) == set(sample.EXPECTED) and not r.gaps
        with patch.object(files, 'sections', lambda pages:navigation(idx['tree'],pages)):
            run('PageIndex Flash 目录')
        with patch.object(files, 'sections', lambda pages:with_pages(idx['tree'],pages)):
            run('PageIndex Flash 题名 + 随桥小节')


if __name__ == '__main__':
    trial()
