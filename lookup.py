import json
import re
import time
import unicodedata

from catalog import rows, search

PATIENT_HEADINGS = ('阶段目标', '评估与监测', '治疗与用药', '患者教育与自我管理', '随访安排', '转诊与升级指征')
PLAN_HEADINGS = PATIENT_HEADINGS + ('适用时机', '进入条件', '分类干预', '转换条件与预期结局')
NUM = r'[零一二两三四五六七八九十百〇0-9]+'
ORDER = re.compile(r'第\s*(' + NUM + r'(?:\s*(?:、|和|及|,|，|与)\s*第?\s*' + NUM + r')*)\s*个?阶段')
OFFSET = re.compile(r'(前|后|上|下)(?:面)?\s*(' + NUM + r')\s*(?:个)?阶段')
RELATIVE = re.compile(r'(?:(?:上轮|上次|上一条|刚才|前面)[^，。？！；,\n]{0,35}阶段(?:里|中)?[，, ]*)?'
                      r'(?:中间(?:的)?(?:那个|一个|那一项)?|前者|后者|它|该阶段)(?:的)?' + OFFSET.pattern)
PREVIOUS = re.compile(r'上[一条轮个次句]+|你说|前面|前文|之前|刚才|上述|中间|那份|那个|它的|刚刚|接着|继续说|这篇|前者|后者')
SHELF = re.compile('文献|指南|知识库|患教|文章|资料出处|健康教育|宣教|共识|[《》]|PHQ|GAD|MMAS|AML|NCCN|ELN', re.I)
SOURCES = {
    'get_patient_profile': '查询当前入组的任务、患者档案摘要、测评或观测指标。',
    'get_record_entry': '查当前入组已完成问卷的文档来源、题目、备选项和已选项。',
    'get_patient_journey': '查询当前旅程及版本、推荐、随访计划。',
    'get_program_guideline': '读取已选方案版本的阶段、栏目和正文。',
    'search_health_articles': '查询已发布的患教文章及出处。',
    'search_knowledge_base': '在就绪的知识库文献内查询资料、页码或章节标题。'
}


class Trace:
    def __init__(self, emit=None):
        self.calls = []
        self.emit = emit

    def run(self, name, args, action, summary):
        seq = len(self.calls) + 1
        card = {'seq': seq, 'name': name, 'args': args}
        if self.emit:
            self.emit('tool_start', card.copy())
        start = time.monotonic()
        try:
            value = action()
            card['result'] = summary(value)
            return value
        finally:
            card['duration_ms'] = round((time.monotonic() - start) * 1000)
            card['error'] = 'result' not in card
            self.calls.append(card)
            if self.emit:
                self.emit('tool_end', card)


def numeral(token):
    if token.isdecimal():
        return int(token) if len(token) < 10 else 0
    digits = '零一二三四五六七八九'
    result = value = 0
    for ch in token.replace('两', '二').replace('〇', '零'):
        if ch in '十百':
            result += (value or 1) * (10 if ch == '十' else 100)
            value = 0
        else:
            value = int(ch) if ch.isdecimal() else digits.index(ch)
    return result + value


def ordinals(text):
    return list(dict.fromkeys(numeral(x) for group in ORDER.findall(text) for x in re.findall(NUM, group)))


def prior_users(history):
    return [m['content'] for m in reversed(list(history)) if m['who'] == 'user']


def previous_positions(history):
    for q in prior_users(history):
        points = ordinals(q)
        if points:
            return points
    return []


def positions(question, history):
    points = ordinals(question)
    if not PREVIOUS.search(question) or points:
        return points
    previous = previous_positions(history)
    if not previous:
        return []
    if '中间' in question and len(previous) % 2:
        n = previous[len(previous) // 2]
    elif '最后' in question or '后者' in question:
        n = previous[-1]
    elif '第一个' in question or '前者' in question:
        n = previous[0]
    elif len(previous) == 1:
        n = previous[0]
    else:
        return previous
    offset = OFFSET.search(question)
    if offset:
        size = numeral(offset[2])
        if 1 <= size <= 100:
            return (list(range(n - size, n)) if offset[1] in '前上' else list(range(n + 1, n + 1 + size)))
        return []
    return [n]


def resolve_reference(question, history):
    if not history or not RELATIVE.search(question) or ordinals(question):
        return question
    targets = positions(question, history)
    if not targets or any(n < 1 for n in targets):
        return question
    return RELATIVE.sub('、'.join(f'第{n}' for n in targets) + '阶段', question, count=1)


def program_scope(c, question):
    if not re.search('方案|阶段|环节|流程|项目|分为|步骤', question):
        return
    programs = rows(c, 'SELECT ref AS program,title,current AS ver,disease FROM program WHERE archived=0 ORDER BY length(title) DESC')
    names = [p for p in programs if len(p['title']) > 1 and p['title'] in question]
    candidates = names or [p for p in programs if len(p['disease']) > 1 and p['disease'] in question]
    if len(candidates) == 1:
        return candidates[0]


def stage_parts(stage):
    parts = {}
    for piece in json.loads(stage['sections']):
        heading, body = piece['heading'], piece['text']
        if not heading and re.match(r'^\s*适用时机\s*[:：]', body):
            heading = '适用时机'
        if body:
            parts[heading] = '\n'.join(filter(None, (parts.get(heading), body)))
    return parts


def unavailable_sections(question, refs):
    if not re.search('原文|摘录|开头|栏目|核对|适用时机|阶段目标|进入条件', question):
        return {}
    present = {k for r in refs if r['kind'] == 'stage' for k in r['headings']}
    requested = sorted((k for k in PLAN_HEADINGS if k in question), key=question.index)
    return {k: '未查到' for k in requested if k not in present and '个人' + k not in question}


def prefix_text(body, request):
    match = re.search(r'(?:开头|前)\s*(?:约|的)?\s*(' + NUM + r')\s*个?字', request)
    size = numeral(match[1]) if match else 0
    if size <= 0:
        return body
    count = 0
    for i, ch in enumerate(body):
        count += int(not ch.isspace())
        if count == size and i + 1 < len(body):
            return body[:i+1].rstrip() + '…'
    return body


def plan_material(c, e, question, history, doctor, trace, tools):
    if not e:
        return [], []
    current = e.get('stage')
    follow = bool(re.search('随访|随诊', question))
    explicit = bool(re.search('阶段|环节|流程|方案|适用时机|进入条件|评估与监测|分类干预|治疗与用药|患者教育|转诊与升级', question))
    if not explicit and not follow and 'get_program_guideline' not in tools:
        return [], []
    if not explicit and re.search('预约|个人|只查|只报|几项|多少|只返回', question):
        return [], []
    if SHELF.search(question) and re.search('患教|文章|文献|指南|知识库', question) and not ordinals(question):
        if not re.search('当前(?:管理)?阶段的|另.*方案原文|同时.*方案原文|方案中的', question):
            return [], []
    if not doctor and not current and not follow:
        return [], []

    def fetch():
        sql = 'SELECT position,title,sections FROM stage WHERE ref=? AND ver=?'
        args = (e['program'], e['ver'])
        if not doctor:
            if current:
                sql += ' AND position=?'
                args += (current,)
            else:
                sql += " AND title LIKE '%随访%'"
        return rows(c, sql + ' ORDER BY position', *args)

    if doctor:
        stages = trace.run('get_program_guideline', {'program_id': e['program'], 'version': e['ver']},
                           fetch, lambda v: {'方案': e['title'], '阶段数': len(v),
                                            '阶段标题': [x['title'] for x in v]})
    else:
        stages = fetch()
    requested = positions(question, history)
    named = [x['position'] for x in stages if len(x['title']) >= 2 and x['title'] in question]
    show_current = bool(re.search('(?<!非)当前(?:管理)?阶段|目前所处阶段|现阶段|本阶段', question))
    if not doctor:
        focus = [x for x in stages if (not requested or show_current or x['position'] in requested)]
    elif requested or named:
        focus = [x for x in stages if x['position'] in requested + named or
                 (show_current and x['position'] == current)]
    elif PREVIOUS.search(question) and re.search('前|中间|后者', question) and not show_current:
        focus = []
    elif current:
        focus = [x for x in stages if x['position'] == current]
    elif follow:
        focus = [x for x in stages if '随访' in x['title']]
    else:
        focus = []
    unresolved = not focus and PREVIOUS.search(question) and re.search('前|中间|后者', question)
    outline = [f"{x['position']}. {x['title']}" for x in stages] if doctor and explicit and not unresolved else []
    refs = []
    for stage in focus:
        parts = stage_parts(stage)
        q = question
        if requested and show_current and doctor:
            order = ORDER.search(question)
            if order and re.search('再|另|以及', question[:order.start()]):
                q = question[:order.start()] if stage['position'] == current else question[order.start():]
        asked = [k for k in parts if k and k in q]
        if not asked and follow and '随访安排' in parts:
            asked = ['随访安排']
            if not current:
                asked += [k for k in ('评估与监测', '患者教育与自我管理', '治疗与用药') if k in parts]
        if not asked and (re.search('正文|原文|所有栏目|完整内容|全部内容|方案详情|介绍.*阶段', q)
                          or ('get_program_guideline' in tools and not explicit)):
            asked = list(parts)
        if not doctor:
            asked = [k for k in asked if k in PATIENT_HEADINGS]
            parts = {k: prefix_text(parts[k], q) for k in asked}
        if not asked:
            continue
        body = '\n\n'.join((k + '\n' if k and not parts[k].startswith(k) else '') + parts[k] for k in asked)
        refs.append({'kind': 'stage', 'ref': e['program'], 'version': e['ver'], 'place': str(stage['position']),
                     'title': f'{e["title"]} · {stage["title"]}', 'body': body, 'headings': asked})
    return outline, refs


def normal(s):
    return unicodedata.normalize('NFKC', s).casefold().replace('-', '').replace(' ', '')


def title_matches(title, query):
    return len(title) >= 2 and normal(title) in normal(query)


def chapter_matches(c, ref, chapter):
    heading = re.compile(r'^\s*#*\s*第\s*(' + NUM + r')\s*章(.*)$')
    result = []
    for line in rows(c, 'SELECT page,body FROM page WHERE ref=? AND body LIKE ? ORDER BY page', ref, '%章%'):
        for text in line['body'].splitlines():
            match = heading.match(text)
            if match and numeral(match[1]) == chapter:
                is_directory = sum(bool(heading.match(x)) for x in line['body'].splitlines()) > 1
                result.append((line['page'], text.strip(), '目录' if is_directory else '章标题'))
                break
    return result


def page_hits(c, item, question, trace):
    ref, title = item['ref'], item['title']
    doc = trace.run('get_knowledge_doc', {'doc_id': ref},
                    lambda: rows(c, "SELECT title, state FROM asset WHERE ref=? AND state='已就绪'", ref),
                    lambda x: x[0] if x else '未就绪')
    if not doc:
        return []
    chapter = re.search(r'第\s*(' + NUM + r')\s*章', question)
    page = re.search(r'第\s*(\d{1,6})\s*(?:物理)?页', question)
    if chapter:
        matches = trace.run('grep', {'资料': title, '章节': chapter[0]},
                            lambda: chapter_matches(c, ref, numeral(chapter[1])),
                            lambda batch: {'命中页区': [x[0] for x in batch]})
    elif page:
        matches = [(int(page[1]), '', '')]
    else:
        hits = trace.run('grep', {'资料': title, '查询': '相关段落'},
                         lambda: search(c, question, ['literature'], limit=3, scope=ref),
                         lambda batch: {'命中页区': [x['place'] for x in batch]})
        matches = [(int(x['place']), x['body'], '') for x in hits]
    result = []
    for n, snippet, location in matches:
        def read_match():
            found = rows(c, 'SELECT body FROM page WHERE ref=? AND page=?', ref, n)
            if found and (not snippet or snippet in found[0]['body']):
                return snippet or found[0]['body'].strip()
            return ''
        text = trace.run('read', {'资料': title, '页区': n}, read_match,
                         lambda v: {'页区': n, '摘录字符数': len(v)})
        if text:
            result.append({'kind': 'literature', 'ref': ref, 'version': item['current'], 'place': str(n),
                           'title': title, 'body': text, 'location': location})
    return result


def library_material(s, e, question, history, trace, tools):
    q = question
    if PREVIOUS.search(q) and re.search('那篇|上篇|这篇|该文|上述文献|该指南|刚才的文章|该文章|它的第', q):
        q += ' ' + next((p for p in prior_users(history) if SHELF.search(p)), '')
    if not s.doctor:
        if not e or not re.search('患教|文章|健康教育|科普|宣教|自我监测|《', q):
            return []
        assigned = rows(s.db, f"""SELECT asset AS ref,title,revision AS version,payload FROM {s.task_table}
                            WHERE eid=? AND kind='article' ORDER BY id DESC""", e['id'])
        return [{'kind': 'article', 'ref': t['ref'], 'title': t['title'], 'version': t['version'],
                 'place': '1', 'body': json.loads(t['payload'])['body']} for t in assigned
                if title_matches(t['title'], q) or (len(assigned) == 1 and '《' not in q)]
    if not (SHELF.search(q) or re.search('量表|出处|核对原文|第.{1,5}章', q)
            or {'search_health_articles', 'search_knowledge_base'} & set(tools)):
        return []
    c = s.db
    assets = rows(c, 'SELECT ref,title,state,kind,category,current FROM asset ORDER BY length(title) DESC')
    named = [a for a in assets if title_matches(a['title'], q) or
             (a['kind'] == 'scale' and a['category'] and normal(a['category']) in normal(q))]
    if not named and ('《' in q or re.search('有哪些|分别是|列出|几份|多少|目录|几篇', q)):
        return []
    if not named:
        kinds = []
        if re.search('文章|患教|宣教|健康教育|科普', q) or 'search_health_articles' in tools:
            kinds.append('article')
        if re.search('指南|文献|出处|共识|知识库|NCCN|AML|ELN', q, re.I) or 'search_knowledge_base' in tools:
            kinds.append('literature')
        if re.search('量表|GAD|PHQ|MMAS', q, re.I):
            kinds.append('scale')
        hits = search(c, q, kinds, limit=3) if kinds else []
        named = [a for a in assets if a['ref'] in {x['ref'] for x in hits}]
    refs = []
    found = []
    for kind, tool in [('article', 'search_health_articles'), ('literature', 'search_knowledge_base'), ('scale', 'search_scales')]:
        choices = [x for x in named if x['kind'] == kind]
        if not choices:
            continue
        def available():
            return [a for a in choices if a['state'] in ('已就绪', '启用', '已发布')]
        found += trace.run(tool, {'范围': kind, '名称': [x['title'] for x in choices]}, available,
                           lambda x: {'命中': [a['title'] for a in x]})
    for a in found:
        if a['kind'] == 'literature':
            refs += page_hits(c, a, q, trace)
            continue
        def fetch():
            return rows(c, 'SELECT title,content FROM edition WHERE ref=? AND ver=?', a['ref'], a['current'])
        item = trace.run('get_health_article' if a['kind'] == 'article' else 'get_scale',
                         {'资料': a['title'], '版本': a['current']}, fetch,
                         lambda val: {'正文字符数': len(val[0]['content']) if val else 0})
        if item:
            text = item[0]['content']
            if a['kind'] == 'article' and re.search('末尾|文末|末段|落款', q):
                text = re.split(r'\n\s*\n', text.strip())[-1]
            refs.append({'kind': a['kind'], 'ref': a['ref'], 'version': a['current'], 'place': '1',
                         'title': item[0]['title'], 'body': text})
    return refs
