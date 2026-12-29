"""文件内的只读导航。目录、命中位置与实际读取的内容分别记录。"""
from collections import deque
import re

from concepts import normalized, OUTSIDE

NUM = r'[零一二三四五六七八九十百〇两0-9]{1,8}'
CHAPTER = re.compile(r'第\s*(' + NUM + r')\s*([章节篇])')
PAGE = re.compile(r'第\s*(\d{1,6})\s*(?:物理)?(?:页|张)')
TABLE = re.compile(r'(?:表|附表)\s*(' + NUM + r')')
FOOT = re.compile(r'(?:脚注|附注)\s*([甲乙丙丁戊己庚辛壬癸a-z0-9一二三四五六七八九十]{1,4})|\[\^([^\]\n]{1,32})\]')
SPECIAL = re.compile(r'例外|除外|禁忌|适用范围|特殊情况|补充条款|限制条件|排除|注意事项|脚注|不适用|但书')
CAUTION = re.compile(r'若|但|除非|除外|不适用|不得|禁止|例外|另需|另须|应先|仍须|须先|特殊|须经|注[:：]|限制')
CONTINUE = re.compile(r'续下页|下页续|接下页|接续下页|见下页|次页|下页附|续表|[（(]续[）)]|续上页|接上页')
AFTER = re.compile(r'续下页|下页续|接下页|接续下页|见下页|次页|下页附')
BEFORE = re.compile(r'续表|[（(]续[）)]|续上页|接上页|见上页')
TABLE_LINE = re.compile(r'^\s*\|[^\n]+\|',re.M)
LOCATION = re.compile(r'出处|来源|页码|第几页|章.*标题|目录|在哪页|在哪一页')


def chapter_ids(value):
    from lookup import numeral
    # PDF 换行可能将「第十一节」提取为「第十 一节」。
    value = re.sub(r'(?<=[零一二三四五六七八九十百〇两0-9])[ \t]+(?=[零一二三四五六七八九十百〇两0-9])','',value)
    return {(numeral(n),kind) for n,kind in CHAPTER.findall(value)}


def heading_matches(part, wanted):
    lines = [line for line in part['body'].splitlines() if re.match(r'^\s*#*\s*第', line)]
    return any(chapter_ids(line) & wanted for line in lines)


def primary(parts, question, words):
    """章节或物理页优先。定位到的节只返回编号，随后按预算原子读取。"""
    explicit = chapter_ids(question)
    pages = {int(n) for n in PAGE.findall(question)}
    if pages:
        return [x for x in parts if x['page'] in pages]
    if explicit:
        titles_only = re.search('章.*标题|目录和|目录页',question)
        return [x for x in parts if heading_matches(x, explicit) or
                (not titles_only and chapter_ids(x['path']) & explicit)]
    scored = []
    for item in parts:
        title = normalized(item['path'])
        body = normalized(item['body'])
        score = sum((3 if word in title else 1) for word in words if word in title or word in body)
        if score:
            scored.append((item,score))
    if not scored:
        return [parts[0]] if parts and LOCATION.search(question) else []
    cutoff = max(1, max(n for _,n in scored)//3)
    return [p for p,n in sorted(scored,key=lambda x:-x[1]) if n>=cutoff]


def anchor(part):
    return part['path'].split(' / ')[-1]


def foot_ids(text):
    return {x or y for x,y in FOOT.findall(text)}


def related(parts, read, words, gap, fetch):
    """沿已读内容推导下一组小节。检查关联只返回位置，不拼接正文片段。"""
    linked, required = {}, set()
    pending = deque(read)
    seen = {x['id'] for x in read}

    def add(x, reason):
        if x['id'] in seen or not fetch:
            return
        seen.add(x['id'])
        if not fetch(x, reason):
            return
        pending.append(x)
        linked[x['id']] = (x,reason)

    def need(found, name):
        if not found:
            if name not in required:
                gap('未找到关联的' + name + '，请核对原件。')
                required.add(name)
        for x in found:
            add(x,name)

    for x in parts:
        title, body = anchor(x), x['body']
        if SPECIAL.search(title) or (CAUTION.search(body) and any(w in body for w in words)):
            add(x,'适用条件与例外')
    while pending:
        here = pending.popleft()
        page, body = here['page'], here['body']
        for number, unit in sorted(chapter_ids(body) - chapter_ids(anchor(here))):
            match = [x for x in parts if (number,unit) in chapter_ids(x['path']) or
                     heading_matches(x,{(number,unit)})]
            need(match, f'第{number}{unit}')
        for num in set(TABLE.findall(body)):
            matches = [x for x in parts if num in TABLE.findall(x['path']) or
                       (num in TABLE.findall(x['body']) and TABLE_LINE.search(x['body']))]
            if not matches and TABLE_LINE.search(body):
                matches = [here]
            need(matches,'表'+num)
        if re.search('(?:见|按|参照|参考)(?:下|上|附)表',body) and not TABLE_LINE.search(body):
            direction = -1 if '上表' in body else 1
            need([x for x in parts if x['page'] in (page,page+direction) and TABLE_LINE.search(x['body'])],
                 '所指表格')
        for foot in foot_ids(body):
            pattern = re.compile(r'(?m)^\s*#*\s*(?:(?:脚注|附注)\s*'+re.escape(foot)+r'|\[\^'+re.escape(foot)+r'\])\s*[:：\s]')
            need([x for x in parts if pattern.search(x['body']) or foot in foot_ids(anchor(x))], '脚注'+foot)
        if AFTER.search(body):
            need([x for x in parts if x['page']==page+1],'下一页')
        if BEFORE.search(body):
            need([x for x in parts if x['page']==page-1],'上一页')
        if TABLE_LINE.search(body):
            for x in parts:
                if abs(x['page']-page)==1 and (TABLE_LINE.search(x['body']) or CONTINUE.search(x['body'])
                                             or foot_ids(x['body'])):
                    add(x,'跨页表格与脚注')
        # 一个 Markdown 标题可能延续至后一页，下一页没有标题仍属于同一章节。
        if here['path']:
            for x in parts:
                if abs(x['page']-page)<=1 and x['path']==here['path'] and x['id']!=here['id']:
                    add(x,'同节续页')
        for href in re.findall(r'\]\(#([^()\s]{1,120})\)',body):
            key = normalized(href).replace('-','')
            need([x for x in parts if key in normalized(x['path']).replace(' ','')],'锚点'+href)
    return list(linked.values())


def conflicting(refs):
    """同一对象、同一动作的相反要求并列展示。不同的院别、限定条件不能合并成一个结论。"""
    groups = {}
    for r in refs:
        for sentence in re.split(r'[。！？\n；]',r['body']):
            for match in re.finditer(r'(无需|无须|不必|不需要|不用|不得|禁止|不能|须|必须|需先|应当|需要|务必|必须先|一律要)'
                                     r'(?:再|先|由医生|由本人|重复|重新|进行|另行|再次|补充)*(核对|复核|提交|上传|提供|带上|登记|出示|补交|携带|确认|保留|寄送|补传)'
                                     r'([^，。；：、\s]{0,16})',sentence):
                polarity = match[1] in ('无需','无须','不必','不需要','不用','不得','禁止','不能')
                group = '外院' if OUTSIDE.matches(sentence) else '本院' if '本院' in sentence else '一般'
                key = group, match[2], match[3]
                if key in groups and groups[key] != polarity:
                    return True
                groups[key] = polarity
    return False
