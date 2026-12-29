import json
import re

import model
import gateway
from budgets import READ, timed
from care import EXPERIENCE, dispatch, save_note, survey_spec
from catalog import j, one, rows, scalar
from core import Fault, day, found, hydrate, integer, require, stamp, text
from evidence import capability_only, mask, prepare
from lookup import PREVIOUS, SOURCES, Trace, prior_users
from records import RECEIPT, case_sources


def list_threads(s, d):
    query = """SELECT c.id,c.title,c.eid,c.updated,e.state,m.name,v.title AS program
               FROM conversation c LEFT JOIN enrollment e ON c.eid=e.id LEFT JOIN member m ON e.member=m.id
               LEFT JOIN version v ON v.ref=e.program AND v.ver=e.ver
               WHERE c.owner=? AND EXISTS(SELECT 1 FROM message WHERE conversation=c.id)"""
    if d.get('eid') is not None:
        eid = s.enrollment(d['eid'], False)['id']
        return rows(s.db, query + ' AND c.eid=? ORDER BY c.updated DESC,c.id DESC', s.owner, eid)
    s.medical()
    return rows(s.db, query + ' ORDER BY c.updated DESC,c.id DESC', s.owner)


def new_thread(s, d):
    eid = s.optional_enrollment(d)
    cid = s.db.execute("INSERT INTO conversation(owner,eid,title,updated) VALUES(?,?,'新会话',?)",
                       (s.owner, eid, stamp())).lastrowid
    return {'id': cid, 'eid': eid}


def thread(s, d):
    conversation = s.dialogue(d.get('id'), False)
    msgs = [hydrate(x, 'context', 'files') for x in rows(s.db,
        'SELECT id,who,content,created,context,files FROM message WHERE conversation=? ORDER BY id', conversation['id'])]
    return {'conversation': conversation, 'messages': msgs}


def quoted(text):
    return [x.strip() for x in re.findall(r'[「“‘"《]([^「」“”‘’"《》\n]{1,500})[」”’"》]', text)]


def intent(question):
    q = question.strip()
    if capability_only(q) or re.search(r'不执行|只回答|只咨询|暂不|先别|取消|暂停|请勿|不要(?!重复)|不发送|不派发|不创建(?:任何|问卷)|'
                 r'无需派发|只查|假设|如果要|说明流程|尚未确认|未确认|不确认|'
                 r'(?:不|别|勿|禁止|不要|无需)(?:再|直接|实际|立即|进行)?(?:下发|创建问卷|发送|派发|发放|分发|执行|发给|发一)', q):
        return None
    # 只在指令部分识别动作。题干本身可以含问号、时间和“完成”等字样。
    command = re.split(r'(?:标题|问卷名(?:称)?|题目|题干|问题|选项)\s*[:：]|[「“‘"《]', q, maxsplit=1)[0]
    command = re.sub(r'\s+', '', command).rstrip('。！!，,：:；;')
    recipient = r'(?:当前|这位|本次)?(?:患者|成员|入组)'
    form = r'(?:一份|一个|一道|一张|一题|单题的?|单选的?|示例|简单的?|不计分的?|全新|新的?|体验|今天|今日){0,6}(?:问卷|体验题)'
    action = r'(?:派发|下发|发送|发放|分发|布置|发)'
    verb = rf'(?:(?:新建|创建)(?:并{action})?|{action})'
    match = re.fullmatch(
        r'(?P<confirmed>(?:我)?(?:已)?确认[，,。:：]?)?'
        r'(?:请|帮我|麻烦|我要|今天|今日|现在|立即|再|只在当前(?:项目|入组|会话)|'
        rf'(?:给|为|向){recipient}){{0,6}}'
        rf'(?:{verb}(?:给{recipient})?{form}|(?:把|将){form}{action})(?:给{recipient})?', command)
    if match:
        return 'confirmed' if match['confirmed'] else 'draft'


def parse_survey(question):
    groups = quoted(question)
    if len(groups) >= 4:
        return survey_spec(dict(title=groups[0], question=groups[1], options=groups[2:]))
    title = re.search(r'(?:标题|问卷名(?:称)?)\s*[:：]\s*([^，。\n；]+)', question)
    problem = re.search(r'(?:问题|题目|题干)\s*[:：]\s*(.*?)(?=\s*[，；。\n]?\s*选项)', question)
    answers = re.search(r'选项\s*[:：]\s*([^。\n；]+)', question)
    if problem and answers:
        return survey_spec(dict(title=title[1] if title else '体验问卷', question=problem[1].strip('，； '),
                                options=[v.strip() for v in re.split(r'[、/,，|]', answers[1])]))
    return None


def draft_message(e, spec):
    opts = '、'.join(spec['options'])
    return (f'请确认本次问卷内容。\n\n收件人：{e["name"]} · {e["title"]} · 入组 {e["id"]}\n标题：{spec["title"]}\n'
            f'题目：{spec["question"]}\n选项：{opts}\n日期：{day()}\n\n单选，不计分。仅本次入组的患者可填，待确认派发。')


def confirmation_target(c, cid, question, confirm):
    explicit = bool(re.fullmatch(r'(?:我)?(?:已)?确认(?:[，, ]?(?:派发|下发|发送|发放)(?:这份|当前|该)?(?:问卷)?)?[。！! ]*', question))
    if confirm is not None:
        require(explicit, '请明确确认当前问卷', 409)
    if not explicit:
        return
    reply = one(c, """SELECT context FROM message WHERE conversation=? AND who!='user' ORDER BY id DESC LIMIT 1""", cid)
    previous = json.loads(reply['context']) if reply else {}
    if previous.get('channel') == 'draft':
        target = previous['confirm']
        require(confirm is None or integer(confirm) == target, '请确认最近一次回显的问卷', 409)
        return target
    if previous.get('channel') == 'receipt':
        item = one(c, 'SELECT id FROM action_request WHERE conversation=? AND task=? ORDER BY id DESC LIMIT 1',
                   cid, previous['task'])
        if item and (confirm is None or integer(confirm) == item['id']):
            return item['id']
    require(confirm is None, '会话已更新，请重新核对待派发内容', 409)
    return 0


def note_operation(s, e, cid, question):
    match = re.fullmatch(r'(?:随访)?记录\s*[:：]\s*(.*)', question, re.S)
    if match:
        body = text(match[1], '随访记录', 3500)
        return (f'请核对「{e["title"]}」随访记录。\n\n{body}\n\n尚未写入。回复“确认记录”后保存至本次入组档案。',
                {'channel': 'note-check', 'body': body})
    if not re.fullmatch(r'确认(?:保存)?记录[。！! ]*', question):
        return
    previous = scalar(s.db, "SELECT context FROM message WHERE conversation=? AND who!='user' ORDER BY id DESC LIMIT 1", cid)
    context = json.loads(previous) if previous else {}
    if context.get('channel') == 'note-saved':
        return '这条随访记录已保存，没有重复写入。', context
    if context.get('channel') != 'note-check':
        return '当前没有待确认的随访记录。请先输入“记录：”和原文。', {'channel': 'notice'}
    docid, count = save_note(s, e['id'], context['body'], legacy_visible=s.legacy_qa)
    return (f'已保存 1 条随访记录，新增 {count} 项观测值。可在档案文档中核对原文。',
            {'channel': 'note-saved', 'document': docid})


def perform(s, conversation, req, question, confirm):
    c = s.db
    if not s.doctor or not conversation['eid']:
        require(confirm is None, '请在医生端的在管个案中确认', 403)
        if s.doctor and (intent(question) or re.match(r'^(?:随访)?记录\s*[:：]|^确认(?:保存)?(?:记录|派发)', question)):
            return '通用助手未绑定患者，未执行操作。请从患者管理进入指定在管项目，再打开 AI 助手。', {'channel': 'notice'}
        return
    e = s.enrollment(conversation['eid'])
    cid = conversation['id']
    if confirm is None:
        note = note_operation(s, e, cid, question)
        if note:
            return note
    confirm = confirmation_target(c, cid, question, confirm)
    if confirm == 0:
        return '当前没有待确认的问卷。请先提供单题问卷内容，本次未派发。', {'channel': 'notice'}
    if confirm:
        action = found(one(c, 'SELECT * FROM action_request WHERE id=? AND conversation=?', integer(confirm), cid), '问卷草稿')
        if action['task']:
            return '这份问卷已派发，请在管理任务中查看。没有重复派发。', {'channel': 'receipt', 'task': action['task']}
        spec = json.loads(action['payload'])
        require(spec['due'] == day(), '派发日期已变，请重新核对草稿', 409)
        aid = action['id']
    else:
        kind = intent(question)
        if not kind:
            if re.fullmatch(r'(?:考虑|要不要|需要)?(?:派发|下发|发送|创建)(?:一份)?(?:体验|示例)?问卷[？?]', question):
                return '你想查询已有问卷，还是新建一份问卷？本次未创建或派发。', {'channel': 'notice'}
            return
        if re.search(r'明天|后天|下周|每[天日周月]|定期|多题|多选|多道|群发|全体|[0-9]+月[0-9]+日|20[0-9]{2}-[0-9]|'
                     r'另一个|其他(?:成员|入组|项目|患者)|[2-9二两三四五六七八九十]([道份]题?|题)|[0-9]+[:：][0-9]{2}', question):
            return '当前个案助手可派发今日单题单选问卷。请核对要求，本次没有创建任务。', {'channel': 'notice'}
        spec = parse_survey(question)
        allow = kind == 'confirmed' and spec is not None
        if not spec:
            if ('体验' not in question and '示例' not in question) or quoted(question) or re.search('标题|题目|选项|问题', question):
                return '请提供问卷标题、单选题目和至少两个选项。先核对文字，确认后再派发。', {'channel': 'notice'}
            spec = EXPERIENCE.copy()
            if not s.legacy_qa:
                spec['title'] = '阅读体验问卷'
        spec['due'] = day()
        aid = c.execute('INSERT INTO action_request(conversation,request_key,payload) VALUES(?,?,?)',
                        (cid, req, j(spec))).lastrowid
        if not allow:
            return draft_message(e, spec), {'channel': 'draft', 'confirm': aid}
    result = dispatch(s, {**spec, 'kind': 'survey', 'confirmed': True, 'eid': e['id']})
    c.execute('UPDATE action_request SET task=? WHERE id=?', (result['id'], aid))
    header = '同一问卷已存在，本次未重复派发。' if result['duplicate'] else (
        '已派发 1 项任务。' if s.legacy_qa else '已创建 1 项任务，请核对链接后手动转发。')
    answer = (f'{header}\n\n项目：{e["title"]}\n问卷：{spec["title"]}\n'
              f'题目：{spec["question"]}\n选项：{"、".join(spec["options"])}\n'
              f'截止日期：{spec["due"]}\n\n单选，不计分。未发送站外通知。')
    return answer, {'channel': 'receipt', 'task': result['id']}


def files_for(s, d, conv):
    ids = d.get('files', [])
    require(isinstance(ids, list), '附件格式错误')
    if ids:
        s.medical()
    result = []
    for file_id in ids:
        r = found(one(s.db, 'SELECT id,name FROM attachment WHERE id=? AND eid IS ? AND owner=?',
                      integer(file_id), conv['eid'], s.owner), '附件')
        result.append(r)
    return result


def add_msg(c, cid, req, who, content, context=None, files=None):
    c.execute('INSERT INTO message(conversation,who,content,created,context,files,req) VALUES(?,?,?,?,?,?,?)',
              (cid, who, content, stamp(), j(context or {}), j(files or []), req))
    if who == 'user':
        c.execute("UPDATE conversation SET title=? WHERE id=? AND title='新会话'", (content[:30], cid))
    c.execute('UPDATE conversation SET updated=? WHERE id=?', (stamp(), cid))


def recent_history(c, cid):
    return rows(c, """SELECT who,content FROM (SELECT m.id,m.who,m.content FROM message m
                WHERE m.conversation=? AND m.who IN ('user','assistant')
                AND EXISTS (SELECT 1 FROM message a WHERE a.conversation=m.conversation
                AND a.req=m.req AND a.who='assistant' AND a.context NOT LIKE '%"channel":"note-%')
                ORDER BY m.id DESC LIMIT 6) ORDER BY id""", cid)


def plan_reads(s, eid, question, history, selector):
    if not selector or not s.doctor or capability_only(question) or intent(question):
        return {}
    if '《' in question and not re.search('回执|个案|患者|病程|任务|安排|进度|问卷|方案|阶段|之前|上次|反馈|已交过',question):
        from reader import authorized, match_names
        if any(group for _, group in match_names(authorized(s.db),question)):
            return {'names':['search_knowledge_base'], 'ms':0, 'source':'指名查阅'}
    permitted = SOURCES if eid else {k: v for k, v in SOURCES.items() if k.startswith('search_') or k == 'get_program_guideline'}
    member = s.member(s.enrollment(eid)['member']) if eid else None
    previous = prior_users(history)[:1] if PREVIOUS.search(question) and not RECEIPT.search(question) else []
    return selector(mask(question, member), [mask(t[:900], member) for t in previous], permitted)


def page_locations(citations, answer):
    matches = {}
    for hit in citations:
        if hit.get('location') and hit['kind'] == 'literature':
            matches.setdefault(hit['title'], {})[str(hit['place'])] = hit['location']
    covered = {a or b for a, b in re.findall(r'第\s*(\d+)\s*页|页区\s*(\d+)', answer)}
    notes = []
    for title, pages in matches.items():
        if len(pages) > 1 and (len(matches) > 1 or not pages.keys() <= covered):
            notes.append('《' + title + '》' + '，'.join(f'{label} · 第 {n} 页区' for n, label in pages.items()))
    return '\n'.join(notes)


def incomplete(data, citations, question):
    lines = ['原文待核对', *data['阅读缺口']]
    panels = gateway.local_sections({'系统记录':data.get('系统记录',{})},question)
    for key in ('待处理','个人安排','已知记录'):
        if panels[key]:
            lines.append(key+'\n'+'\n'.join(panels[key]))
    positions = list(dict.fromkeys(x['title']+f" v{x['version']} · 页区 {x['place']}"
                                   for x in citations if x['kind']=='literature'))
    if positions:
        lines.append('可核对位置\n'+'\n'.join(positions[:12]))
    if any('冲突' in x for x in data['阅读缺口']):
        for row in data.get('参考摘录',[]):
            if isinstance(row,dict):
                lines.append(row['来源']+'\n'+row['正文'])
    return '\n\n'.join(lines), dict(channel='records', boundary='原文待核对')


@timed(READ)
def respond(s, d, emit, engine=None, selector=None):
    c = s.db
    req = text(d.get('request'), '本次请求编号', 100)
    question = text(d.get('content'), '问题', 4000)
    confirmation = d.get('confirm')
    immediate = None
    with c:
        c.execute('BEGIN IMMEDIATE')
        s.revalidate()
        conv = s.dialogue(d.get('id'))
        cid, eid = conv['id'], conv['eid']
        require((eid is None and d.get('eid') is None) or (eid and eid == integer(d.get('eid'))),
                '当前会话与入组不一致', 409)
        files = files_for(s, d, conv)
        old = one(c, "SELECT * FROM message WHERE conversation=? AND who='user' AND req=?", cid, req)
        if old:
            require(old['content'] == question and json.loads(old['files'] or '[]') == files,
                    '重复请求的内容不同', 409)
            previous = one(c, "SELECT content,context FROM message WHERE conversation=? AND who='assistant' AND req=?",
                           cid, req)
            if not previous and scalar(c, "SELECT 1 FROM message WHERE conversation=? AND req=? AND who='error'", cid, req):
                raise Fault('上次未能完成回复，请重新提问', 409)
            require(previous, '上次回复尚未完成，请刷新会话', 409)
            immediate = previous['content'], json.loads(previous['context'])
        else:
            add_msg(c, cid, req, 'user', question, files=files)
            immediate = perform(s, conv, req, question, confirmation)
            if immediate:
                add_msg(c, cid, req, 'assistant', immediate[0], immediate[1])
            else:
                history = [] if s.doctor and capability_only(question) else recent_history(c, cid)
    if immediate:
        answer, context = immediate
        emit('delta', {'text': answer})
    else:
        trace = Trace(emit if s.doctor else None)
        try:
            plan = plan_reads(s, eid, question, history, selector or (model.select_tools if not engine else None))
            tools = plan.get('names', ())
            with c:
                c.execute('BEGIN')
                s.revalidate()
                s.dialogue(cid)
                messages, citations = prepare(s, eid, question, history, trace=trace, tools=tools)
            # 工具卡实时返回。推理中的文字先留在服务端，避免撤权或中断后仍显示部分过期结论。
            data = json.loads(messages[-1]['content']).get('当前资料', {})
            if s.doctor and data.get('阅读缺口'):
                answer, metrics = incomplete(data, citations, question)
            else:
                answer, metrics = (engine or model.complete)(messages, lambda _: None)
            context = {'channel': 'model', 'sources': citations, **metrics}
            if s.doctor:
                context.update(tools=trace.calls, selection=plan)
                if trace.reading and (trace.reading.calls or trace.reading.gaps):
                    context['reading'] = {k:v for k,v in trace.reading.report().items() if k!='calls'}
                    context['reading']['gaps'] = trace.reading.gaps
                    context['reading']['prompt_chars'] = sum(len(x['content']) for x in messages)
                if eid and not s.legacy_qa:
                    context['case_sources'] = case_sources(data.get('系统记录', {}))
                locations = page_locations(citations, answer)
                if locations and re.search('出处|来源|页码|第几页|章.*标题|目录', question):
                    tail = '\n\n核对位置\n' + locations
                    answer += tail
                    context['locations'] = locations
            with c:
                c.execute('BEGIN IMMEDIATE')
                s.revalidate()
                s.dialogue(cid)
                require(prepare(s, eid, question, history, tools=tools) == (messages, citations),
                        '病程或可用资料已变化，请重新提问', 409)
                add_msg(c, cid, req, 'assistant', answer, context)
            emit('delta', {'text': answer})
        except Fault as error:
            with c:
                add_msg(c, cid, req, 'error', error.reason, {'channel': 'error', 'tools': trace.calls if s.doctor else []})
            raise
    emit('done', {'id': cid, 'context': context})
