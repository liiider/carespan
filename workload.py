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
