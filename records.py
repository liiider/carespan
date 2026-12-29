import datetime as dt
import json
import re
import case_review
import concepts
import course
import workload

from inbox import by_title, current_plan, legacy_plan, plans, public_progress
from care import observed_values
from catalog import one, rows, scalar
from core import day, stamp

SURVEY = re.compile('问卷|随访表|题目|题干|选了|答案|填[写答了]|量表|选择|答了|看清|提交|体验|所选|作答|选项|勾选')
TASKS = re.compile('任务|待办|完成|随访|随诊|待做|打卡|已办|逾期|嘱托')
WORKLOAD = re.compile('工作台|待办|待处理|待交|待提交|待反馈|待转发|待补充|应跟进|应发|超时|逾期|'
                      '没交|未交|未提交|未处理|要处理|要反馈|要跟进|需处理|还没交|未完成的?任务')
FOLLOW = re.compile('随访|随诊')
APPOINTMENT = re.compile('预约|复诊|下次复查|挂号|(?:医院|门诊)的?号|就诊时间|约到号')
BOOKING = re.compile(APPOINTMENT.pattern + '|日程|哪一天')
PATH = re.compile('旅程|推荐|个人随访安排|当前阶段计划|随访计划|随访契约|下[一]?[次回趟].{0,4}随[访诊]|下次安排|安排|计划|随[访诊].{0,5}(哪天|时间|日期|几号|什么时候)')
REPLY = re.compile('回复|反馈|回了|回我|回过|怎么说|说了什么|答复|回应|回信|回执|回音|回话|回消息|'
                   '(?:医生|医师|大夫|护士|团队).{0,12}(?:回没|留言|写[了的]|说[的了]|交代|怎么回|咋说|说啥)')
REPORT = re.compile('报告|原件|附件|化验单|检查单|检验单|片子|报告单|拍的片')
STATUS = re.compile('交上|提交|收到|已阅|看了|看到|看过|转交|上传|进度|交了|交过|交没|收没|交给|收着|查收|'
                    '传成功|传上|发过去|交成功|传过去|收妥|收件|签收|交付')
INSTRUCTIONS = re.compile('要带|需要带|带哪些|准备|如何上传|怎么上传|注意事项|如何提交|怎么提交|要提交什么|需要.{0,4}材料|哪些报告|'
                          '(?:还要|需要|要不要|要再|需不需要).{0,4}(?:补充|带|发|传|交|原件|报告)|如何补|怎么补|补哪些')
PAST_FORM = re.compile('选了什么|填了什么|怎么(?:填[写答]?|写|选)的|上次.{0,12}(?:作答|答了|选择|填了|选了)|'
                       '我.{0,4}(?:上次|之前)的答案|(?:回执|问卷|随访表|量表).{0,30}(?:答案|勾选|作答|选了|选的|填了什么)')
EDITION = re.compile('第几版|哪个版|哪一?版|什么版本|什么版号')
RECEIPT = re.compile(r'回执\s*(?:编号|号码?|单号)?\s*[#＃第:：是为]?\s*(\d+)\s*号?')
MORE_RECEIPT = re.compile(r'(?:和|与|以及|、|，|,)\s*(?:回执\s*(?:编号|号码?|单号)?)?\s*'
                          r'[#＃第:：]?\s*(\d+)(?!\d|\s*[年月日天次份页./-])\s*号?')
LATEST = re.compile('最近一次|上一?次|最新|最后一次')
OUTSTANDING = re.compile('还?(?:要|需要?|得)(?:做|填|交|提交)什么|(?:待交|待填写|待提交|没交|未交|未完成).{0,4}(?:任务|问卷|随访表)|'
                         '(?:任务|问卷|随访表).{0,4}(?:没交|没提交|没填|没做|没完成|未交|待交|待提交|未提交|未完成)')


def query_date(q):
    date = next((day(offset) for word, offset in [('昨天', -1), ('昨日', -1), ('前天', -2),
                                                ('今天', 0), ('今日', 0), ('明天', 1), ('明日', 1), ('后天', 2)] if word in q), None)
    explicit = re.search(r'(?:(\d{4})[-年/])?(\d{1,2})[-月/](\d{1,2})日?', q)
    if explicit:
        year, month, date_day = explicit.groups()
        date = f'{year or day()[:4]}-{int(month):02}-{int(date_day):02}'
    return date


def receipt_number(q):
    ids = set(RECEIPT.findall(q))
    if not ids:
        return None
    if len(ids) != 1 or len(next(iter(ids))) > 18:
        return -1
    return int(next(iter(ids)))


def receipt_list(q):
    """并列回执共享后面的问法。保留每个编号原有的日期、类型和标题约束。"""
    first=RECEIPT.search(q)
    if not first or '《' in q[:first.end()] and q[:first.end()].rfind('《')>q[:first.end()].rfind('》'):
        return []
    end=first.end()
    codes=[first[1]]
    while True:
        match=MORE_RECEIPT.match(q,end)
        if not match:
            break
        codes.append(match[1])
        end=match.end()
    if len(codes)==1 or RECEIPT.search(q,end):
        return []
    return [(code,q[:first.start()]+'回执 '+code+' '+q[end:]) for code in dict.fromkeys(codes)]


def match_progress(c, eid, q, *, doctor=False):
    date, chosen = query_date(q), receipt_number(q)
    report = bool(REPORT.search(q))
    # 医生问某号回执关联的原件时，原件可来自另一份提交，不能用「本次含附件」过滤掉目标。
    exact = doctor and chosen is not None
    data = public_progress(c, eid, date=date, report=report and not exact, handoff='转交' in q and not exact,
                           receipt=chosen, question=q)
    # 同日同类多次提交时，用可核对的回执号消歧，绝不拼接另一事项的回复。
    overview = (doctor and not date and not report and not re.search('转交|《|那一|那份|哪一|某次', q)
                and re.search('病程|历次|上次以来|回顾', q))
    ambiguous = (len(data['statuses']) > 1 and (report or REPLY.search(q)) and not overview
                 and not re.search('全部|所有|分别', q))
    if ambiguous:
        data['replies'] = []
    return data, date, ambiguous


def receipt_options(matches, choices, prompt):
    for x in matches[:5]:
        if x['receipt']:
            choices.append({'receipt': x['receipt'], 'title': x['title'], 'time': x.get('submitted') or x['created'],
                            'prompt': f"回执 {x['receipt']} {prompt}"})


def patient_history(c, eid, question, choices, *, editions=False):
    """从本人正式派发的任务核对回执，只读取回答所需的作答或版号。"""
    receipt, date = receipt_number(question), query_date(question)
    if editions:
        query = """SELECT t.title,t.revision,t.created,b.id AS receipt FROM task t
            JOIN enrollment e ON e.id=t.eid
            LEFT JOIN todo b ON b.task=t.id AND b.eid=t.eid AND b.member=e.member AND b.kind='submission'
            WHERE t.eid=? AND t.kind IN ('article','scale') AND t.revision IS NOT NULL
            AND EXISTS(SELECT 1 FROM task_link l WHERE l.task=t.id AND l.eid=t.eid AND l.member=e.member)
            AND (? IS NULL OR b.id=?) AND (? IS NULL OR substr(t.created,1,10)=?) ORDER BY t.id DESC"""
    else:
        query = """SELECT t.title,t.response,t.submitted,b.id AS receipt FROM task t
            JOIN enrollment e ON e.id=t.eid
            JOIN todo b ON b.task=t.id AND b.eid=t.eid AND b.member=e.member AND b.kind='submission'
            WHERE t.eid=? AND t.kind IN ('survey','scale') AND t.submitted IS NOT NULL
            AND (? IS NULL OR b.id=?) AND (? IS NULL OR substr(t.submitted,1,10)=?)
            ORDER BY t.submitted DESC,t.id DESC"""
    matches = by_title(rows(c, query, eid, receipt, receipt, date, date), question)
    if not matches:
        return '未查到对应的任务版本。' if editions else '未查到对应的已提交问卷或量表。'
    if len(matches) > 1 and not LATEST.search(question):
        receipt_options(matches, choices, '当时是第几版？' if editions else '我选了什么？')
        if not choices:
            return '请告诉我当时收到的文章或量表标题。'
        return '您想查哪一份？请发送对应的回执号。\n' + '\n'.join(
            f"回执 {x['receipt']}　{x['time']}　{x['title']}" for x in choices)
    target = matches[0]
    pointer = f"回执 {target['receipt']} · " if target['receipt'] else ''
    if editions:
        return pointer + f"当时发给您的是《{target['title']}》第 {target['revision']} 版。"
    return pointer + target['title'] + ' · ' + target['submitted'][:10] + '\n' + '\n'.join(
        x['label'] + '　' + str(x['answer']) for x in json.loads(target['response']))


def outstanding(s, eid, question):
    """按任务日核对尚未提交的事项。链接失效不代表已提交，也不提供重签入口。"""
    date = query_date(question)
    week = re.search('本周|这周|上周|下周', question)
    explicit = OUTSTANDING.search(question)
    if not (explicit or ((date or week) and re.search('任务|待办|待交|还要交|没交', question)
                         and not STATUS.search(question))):
        return None
    now = stamp()
    tasks = by_title(workload.tasks(s.db, now, eid=eid, titles=True), question)
    if date:
        tasks = [x for x in tasks if x['due'] == date]
        label = '今日' if date == now[:10] else date + ' '
    elif week:
        today = dt.date.fromisoformat(now[:10])
        start = today + dt.timedelta(days={'上周': -7, '下周': 7}.get(week[0], 0) - today.weekday())
        end = (start + dt.timedelta(days=7)).isoformat()
        tasks = [x for x in tasks if start.isoformat() <= x['due'] < end]
        label = week[0]
    else:
        label = ''
    if label:
        heading = f'{label}待办 {len(tasks)} 项。'
    elif not tasks:
        return '目前没有待提交的任务。'
    else:
        heading = f'还有 {len(tasks)} 项待提交。'
    lines = [heading]
    for item in tasks[:10]:
        prefix = '' if date else (item['due'] or '') + '　'
        suffix = '' if item['link_expires'] else '（请联系医生重新发送链接）'
        lines.append(prefix + item['title'] + suffix)
    if len(tasks) > 10:
        lines.append('仅列出前 10 项，可以按日期查询。')
    return '\n'.join(lines)


def patient_readings(s, eid, question):
    """只读本人在本次入组的原始任务中填写的值，按实测时间倒排，缺测也占一次。"""
    s.patient()
    person = s.enrollment(eid)
    receipt, date = receipt_number(question), query_date(question)
    count = re.search(r'(?:最近|近|上|前|最后)([一二两三四五六七八九十\d]+)[次条笔个]', question)
    numbers = dict(zip('一二三四五六七八九十', range(1, 11)), 两=2)
    limit = 1 if LATEST.search(question) else 5
    if count:
        limit = int(count[1][:3]) if count[1].isdecimal() else numbers.get(count[1], 11)
    if not 1 <= limit <= 10 or re.search('第.{1,3}次|最早|全部|所有|平均|趋势|比较|变化', question):
        return '这里只能按时间查本人最近 1 到 10 次填报，请说明要查几次或具体日期。'
    matches = rows(s.db, """SELECT r.observed,r.value,r.missing,r.metric,b.id AS receipt,t.title
              FROM reading r JOIN document d ON d.eid=r.eid AND d.id=r.document AND d.kind='监测记录'
              JOIN task t ON t.eid=d.eid AND t.id=d.task AND t.kind='monitor' AND t.submitted IS NOT NULL
              JOIN todo b ON b.eid=t.eid AND b.task=t.id AND b.member=? AND b.kind='submission'
              WHERE r.eid=? AND r.category='患者自述' AND r.previous IS NULL AND r.version=1
              AND (? IS NULL OR b.id=?) AND (? IS NULL OR substr(r.observed,1,10)=?)
              ORDER BY r.observed DESC,r.id DESC""", person['member'], eid, receipt, receipt, date, date)
    matches = by_title(matches, question)
    periods = (('晨间|早晨|早上|晨起|早间|上午|今早', '晨|早|上午'), ('晚间|晚上|睡前|夜间', '晚|夜|睡前'),
               ('下午', '下午'), ('餐前', '餐前'), ('餐后', '餐后'), ('空腹', '空腹'))
    for x in matches:
        x['metric'] = json.loads(x['metric'])
    labels = {x['metric']['label'] for x in matches if x['metric']['label'] in question}
    filters = [pattern for term, pattern in periods if re.search(term, question)]
    filters.extend(t for t in ('血糖', '血压', '体温', '心率', '体重', '血氧') if t in question)
    matches = [x for x in matches if (not labels or x['metric']['label'] in labels)
               and all(re.search(pattern, x['metric']['label']) for pattern in filters)]
    if not matches:
        return '本次随访未查到对应的自测填报。这里只能查您在本项目提交的记录。'
    if len({x['metric']['label'] for x in matches}) > 1:
        return '请说明要查哪一项自测记录。' + '、'.join(dict.fromkeys(x['metric']['label'] for x in matches))
    parts = ['患者自述 · 仅列出您当时填报的内容']
    for x in matches[:limit]:
        metric = x['metric']
        raw = '未测 · ' + x['missing'] if x['value'] is None else (str(x['value']) + ' ' + metric.get('unit', '')).strip()
        when = re.sub(':00$', '', x['observed']) if len(x['observed']) == 19 else x['observed']
        parts.append(f"{when}　回执 {x['receipt']}\n{metric['label']}　{raw}")
    if count and len(matches) < limit:
        parts.append(f'在本次随访中仅查到以上 {len(matches)} 次填报。')
    return '\n'.join(parts)


def patient_answer(s, eid, question, choices=None, *, reply_only=False, status_only=False):
    """回执、预约、已公开文字不经模型改写。"""
    s.patient()
    s.enrollment(eid)
    if choices is None:
        choices = []
    if re.search('找医生|转人工|想.{0,4}提交给医生|怎么.{0,4}转交', question):
        return '在下方输入问题，点“提交给医生”，核对问题和附件后确认提交。'
    group=receipt_list(question)
    if group:
        if len(group)>5:
            return '请分开查询，每次最多核对五张回执。'
        lines=[]
        for code,query in group:
            result=patient_answer(s,eid,query,choices,reply_only=reply_only,status_only=status_only)
            label='回执 '+code
            if result and label in result:
                lines.append(result)
            else:
                lines.append(label+'　'+(result or '未查到可公开的记录。'))
        return '\n\n'.join(lines)
    if re.search('当时|上次|发给我|之前|派发|收到的|回执', question) and EDITION.search(question):
        return patient_history(s.db, eid, question, choices, editions=True)
    if PAST_FORM.search(question) and (not REPORT.search(question) or re.search('问卷|量表|随访表', question)):
        return patient_history(s.db, eid, question, choices)
    if not (REPORT.search(question) or REPLY.search(question) or re.search('怎么填|如何填|怎么选|题意|材料|资料', question)):
        pending = outstanding(s, eid, question)
        if pending:
            return pending
    if re.search('怎么填|如何填|怎么选|题意', question):
        active = rows(s.db, """SELECT t.title,t.payload FROM task t JOIN task_link l ON l.task=t.id AND l.eid=t.eid
            WHERE t.eid=? AND t.kind IN ('survey','scale') AND t.submitted IS NULL AND t.terminated IS NULL
            AND l.revoked_at IS NULL AND l.consumed_at IS NULL AND l.expires>? ORDER BY t.id DESC""", eid, stamp())
        active = by_title(active, question)
        if len(active) > 1:
            return '请告诉我本次随访的标题。'
        if not active:
            return '未查到正在填写的题目，请联系医生。'
        questions = json.loads(active[0]['payload'])['questions']
        return active[0]['title'] + '\n' + '\n'.join(
            x['label'] + '　' + ' / '.join(o['label'] for o in x['options']) for x in questions
        ) + '\n未查到其他填写说明。'
    reply = REPLY.search(question)
    report = REPORT.search(question)
    status = STATUS.search(question)
    # “我已经交过了”常是材料问题的背景。只在确实询问提交状态时优先返回回执。
    check_status = re.search('交上|收到了?[没吗嘛]|交过了?[没吗嘛]|交了吗|有没有收到|是否收到|回执', question)
    if not reply and INSTRUCTIONS.search(question) and not check_status:
        return None
    plan = PATH.search(question) and not re.search('方案|原文|通用|旅程|推荐|契约', question)
    booking = APPOINTMENT.search(question)
    if not (reply or report or status or plan or booking or re.search('内部备注|内部记录|未公开', question)):
        return None
    data, date, ambiguous = match_progress(s.db, eid, question)
    parts = []
    if ambiguous:
        receipt_options(data['statuses'], choices, '报告收到了吗？医生回复了吗？' if report else '医生回复了吗？')
        parts.append('您想查哪一份？请发送对应的回执号，例如“回执 ' + str(data['statuses'][0]['receipt']) + '”。')
    if ambiguous or (not reply_only and (status_only or status or report or RECEIPT.fullmatch(question.strip(' 。！？?')))):
        records = data['statuses']
        label = '报告' if report else '提交'
        for x in records[:5]:
            parts.append(f"回执 {x['receipt']}　{x['created']}　{x['title']}" +
                         ('（含报告）' if x['report'] else '') + ' · ' + x['status'])
        if not records:
            parts.append('未查到' + (date + ' 的' if date else '') + label + '记录。')
        if report and records:
            parts.append('报告尚未解析，请联系医生核对原件。')
    if reply and not ambiguous and not status_only:
        prefix = len(data['statuses']) > 1 or RECEIPT.search(question)
        parts.append('医生回复\n' + '\n'.join((f"回执 {x['receipt']}　" if prefix else '') + x['content']
                                     for x in data['replies'][:5]) if data['replies']
                     else '未查到医生公开的回复。')
    if plan:
        parts.append('随访安排\n' + '\n'.join(x['due'] + ' ' + x['content'] for x in data['plans'])
                     if data['plans'] else '未查到已登记的个人随访安排。')
    if booking:
        parts.append('未查到已登记的个人预约。')
    return '\n'.join(parts) or '未查到可公开的记录。'


def project_list(s):
    s.medical()
    return {'管理方案': [f'{p["title"]} v{p["current"]}' for p in rows(s.db,
            'SELECT title,current FROM program WHERE archived=0 ORDER BY rowid')],
            '本机在管入组数': scalar(s.db, "SELECT count(*) FROM enrollment WHERE state='在管'"),
            '知识目录': rows(s.db, 'SELECT kind AS 类别,title AS 名称,state AS 状态 FROM asset ORDER BY rowid')}


def case_sources(facts):
    """只从服务端本轮取到的结构化字段生成入口，绝不把回答或患者原话当作跳转目标。"""
    links = {}
    def add(kind, key):
        if type(key) is int and key > 0:
            links[kind, key] = dict(kind=kind, id=key)
    if facts.get('阶段确认'):
        add('document', facts['阶段确认']['档案'])
    for name in ('上次以来的变化', '随访记录', '原始资料', '近期病程', '最近填答记录', '提交状态',
                 '医生公开回复', '对应反馈', '监测序列', '观测记录', '待补充与待核实', '未解决事项'):
        for x in facts.get(name, []):
            for point in (x.get('current'), x.get('previous'), x):
                if point:
                    add('document', point.get('档案') or point.get('来源档案') or point.get('document'))
                    add('receipt', point.get('回执') or point.get('receipt') or point.get('todo'))
    return list(links.values())


def task_facts(tasks, question, patient):
    kinds = {'survey': '问卷', 'scale': '量表', 'article': '患教', 'instruction': '嘱托', 'report': '报告', 'monitor': '监测记录'}
    active, stopped, done = [], [], []
    for t in tasks:
        if t['submitted'] is not None:
            done.append(t)
        elif t.get('terminated') is not None or t.get('termination_reason'):
            # 少数旧入组未登记结束时间，迁移仍会保留终止原因。
            stopped.append(t)
        else:
            active.append(t)
    today = day()
    info = {'今日待交数': sum(t['due'] == today for t in active),
            '今日完成数': sum(t['submitted'][:10] == today for t in done),
            '逾期未完成数': sum(t['due'] < today for t in active),
            '已终止数': len(stopped), '历史逾期数': sum(t['due'] < (t.get('terminated') or today)[:10] for t in stopped),
            '未完成总数': len(active), '已完成总数': len(done)}
    if patient:
        info['今日待办数'] = info['今日待交数']
    if patient and FOLLOW.search(question) and not re.search('几项|今天|统计|数量|逾期', question):
        info = {k: v for k, v in info.items() if k in ('未完成总数', '已完成总数', '已终止数', '历史逾期数')}
    display = [{'类型': kinds[t['kind']], '标题': t['title'], '任务日': t['due'], '状态': state}
               for items, state in ((active, '待办' if patient else '患者待交'), (done, '已完成'),
                                    (stopped, '已终止')) for t in items[:20]][:20]
    result = {'任务统计': info, '任务清单': display or '清单已查询，共 0 项。'}
    if patient and FOLLOW.search(question):
        result['任务清单'] = {'未完成': [x for x in display if x['状态'] == '待办'],
                          '已终止': [x for x in display if x['状态'] == '已终止'],
                          '已完成': [{'标题': t['title'], '完成日': t['submitted'][:10]} for t in done[:20]]}
        result['任务统计']['全部任务总数'] = len(tasks)
    return result


def survey_rows(c, eid, completed, doctor, trace):
    summary, answers, details = [], [], []
    for t in completed[:2]:
        docs = rows(c, """SELECT id,kind,headline FROM document WHERE eid=? AND task=? AND kind IN ('问卷','量表','打卡') ORDER BY id""", eid, t['id'])
        summary.extend(d['headline'] for d in docs)
        submitted = json.loads(t['response'])
        survey = t['kind'] == 'survey'
        label = '问卷' if survey else '量表'
        source = 'questionnaire' if survey else 'scale'
        answers.append({label: t['title'], '提交日': t['submitted'][:10],
                        '作答': [{'题目': v['label'], '选择': v['answer']} for v in submitted]})
        if t.get('receipt'):
            answers[-1]['回执'] = t['receipt']
        if not doctor:
            answers[-1].update(任务类型=source, 任务状态='completed')
            continue
        for d in docs:
            def entry():
                raw = one(c, """SELECT d.kind,d.created,t.payload FROM document d
                       JOIN task t ON d.task=t.id AND d.eid=t.eid WHERE d.id=? AND d.eid=? AND t.id=?""",
                          d['id'], eid, t['id'])
                if not raw:
                    return {}
                result = {'记录时间': raw['created'], '标题': t['title'], '摘要': d['headline']}
                if raw['kind'] in ('问卷', '量表'):
                    result.update({'来源类型': source, '记录': label + '提交',
                                   '问题与选项': [{'题目': x['label'], '备选': [o['label'] for o in x['options']]}
                                               for x in json.loads(raw['payload'])['questions']]})
                elif raw['kind'] == '打卡':
                    result.update({'来源类型': 'task_record', '记录': '任务填答记录'})
                return result
            detail = trace.run('get_record_entry', {'entry_id': d['id']}, entry,
                               lambda data: {'来源': data.get('来源类型'), '字段': list(data)})
            if detail:
                details.append(detail)
    result = {'提交次数': len(completed), '最近填答记录': answers, '档案摘要': summary}
    if doctor:
        result['档案详情'] = details
    elif summary:
        result['档案摘要'] = [x.split('：', 1)[0] for x in summary]
        result['档案摘要说明'] = {'摘要条数': len(summary), '正式文档类型': '未查到'}
    return result


def journey(c, eid, question, *, for_context=False):
    info = one(c, 'SELECT version FROM journey_state WHERE eid=?', eid) or {}
    version = info.get('version')
    count = scalar(c, 'SELECT count(*) FROM decision WHERE eid=?', eid)
    result = {'旅程版本': version or '未查到', '推荐条数': count if version or count else '未查到',
              '个人随访安排': current_plan(c, eid)}
    if not for_context or (re.search('原有|历史|以前|旧|当时', question) and '旅程' in question):
        old = legacy_plan(c, eid)
        if old:
            # 保留旧旅程读取接口，生成上下文只在明确问历史时给出另行标注的旧值。
            result['历史旅程安排（待核对）' if for_context else '个人随访安排'] = old
    if re.search('依据|原因|理由|哪些推荐|建议内容|推荐内容|推荐是什么|推荐有哪些', question):
        result['推荐依据'] = rows(c, 'SELECT title,reason,basis FROM decision WHERE eid=? ORDER BY id', eid)
    return result


def inventory(s, e, q, trace, tools, *, verify=()):
    if s.doctor and concepts.REVIEW_DUE.matches(q):
        eid = e['id'] if e else None
        facts = trace.run('get_patient_profile' if eid else 'review_due',
                          {'enrollment_id': eid} if eid else {'范围': '仅在管汇总'},
                          lambda: workload.review_due(s, eid),
                          lambda result: {k: result[k] for k in ('截止', '到期安排', '到期待核对', '口径')})
        return {concepts.REVIEW_DUE.name: facts}
    if not e:
        if WORKLOAD.search(q):
            return workload.summary(s)
        if re.search('《|文献|知识库|手册|笔记|指南|原文',q) and not re.search(
                '哪些文献|有哪些|哪几|多少|目录|几篇|几份|方案|在管|列表|汇总',q):
            return {}
        return project_list(s)
    eid, c = e['id'], s.db
    direct = not verify and (SURVEY.search(q) or PAST_FORM.search(q) or 'get_record_entry' in tools)
    if (REPORT.search(q) or REPLY.search(q)) and not (re.search('问卷|量表|选项|题目', q) or PAST_FORM.search(q)):
        direct = False
    archive = re.search('档案|文档|原始资料|记录来源', q)
    dispatch_query = direct and re.search('派发|下发|发给|发放|发送|分发', q)
    counts = '待处理与待交' in verify or re.search('待办|待处理|待交|待提交|未交|未处理|任务|完成|打卡|逾期|终止', q)
    wants_task = bool(counts or (TASKS.search(q) and not re.search('文章|文献|问卷|阶段目标|方案原文', q)))
    wants_journey = s.doctor and ('个人安排' in verify or PATH.search(q) or 'get_patient_journey' in tools)
    review = s.doctor and re.search('病程|变化|转交|患者问题|原始资料|医生记录|随访记录|医生确认|个案摘要|未解决|未处理|最近情况|近期情况|待处理|起草|草拟|上次以来|患者.{0,5}问了|上次记录|最近的记录|患者近况|病史|病情摘要', q)
    review = review or (s.doctor and case_review.NOTE.search(q))
    monitor = s.doctor and (case_review.READING.search(q) or case_review.MISSING.search(q)
                            or re.search('数值|指标|趋势',q))
    wants_stage = s.doctor and (review or '阶段' in q)
    wants_profile = (review or monitor or direct or archive or wants_task or wants_journey or wants_stage or 'get_patient_profile' in tools or
                     re.search('观测|测评|指标|血压|血糖|体重|报告|作业|入组日', q))

    def read_profile():
        receipts = None
        result = {'当前项目': e['title'], '方案版本': f'v{e["ver"]}'}
        if s.doctor and WORKLOAD.search(q) and (not REPORT.search(q) and not RECEIPT.search(q)):
            result.update(workload.summary(s, eid))
        if s.bound_member is None:
            result['当前阶段'] = e['stage_title'] or '未记录'
        if wants_stage:
            confirmation = course.stage_fact(s, e)
            if confirmation:
                result['阶段确认'] = confirmation
        if re.search('入组|加入|随访', q):
            result['入组日'] = e['started'][:10]
        if archive:
            result['档案文档总数'] = scalar(c, f'SELECT count(*) FROM {s.document_table} WHERE eid=?', eid)
        if s.doctor:
            if '测评' in q:
                result['测评记录数'] = scalar(c, 'SELECT count(*) FROM assessment WHERE eid=?', eid)
            if '作业' in q:
                result['作业总数'] = scalar(c, 'SELECT count(*) FROM job WHERE eid=?', eid)
            if '指标' in q or '观测' in q:
                result['观测字段数'] = scalar(c, 'SELECT count(*) FROM metric WHERE ref=? AND enabled', e['program'])
        if wants_task:
            tasks = rows(c, f"""SELECT kind,title,due,submitted,terminated,termination_reason
                                FROM {s.task_table} WHERE eid=? ORDER BY id DESC""", eid)
            result.update(task_facts(tasks, q, not s.doctor))
            if s.doctor:
                result['患者待提交数'] = result['任务统计']['未完成总数']
                result['医生待处理数'] = scalar(c, """SELECT count(*) FROM todo t JOIN enrollment e
                    ON e.id=t.eid AND e.member=t.member WHERE t.eid=? AND t.resolved_at IS NULL""", eid)
        if BOOKING.search(q):
            result['个人复诊预约'] = '本项目未查到已登记的个人复诊预约日期'
        if FOLLOW.search(q) and not wants_journey and not re.search('文章|患教|文献|知识库', q):
            result['个人随访安排'] = current_plan(c, eid) if s.doctor else '未查到已登记的个人随访安排'
        if review or monitor or (s.doctor and (REPORT.search(q) or '回执' in q)):
            receipts, ambiguous = None, False
            if REPLY.search(q) or REPORT.search(q) or RECEIPT.search(q):
                scope, date, ambiguous = match_progress(c, eid, q, doctor=s.doctor)
                if date or REPORT.search(q) or '回执' in q or ('医生记录' in verify and '公开回复' in verify):
                    receipts = {x['receipt'] for x in scope['statuses']}
            data = course.overview(s, eid, plans(c, eid), receipts=receipts, for_context=True)
            if ambiguous:
                data['feedback'] = []
            result.update(course.model_facts(data, monitor_only=bool(monitor and not review),
                                             full_notes='医生记录' in verify))
            if receipts is not None and not wants_task:
                # 指定哪份作答或资料时不附上其他尚未提交任务的标题，避免把筛选后的条数当成总数。
                result.pop('患者待提交数', None)
                result.pop('患者待提交任务', None)
                result.pop('医生待处理数', None)
        if ((s.bound_member is not None and re.search('随访|安排|计划', q)) or
                ((s.doctor or s.bound_member is not None) and ('公开回复' in verify or REPLY.search(q) or REPORT.search(q) or STATUS.search(q)))):
            progress, _, ambiguous = match_progress(c, eid, q, doctor=s.doctor)
            if not s.doctor:
                result['个人随访安排'] = progress['plans'] or '未查到已登记的个人随访安排'
            result['提交状态'] = progress['statuses']
            result['医生公开回复'] = progress['replies'][:10]
            if ambiguous:
                result['待澄清'] = '请先核对要查询的回执号'
            if '报告' in q:
                result['报告解析'] = '未解析，不能判断内容'
        observations = [x for x in observed_values(c, eid) if x['category'] == '医生确认'
                        and (receipts is None or x['todo'] in receipts)] if s.doctor and wants_profile else []
        if re.search('观测|指标|血压|血糖|体重|报告|记录的数值', q) or any(x['label'] in q for x in observations):
            result['观测记录'] = [{'字段': x['label'], '记录': x['value'], '单位': x['unit'],
                                  '测量时间': x['measured_at'] or '测量时间未记录', '来源档案': x['source'],
                                  '版本': x['version'], '来源': x['category']}
                                for x in observations[:20]]
        return result

    if s.doctor and wants_profile:
        params = {'patient_id': e['member'], 'enrollment_id': eid}
        if direct:
            params['entries'] = True
        result = trace.run('get_patient_profile', params, read_profile, lambda x: {'项目': e['title'], '读取项': list(x)})
    else:
        result = read_profile()
    if wants_journey:
        result.update(trace.run('get_patient_journey', {'enrollment_id': eid}, lambda: journey(c, eid, q, for_context=True),
                                lambda x: {k: v for k, v in x.items() if k != '推荐依据'}))
    if direct:
        receipt = receipt_number(q)
        tasks = rows(c, f"""SELECT t.id,t.title,t.kind,t.response,t.submitted,t.terminated,t.created,b.id AS receipt
                    FROM {s.task_table} t JOIN enrollment e ON e.id=t.eid
                    LEFT JOIN todo b ON b.task=t.id AND b.eid=t.eid AND b.member=e.member AND b.kind='submission'
                    WHERE t.eid=? AND t.kind IN ('survey','scale') AND (? IS NULL OR b.id=?)
                    ORDER BY t.submitted DESC,t.id DESC""", eid, receipt, receipt)
        selected = by_title(tasks, q)
        if selected is tasks and '体验问卷' in q:
            selected = [t for t in tasks if '体验问卷' in t['title']]
        date = query_date(q)
        if dispatch_query:
            selected = [t for t in selected if (not date or (t['created'] or '')[:10] == date)
                        and (t['kind'] == 'survey' or '量表' in q)]
            result['派发问卷数'] = len(selected)
            result['派发记录'] = [{'标题': t['title'], '派发时间': t['created'], '提交时间': t['submitted'],
                                 '终止时间': t['terminated']} for t in selected[:20]]
        elif date and (PAST_FORM.search(q) or receipt is not None or re.search('问卷|量表|答题|填答', q)):
            selected = [t for t in selected if (t['submitted'] or '')[:10] == date]
        if LATEST.search(q) and PAST_FORM.search(q):
            selected = selected[:1]
        result.update(survey_rows(c, eid, [t for t in selected if t['submitted']], s.doctor, trace))
    return result
