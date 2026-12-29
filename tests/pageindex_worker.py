"""仅供 V34 在独立沙箱运行。输入仅为本轮自编 PDF，不接触库、文件路径和凭证。"""
from io import BytesIO
import json
from pathlib import Path
import sys
import time

from pageindex import page_index_flash

pdf = sys.stdin.buffer.read(4 << 20)
assert pdf.startswith(b'%PDF-') and pdf.endswith(b'%%EOF\n')
started = time.monotonic()
tree = page_index_flash(BytesIO(pdf), summary=False, optimize=False)
info = dict(toc=tree['toc_source'], tree=tree['structure'], index_ms=round((time.monotonic()-started)*1000))
Path('tree.json').write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
