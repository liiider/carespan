"""工作台与助手共用的下一步。提醒只读，不自动派发或改变处理状态。"""
import datetime as dt

from catalog import rows, scalar
from core import confirmed_write, integer, require, stamp


# 只判断最近回复之后有没有登记联系。保存备注、安排和标记已阅都不算联系。
LAST_CONTACT = """LEFT JOIN todo_action last ON last.id=(SELECT max(a.id) FROM todo_action a
                 WHERE a.todo=t.id AND a.eid=t.eid AND a.kind IN ('public_reply','contact_log'))"""
STATE = """CASE WHEN t.state IN ('待反馈','待处理') AND last.kind='contact_log'
           THEN '待办结' ELSE t.state END"""


def reminder_hours(s):
    s.medical()
    hours = scalar(s.db, "SELECT value FROM meta WHERE key='pending_reminder_hours'")
    return int(hours) if hours else None


def configure(s, d):
    s.medical()
    require('hours' in d, '请指定提醒时限')
    hours = None if d['hours'] is None else integer(d['hours'], 1, 24 * 365, '提醒小时数')

    def save():
        s.db.execute("INSERT OR REPLACE INTO meta VALUES('pending_reminder_hours',?)", (hours,))
        return {'hours': hours}

    return confirmed_write(s, 'reminder-settings', d, save)


def review_pending(items, hours, now):
    """跟进按日。时限从收到问题或最近一条回复起算，已登记联系则不催反馈。"""
    current = dt.datetime.fromisoformat(now)
    for item in items:
        reply_at = item.pop('last_at', None)
        if item['resolved_at'] or item['enrollment_state'] != '在管':
            continue
        if item['next_due'] and item['next_due'] <= now[:10]:
            item['reminder'] = '今日跟进' if item['next_due'] == now[:10] else '跟进已到期'
        elif hours and item['state'] in ('待处理', '待反馈'):
            response = item['state'] == '待反馈'
            start = reply_at if response and reply_at else item['created']
            due = dt.datetime.fromisoformat(start) + dt.timedelta(hours=hours)
            if due <= current:
                item['reminder'] = '反馈超时' if response else '处理超时'
            else:
                item['remind_at'] = due.isoformat(' ', timespec='seconds')


def tasks(c, now, *, eid=None, detail=False, titles=False):
    """所有在管未交任务均参与计数。仅工作台补充本周已交、患者和题面信息。"""
    projection = """t.id,t.eid,t.title,t.kind,m.name,m.mrn,m.code,v.title AS program,l.expires AS link_expires,""" if detail else ''
    if titles:
        require(eid is not None and not detail, '请选择本人项目')
        projection = 't.title,l.expires AS link_expires,'
    population = """JOIN member m ON m.id=e.member
                    JOIN version v ON v.ref=e.program AND v.ver=e.ver""" if detail else ''
    return rows(c, f"""SELECT {projection} t.due,t.submitted,l.forwarded_at,
              CASE WHEN t.submitted IS NOT NULL THEN 'submitted'
                   WHEN t.due < ?1 AND t.due<>'' THEN 'overdue'
                   WHEN t.due=?1 THEN 'today' ELSE 'upcoming' END AS bucket
        FROM task t JOIN enrollment e ON e.id=t.eid {population}
        LEFT JOIN task_link l ON l.task=t.id AND l.eid=t.eid AND l.member=e.member
          AND l.revoked_at IS NULL AND l.consumed_at IS NULL AND l.expires>?2
        WHERE e.state='在管' AND t.terminated IS NULL AND t.termination_reason IS NULL
          AND (?3 IS NULL OR t.eid=?3)
          AND (t.submitted IS NULL OR (?4 AND substr(t.submitted,1,10) BETWEEN date(?1,'-6 days') AND ?1))
        ORDER BY t.submitted IS NOT NULL, t.submitted DESC, t.due, t.id DESC
    """, now[:10], now, eid, detail)


def counts(items, jobs, due):
    pending = [x for x in items if not x['resolved_at']]
    outstanding = [x for x in jobs if not x['submitted']]
    return {'医生待处理数': len(pending), '患者待提交数': len(outstanding),
            '今日应发数': due + sum(x['bucket'] == 'today' and not x['forwarded_at'] for x in outstanding),
            '已逾期数': sum(x['bucket'] == 'overdue' for x in outstanding),
            '已转发待交数': sum(x['bucket'] != 'overdue' and bool(x['forwarded_at']) for x in outstanding),
            '待反馈数': sum(x['state'] == '待反馈' for x in pending),
            '应跟进数': sum('reminder' in x for x in pending)}


def summary(s, eid=None):
    """通用助手不读取患者身份、事项正文、文件名、任务题面或回复文本。"""
    s.medical()
    if eid is not None:
        s.enrollment(eid)
    c, now = s.db, stamp()
    items = rows(c, f"""SELECT t.created,t.resolved_at,t.next_due,e.state AS enrollment_state,
                   {STATE} AS state,last.created AS last_at FROM todo t JOIN enrollment e
                   ON e.id=t.eid AND e.member=t.member {LAST_CONTACT}
                   WHERE t.resolved_at IS NULL AND (? IS NULL OR t.eid=?)""", eid, eid)
    review_pending(items, reminder_hours(s), now)
    due = scalar(c, """SELECT count(*) FROM followup_plan f JOIN enrollment e
                 ON f.eid=e.id AND f.member=e.member WHERE f.state='待发起' AND f.due<=?
                 AND e.state='在管' AND (? IS NULL OR f.eid=?)""", now[:10], eid, eid)
    return counts(items, tasks(c, now, eid=eid), due)


def review_due(s, eid=None):
    """核对到期安排。关联键必须完整，提交、收到原件与医生确认不能互相代替。"""
    s.medical()
    if eid is not None:
        s.enrollment(eid)
    today = stamp()[:10]
    data = rows(s.db, """SELECT f.id,f.due,f.state,t.id AS task,t.submitted,t.terminated,b.id AS receipt,
        EXISTS(SELECT 1 FROM task_link l WHERE l.eid=f.eid AND l.task=t.id AND l.member=f.member
               AND l.forwarded_at IS NOT NULL) AS forwarded,
        EXISTS(SELECT 1 FROM todo_action a WHERE a.todo=b.id AND a.eid=f.eid
               AND a.kind='contact_log' AND instr(a.content,'微信')) AS wechat,
        count(DISTINCT a.id) AS received,
        count(DISTINCT CASE WHEN x.document IS NOT NULL THEN a.id END) AS verified
        FROM followup_plan f JOIN enrollment e ON e.id=f.eid AND e.member=f.member AND e.state='在管'
        LEFT JOIN task t ON t.eid=f.eid AND t.id=f.task AND f.state='已发起'
        LEFT JOIN todo b ON b.eid=f.eid AND b.member=f.member AND b.task=t.id AND b.kind='submission'
        LEFT JOIN document d ON d.eid=f.eid AND d.task=t.id AND d.kind='报告' AND t.submitted IS NOT NULL
        LEFT JOIN attachment a ON a.eid=d.eid AND a.id=d.file
        LEFT JOIN document_detail x ON x.eid=f.eid AND x.source_document=d.id AND x.category='医生确认'
             AND NOT EXISTS(SELECT 1 FROM document_detail n WHERE n.eid=f.eid AND n.previous=x.document)
        WHERE f.state IN ('待发起','已发起') AND f.due<=? AND (? IS NULL OR f.eid=?)
          AND (instr(f.content,'复查') OR instr(f.content,'复检') OR instr(f.content,'复测报告'))
        GROUP BY f.id ORDER BY f.due,f.id""", today, eid, eid)
    pending = sum(not x['received'] or x['verified'] != x['received'] for x in data)
    result = {'截止': today, '到期安排': len(data), '到期待核对': pending,
              '口径': '按在管、未取消且明确写有复查、复检或复测报告的到期安排计。'
                    '待核对包括未查到对应原件或原件未经逐份确认。缺少证据时，是否已复查未知。'}
    if eid is None:
        return result
    result['依据'] = []
    for x in data[:20]:
        row = {'安排': x['id'], '到期日': x['due'],
               '派发': ('已终止' if x['terminated'] else '已发起') if x['task'] else
                       ('未发起' if x['state'] == '待发起' else '未知'),
               '转发': '已标记' if x['forwarded'] else '未知',
               '微信联系': '已登记' if x['wechat'] else '未知',
               '提交': '已提交' if x['submitted'] else '未查到',
               '对应资料': '已收到' if x['received'] else '未查到',
               '医生核实': f"有确认记录 {x['verified']}/{x['received']} 份" if x['verified'] else '未知'}
        if x['receipt']:
            row['回执'] = x['receipt']
        result['依据'].append(row)
    return result
