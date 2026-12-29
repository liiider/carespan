"""显式重新导入 Markdown。只读内存中的文本，不展开文件，不采信清单、路径或授权声明。"""
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import stat
import unicodedata
import zipfile
import zlib

from care import decode_file
from catalog import one
from core import Fault, confirmed_write, require, text
import files
import knowledge
import notebook
import proposals
import wiki
import wiki_extract as extract

MARKER = re.compile(r'^<!-- carespan:([A-Za-z0-9_-]{1,150}) -->[ \t]*$',re.M)
END = '<!-- /carespan -->'
LABEL = re.compile(r'(?im)^\s*(?:已批准|患者可见|批准|患者可引用|approved|patient_visible|reviewed)\s*[:：=].*?$')
HEADING = re.compile(r'(?m)^#{1,2}[ \t]+(.+?)\s*$')
MAX_SINGLE = 10 << 20
MAX_TOTAL = 32 << 20


def markdown(name, ext, data):
    """限制目录、文件数、总量、单文件、链接和压缩方法。始终忽略附件与原件。"""
    if ext=='.md':
        require(len(data)<=MAX_SINGLE,'单篇 Markdown 最多 10 MB。')
        yield name,data
        return
    seen, size = set(), 0
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            require(len(z.infolist())<=3000,'目录超过 3000 项。请只选需要核对的 Markdown。')
            for info in z.infolist():
                path = unicodedata.normalize('NFKC',info.filename)
                parts = path.rstrip('/').split('/')
                key = path.casefold()
                require(not re.search(r'[\x00-\x1f\\:]',path) and len(path)<=500 and len(parts)<=20 and
                        not any(p in ('','.','..') for p in parts) and path==unicodedata.normalize('NFKC',info.orig_filename)
                        and key not in seen,'压缩包内有不安全路径或同名文件。')
                seen.add(key)
                mode = stat.S_IFMT(info.external_attr >> 16)
                require(mode in (0,stat.S_IFREG,stat.S_IFDIR) and not info.flag_bits & 1,
                        '不读取链接、特殊文件和加密文件。')
                if (info.is_dir() or not key.endswith('.md') or parts[-1].casefold() in ('index.md','changelog.md')
                        or any(p.casefold() in ('originals','__macosx') or p.startswith('.') for p in parts)):
                    continue
                require(info.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED),'请使用普通 ZIP 压缩。')
                size += info.file_size
                require(info.file_size<=MAX_SINGLE and size<=MAX_TOTAL,'Markdown 过大，请单篇核对。')
                with z.open(info) as f:
                    raw = f.read(MAX_SINGLE+1)
                require(len(raw)==info.file_size,'条目长度与目录不一致。')
                yield path,raw
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, EOFError, zlib.error):
        raise Fault('无法读取压缩包，请重新选择导出的 ZIP。')


def parse(path, raw):
    try:
        source = raw.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    except UnicodeError:
        raise Fault('请以 UTF-8 格式保存 Markdown。')
    require('\0' not in source and len(source)<=files.MAX_CHARS,'文件含不可读取的正文或超过长度限制。')
    source = re.sub(r'\A---[ \t]*\n.*?\n---[ \t]*\n','',source,count=1,flags=re.S)
    source = LABEL.sub('',source).strip()
    markers = list(MARKER.finditer(source))
    require(len(markers)<=1000,'单个文件的条目过多。')
    filename = PurePosixPath(path).stem[:180]
    if not markers:
        if source and not (filename=='PROFILE' and source.startswith('# 个人偏好\n') and
                           source.endswith('[返回索引](INDEX.md)')):
            title = HEADING.match(source)
            yield '', title[1] if title else filename, source[title.end():].strip() if title else source
        return
    start = 0
    for entry in markers:
        end = source.find(END,entry.end())
        require(start<=entry.start() and end!=-1,'正文标记不完整，请核对导出副本。')
        titles = HEADING.findall(source[start:entry.start()])
        yield entry[1],titles[-1].strip() if titles else filename,source[entry.end():end].strip()
        start = end+len(END)


def unchanged_history(s,key,title,body):
    """旧导出中未编辑的副本只做本库相等性检查，不据旧版恢复授权或编辑目标。"""
    value = re.fullmatch(r'([KP])(\d{1,15})-v(\d{1,15})-[a-f0-9]{64}',key)
    if value:
        kind,kid,ver = value.groups()
        row = one(s.db, """SELECT v.title,v.body,v.patient FROM knowledge_version v
                    JOIN knowledge_item k ON v.item=k.id WHERE k.owner=? AND k.id=? AND v.version=?
                    AND v.reviewer IS NOT NULL""",s.owner,kid,ver)
        if row and kind=='P':
            row = json.loads(row['patient'] or 'null')
        return bool(row and notebook.plain(row['title'])==title and notebook.inert(row['body'])==body)
    value = re.fullmatch(r'F([A-Za-z0-9_-]{1,60})-v(\d{1,15})-[a-f0-9]{64}',key)
    if value:
        ref, ver = value.groups()
        f = one(s.db, """SELECT v.title FROM kb_version v JOIN kb_file f ON v.ref=f.ref
                    WHERE f.owner=? AND f.ref=? AND v.version=?""",s.owner,ref,ver)
        if f and notebook.plain(f['title'])==title:
            original = '\n\n'.join(f"## 页区 {p['page']}\n\n{p['body']}" for p in files.version_pages(s.db,ref,ver))
            return notebook.inert(original)==body
    return False


def proposed(title, body, base):
    if base and base['target']:
        return dict(base['fields'],title=title,body=body)
    return dict(extract.suggest(title,body),kind='note')


def receive(s,d):
    def apply():
        name,ext,blob = decode_file(d,('.zip','.md'))
        _, originals = notebook.catalog(s)
        boundary = notebook.Boundary(s.db)
        counts = dict(added=0,unchanged=0,duplicate=0,skipped=0)
        seen = set()
        numfiles = 0
        for path, raw in markdown(name,ext,blob):
            numfiles+=1
            for key, title, body in parse(path,raw):
                prior = originals.get(key)
                if ((prior and (prior['title'],prior['body'])==(title,body)) or
                       (not prior and unchanged_history(s,key,title,body))):
                    counts['unchanged']+=1
                    continue
                if not body:
                    counts['skipped']+=1
                    continue
                title = text(title,'标题',200)
                boundary.check(title,body)
                # 未知标记只能新建私有笔记。修订目标由本库当前内容、版次和校验值共同确定。
                source = dict(marker=key,key=key if prior else '',content=proposals.signature([title,body]),
                              previous=prior['body'] if prior else '',title=prior['title'] if prior else title,
                              target=prior['target'] if prior else {},kind=prior['kind'] if prior else 'note',
                              long=len(body)>6000)
                if prior and prior['target']:
                    require(key not in seen,'同一知识有多份不同的修订，请分开核对。')
                    seen.add(key)
                if proposals.lookup(s,'外部修订',source):
                    counts['duplicate']+=1
                    continue
                require(counts['added']<200,'单次最多暂存 200 项修改，请分批核对。')
                data = proposed(title,body,prior)
                proposals.stage(s,'外部修订',source,data)
                counts['added']+=1
        require(numfiles,'未找到可核对的 Markdown。')
        return counts
    return confirmed_write(s,'file-import',d,apply)


def details(p, info):
    src = json.loads(p['source'])
    target = src['target']
    if src['long']:
        label = '长文另存为私有文件，原版本保留'
    elif target:
        label = f"将修订个人知识 v{target['version']}，旧患者说明在换版后停止引用"
    elif src['kind']=='patient':
        label = '说明副本仅可另存为个人笔记'
    else:
        label = '另存为个人笔记，原文件不变'
    info.update(label=label,previous=src['previous'],previous_title=src['title'],long=src['long'],
                updating=bool(target) and not src['long'])


def adopt(s, p, data):
    src = json.loads(p['source'])
    stored = json.loads(p['fields'])
    require(isinstance(data,dict) and set(data)<=set(wiki.ALLOWED),'只能保存本人使用的内容。')
    current = None
    if src['key']:
        current = notebook.catalog(s)[1].get(src['key'])
        require(current and current['target']==src['target'],'对应内容已变化，请重新导出核对。',409)
    if src['long']:
        require(set(data)=={'title'},'长文需保留完整正文。')
        title = text(data['title'],'标题',200)
        notebook.Boundary(s.db).check(title,stored['body'])
        result = files.import_file(s,dict(title=title,separate=True),'外部修订.md',stored['body'].encode())
        require(result.get('version') and result.get('state') in ('已就绪','可查阅'),'文件尚不能查阅，请检查原文。')
        return dict(proposals.finish(s,p,dict(id=None,version=None)),ref=result['ref'])
    require(data.get('kind')==stored['kind'],'请保持原来的类别。')
    values = dict(stored,**data)
    for key in ('program','when','unless','expires','group'):
        require(not stored.get(key) or values.get(key)==stored[key], '请保留工作库原有的使用范围。')
    require(set(knowledge.parse_terms(stored.get('exclude',''))) <=
            set(knowledge.parse_terms(text(values.get('exclude',''),'例外关键词',300,True))),'请保留原有例外条件。')
    payload = dict(values,review=True,approved=False,source='外部 Markdown 修订，医生独立核对')
    if src['target']:
        item = knowledge.checked_item(s,src['target'])
        prior = knowledge.detail(s,item)['versions'][0]
        require(prior['version']==item['active']==src['target']['version'] and not prior['expired'],
                '请核对当前启用版本。',409)
        payload.update(id=item['id'],revision=item['revision'],origin=prior.get('origin'),source=prior['source'])
    if not payload.get('keywords') and payload['kind']!='preference':
        payload['keywords']=extract.terms(text(payload['title'],'标题',200),text(payload['body'],'正文',6000))
    saved = knowledge.save_version(s,payload)
    return proposals.finish(s,p,saved,values)
