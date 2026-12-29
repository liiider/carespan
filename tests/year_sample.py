"""只用于验证长病程的批量虚构记录。日期为相对天数，不是实际观察数据。"""
import datetime as dt
from contextlib import closing
from pathlib import Path

import care
import course
import knowledge
import programs
import workspace
from catalog import connect, j, scalar
from core import DOCTOR, Scope, day


def populate_year(path):
    if not Path(path).stem.startswith('qa-'):
        raise ValueError('只允许新建的 qa- 工作库')
    with closing(connect(path)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if scalar(c, 'SELECT count(*) FROM member'):
            raise ValueError('只允许空的 qa- 工作库')
        doctor = Scope(c, DOCTOR)
        qa = Scope(c, 'qa-year')
        project = programs.save_program(doctor, dict(title='自测记录回访', disease='虚构专科',
                                                      stages=[dict(title='日常记录')]))
        metric = dict(key='daily', type='number', label='晨间自测', unit='U', position=1, enabled=True)
        programs.save_metrics(doctor, dict(ref=project['ref'], metrics=[metric]))
        for i in range(1, 301):
            mid = care.add_member(qa, dict(name=f'虚构患者{i:03}', mrn=f'QA-YEAR-{i:03}'))['id']
            eid = care.join(doctor, dict(member=mid, **project))['eid']
            c.execute('UPDATE enrollment SET started=? WHERE id=?', (day(-366)+' 09:00:00', eid))
            c.execute('UPDATE member SET created=? WHERE id=?', (day(-366)+' 08:00:00', mid))
            c.execute('UPDATE job SET created=? WHERE eid=?', (day(-366)+' 09:00:00', eid))
            month = 0
            for period in range(11, -1, -1):
                month += 1
                pending = period == 0 and i % 10 == 0
                age = period * 30 + (1 if i % 10 == 0 else 8)
                date = day(-age)
                now = date + ' 10:00:00'
                if i == 300:
                    params = monitor(c, doctor, eid, date, month)
                else:
                    question = f'虚构随访第{month}次 · 请核对本月材料，记录标记 Y{i:03}。'
                    hid = c.execute("""INSERT INTO handoff(eid,member,question,created,occurred)
                                 VALUES(?,?,?,?,?)""", (eid, mid, question, now, date)).lastrowid
                    params = ('handoff', None, hid, '主动提问', '患者转交')
                kind, task, hand, title, reason = params
                tid = c.execute("""INSERT INTO todo(eid,member,kind,task,handoff,source_key,title,reasons,state,
                        created,updated,resolved_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (eid, mid, kind, task, hand, f'year-{eid}-{month}', title, j([reason]),
                         '待处理' if pending else '已办结', now, now, None if pending else now)).lastrowid
                if not pending:
                    c.execute("""INSERT INTO todo_action(todo,eid,kind,content,created) VALUES(?,?,'complete',?,?)""",
                              (tid, eid, '无需反馈 · 已在虚构门诊核对', now))
        knowledge.save(doctor, dict(kind='experience', title='年度自测核对顺序', body='先核对两个最近时点和来源，再检查遗漏。',
            source='虚构门诊复盘', keywords='晨间自测、居家监测', applies='有自测记录', when='reading',
            limits='只核对记录', exceptions='无', review=True, confirmed=True, request_id='year'))
        workspace.check_database(c)


def monitor(c, doctor, eid, date, month):
    fields = course.monitor_fields(doctor, {'eid': eid})
    title = '居家监测'
    current = dt.date.fromisoformat(date)
    readings = [dict(key='daily', observed=(current - dt.timedelta(days=delta)).isoformat()+'T07:50',
                     value=str(10 + ((month + delta) % 6))) for delta in reversed(range(30))]
    if month in (2, 11):
        readings[0].update(value='', missing='仪器暂时未带')
    task = dict(eid=eid, payload={'fields': fields})
    results = course.patient_readings(task, {'readings': readings})
    now = date + ' 10:00:00'
    tid = c.execute("""INSERT INTO task(eid,kind,title,due,created,submitted,payload,response)
                     VALUES(?,'monitor',?,?,?,?,?,?)""",
                    (eid, title, date, date + ' 08:00:00', now, j(task['payload']), j(results))).lastrowid
    doc = c.execute("""INSERT INTO document(eid,kind,headline,content,created,task) VALUES(?,'监测记录',?,?,?,?)""",
                    (eid, title, '\n'.join(x['observed']+' '+x['answer'] for x in results), now, tid)).lastrowid
    course.describe(c, eid, doc, None, '患者自述', '患者')
    course.save_readings(c, task, doc, results, now)
    return 'submission', tid, None, title, '居家监测'
