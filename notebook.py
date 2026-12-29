"""生成可离线阅读的个人知识目录。Markdown 不是审批表，只有工作库持有实际授权。"""
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import re
import zipfile

import files
import knowledge
import reader
import wiki
from catalog import j, rows
from core import Fault, require


def plain(value):
    return re.sub(r'[\[\]\n\r<>`\\!]', ' ', value).strip()


def inert(value):
    # 目录只生成自己的相对链接。保留链接文字，避免渲染导入资料里的嵌入、命令和远程资源。
    return (value.replace('<','&lt;').replace('>','&gt;').replace('](',']（')
            .replace('[[','［［').replace('![','！[').replace('\r\n','\n').strip())


class Boundary:
    def __init__(self, c):
        self.c = c
        self.identifiers = knowledge.patient_identifiers(c)
        self.attachment_marks = None
        self.sizes = {n for n, in c.execute('SELECT DISTINCT length(body) FROM attachment WHERE body IS NOT NULL')}

    def check(self, *values):
        knowledge.guard_general(self.c,*values,identifiers=self.identifiers)

    def safe(self, *values):
        try:
            self.check(*values)
            return True
        except Fault:
            return False

    def attachment(self, size, digest):
        if size not in self.sizes:
            return False
        if self.attachment_marks is None:
            self.attachment_marks = {files.sha(row[0]) for row in self.c.execute(
                'SELECT body FROM attachment WHERE body IS NOT NULL')}
        return digest in self.attachment_marks


def block(tag, title, body, kind, *, info=None, audit='', target=None, fields=None):
    """版本标记只用于与本库原文比较。标记及文件名均不能授予写权限。"""
    title, body = plain(title), inert(body)
    key = tag+'-'+files.sha(j([tag,title,body,audit]).encode())
    return dict(key=key, title=title, body=body, kind=kind, info=info or {},
                target=target or {}, fields=fields or {})


def render(b, footer='', level='#'):
    return (f"{level} {b['title']}\n\n<!-- carespan:{b['key']} -->\n\n{b['body']}\n\n"
            "<!-- /carespan -->\n\n"+footer.strip()+'\n')


def scope_lines(v):
    labels = [('适用情况','applies'),('例外','exceptions'),('限制','limits'),
              ('匹配词','keywords'),('排除词','exclude'),('有效期','expires')]
    result = [f"出处　{inert(v['source'])}", '']
    result.extend('- '+label+'　'+inert(v[key]) for label,key in labels if v[key])
    for label,key in [('适用条件','when'),('排除条件','unless')]:
        if v[key]!='all':
            result.append('- '+label+'　'+knowledge.CONDITIONS[v[key]])
    if v['program']:
        result.append('- 仅用于指定方案，详情请回工作库核对')
    return '\n'.join(result)


def catalog(s, originals=False):
    """仅从当前投影、有效审核版及固定的变更字段生成。忽略草稿、待审、患者工作区和本机配置。"""
    s.medical()
    c = s.db
    boundary = Boundary(c)
    directory, blocks, sources, reviewed = {}, {}, {}, set()
    references = defaultdict(list)
    manifest = dict(format=2,files=[],notes=[],omitted=0)
    index = ['# 我的知识库','', '[个人偏好](PROFILE.md) · [更新记录](CHANGELOG.md) · [来源清单](sources.json)',
             '', '正文可在本地编辑，重新导入后请逐项核对。审批与适用范围以工作库为准。','','## 文件','']
    size = 0

    def store(path, raw):
        nonlocal size
        size += len(raw)
        require(size<=192<<20,'知识库超过本机单次导出容量。')
        directory[path]=raw

    def put(path, content, b, *, group='notes'):
        raw = content.encode()
        entry = dict(b['info'],path=path,markdown_sha256=files.sha(raw))
        if group=='notes':
            entry['kind']=b['kind']
        manifest[group].append(entry)
        store(path,raw)
        blocks[b['key']] = b

    for source in reader.authorized(c):
        ref, ver = source['ref'],source['version']
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,60}',ref),'请核对文件编号。')
        v = files.version_info(c,ref,ver)
        pages = files.version_pages(c,ref,ver)
        if (not pages or v['state'] not in ('可查阅','部分可读') or boundary.attachment(v['size'],v['sha256'])
                or not boundary.safe(v['title'], *(p['body'] for p in pages))):
            manifest['omitted'] += 1
            continue
        stem = ref+'-v'+str(ver)
        path = 'sources/'+stem+'.md'
        info = {k:v[k] for k in ('ref','version','title','sha256','state','engine')}
        info['missing'] = json.loads(v['missing'])
        body = '\n\n'.join(f"## 页区 {p['page']}\n\n{p['body']}" for p in pages)
        meta = f"文件 {ref} · v{ver} · {v['state']}"
        if info['missing']:
            meta += ' · 请核对缺失页区 '+ '、'.join(map(str,info['missing']))
        if originals and v['filename'] and v['state']=='可查阅':
            ext = Path(v['filename']).suffix.lower()
            require(ext in files.TYPES, '请核对原件格式。')
            require(size+v['size']<=128<<20,'原件总量过大，请先导出 Markdown。')
            _, raw = files.original(c,v)
            info['original']='originals/'+stem+ext
            store(info['original'],raw.read_bytes() if isinstance(raw,Path) else raw)
            meta+=f" · [原件](../{info['original']})"
        b = block('F'+stem,v['title'],body,'source',info=info,audit=v['sha256'])
        put(path,render(b,meta),b,group='files')
        index.append(f"- [{b['title']} · v{ver}]({path})　{v['state']}")
        sources[ref] = (ver,path,b['title'])

    index.extend(['','## 个人知识',''])
    profile = ['# 个人偏好','','[返回索引](INDEX.md)','']
    held = knowledge.held_versions(c)
    for raw in rows(c, knowledge.ACTIVE + ' AND v.reviewer IS NOT NULL ORDER BY k.id',s.owner):
        v = knowledge.unpack(raw)
        kid,ver = v['item'],v['version']
        if v['expired'] or (kid,ver) in held:
            manifest['omitted']+=1
            continue
        origin = v['origin'] or {}
        src = sources.get(origin.get('ref'))
        if (origin.get('kind')=='literature' and (not src or src[0]!=origin['version'])) or not boundary.safe(
                v['title'],v['body'],v['source'],*(v[k] for k in ('applies','limits','exceptions','keywords','exclude'))):
            manifest['omitted']+=1
            continue
        name = str(kid)+'-v'+str(ver)
        info = dict(id=kid,version=ver)
        fields = {k:v[k] for k in wiki.ALLOWED}
        target = dict(id=kid,revision=v['revision'],version=ver) if v['head']==ver else {}
        b = block('K'+name,v['title'],v['body'],v['kind'],info=info,audit=j([v['source'],fields,origin]),
                  target=target,fields=fields)
        reviewed.add(kid)
        ref = f"{knowledge.KINDS[v['kind']]} · v{ver}\n\n"+scope_lines(v)
        if v['kind']=='preference':
            profile.append(render(b,ref,level='##'))
            blocks[b['key']]=b
            path = 'PROFILE.md'
        else:
            path = 'knowledge/'+name+'.md'
            if src:
                ref += f"\n\n[查看来源 · v{src[0]} · 页区 {origin['page']}](../{src[1]})"
            public = v['patient']
            if public and boundary.safe(*public.values()):
                pb = block('P'+name,public['title'],public['body'],'patient',info=info)
                other = 'patient/'+name+'.md'
                put(other,render(pb,'仅供核对的说明副本 · v'+str(ver)+'\n\n出处　'+inert(public['source'])),pb)
                ref += '\n\n[核对患者说明副本](../'+other+')'
                index.append(f"- [患者说明 · {pb['title']}]({other})")
            put(path,render(b,ref),b)
            index.append(f"- [{b['title']} · v{ver}]({path})　{knowledge.KINDS[v['kind']]}")
        if src:
            references[origin['ref']].append((b['title'],path))
    profile_body = '\n'.join(profile)+'\n'
    store('PROFILE.md',profile_body.encode())
    manifest['profile_sha256'] = files.sha(directory['PROFILE.md'])

    index.extend(['','## 主题',''])
    topics = {}
    for t in rows(c, 'SELECT DISTINCT t.id,t.title,t.revision,w.ref ' + wiki.CURRENT + ' ORDER BY t.id,w.ref',s.owner):
        if t['ref'] not in sources or not boundary.safe(t['title']):
            continue
        topic = topics.setdefault(t['id'],dict(title=t['title'],revision=t['revision'],refs=[]))
        topic['refs'].append(t['ref'])
    for tid, t in topics.items():
        links = []
        for ref in t['refs']:
            ver, path, title = sources[ref]
            links.append(f"- [原文 · {title} · v{ver}](../{path})")
            links.extend(f"- [关联知识 · {label}](../{link})" for label,link in references[ref])
        path = f'topics/{tid}.md'
        b = block('T'+str(tid),t['title'],'','topic',info=dict(id=tid,version=t['revision']))
        put(path,render(b,'## 关联资料\n\n'+'\n'.join(dict.fromkeys(links))),b)
        index.append(f"- [{b['title']}]({path})")
    events = []
    for entry in rows(c,'SELECT ref,version,created,action FROM kb_change ORDER BY id DESC'):
        if entry['ref'] in sources:
            events.append(f"{entry['created']}　文件 {entry['ref']} v{entry['version']} · {entry['action']}")
    for entry in rows(c,'SELECT item,version,created,action FROM knowledge_action ORDER BY id DESC'):
        if entry['item'] in reviewed:
            events.append(f"{entry['created']}　知识 {entry['item']} v{entry['version']} · {entry['action']}")
    for event in wiki.history(s,{}):
        if event['topic'] in topics:
            events.append(f"{event['created']}　主题 {event['topic']} · {event['action']}")
    store('CHANGELOG.md',('# 更新记录\n\n'+'\n'.join('- '+x for x in sorted(events,reverse=True))+'\n').encode())
    if manifest['omitted']:
        index+=['',f"另有 {manifest['omitted']} 项未导出，含资料不完整、过期、待复核或疑似个案与凭证内容。"]
    store('INDEX.md',('\n'.join(index)+'\n').encode())
    store('sources.json',json.dumps(manifest,ensure_ascii=False,indent=2).encode())
    return directory,blocks


def export(s,d):
    s.medical()
    require(set(d)<= {'originals','confirmed'},'不支持的导出范围。')
    originals = d.get('originals')=='1'
    require(not originals or d.get('confirmed')=='1','请确认允许导出原件。')
    docs, _ = catalog(s,originals)
    stream=BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name, value in docs.items():
            z.writestr(name,value)
    return stream.getvalue()
