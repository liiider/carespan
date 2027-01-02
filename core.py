import datetime as dt
import hashlib
import json
import math
import re
import secrets
import string
import time
from dataclasses import dataclass, field

from catalog import j, one, scalar

ZONE = dt.timezone(dt.timedelta(hours=8))
DEMO_MOBILE = '13000000001'
DOCTOR = 'doctor'
ARCHIVE_PROGRAM = 'P05'


DOCTOR_DEFAULTS = {
    'doctor_name': '张医生', 'doctor_dept': '随访门诊',
    'doctor_contact': '请通过微信或门诊渠道联系医生', 'doctor_hours': '工作日 08:30–17:30',
}


def member_code(c):
    while True:
        code = 'CS-' + ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        if not scalar(c, 'SELECT 1 FROM member WHERE code=?', code):
            return code


class Fault(Exception):
    def __init__(self, reason, status=400):
        self.reason = reason
        self.status = status
        super().__init__(reason)


def require(condition, reason='请求参数有误', status=400):
    if not condition:
        raise Fault(reason, status)


def found(item, label='记录'):
    require(item is not None, label + '不存在或当前账号无权访问', 404)
    return item


def text(value, label='内容', maximum=1000, optional=False):
    require(isinstance(value, str), '请填写' + label)
    value = value.strip()
    require((optional or value) and '\0' not in value and not re.search(r'[\ud800-\udfff]', value), '请填写' + label)
    require(len(value) <= maximum, f'{label}最多 {maximum} 字')
    return value


def number(value, label='数值'):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise Fault(label + '须为数字')
    require(math.isfinite(result) and not isinstance(value, bool), label + '须为有效数字')
    return result


def integer(value, low=1, high=2**53-1, label='编号'):
    require(isinstance(value, (str, int)) and not isinstance(value, bool) and
            re.fullmatch(r'[0-9]{1,16}', str(value)), label + '格式错误')
    value = int(value)
    require(low <= value <= high, f'{label}应在 {low} 到 {high} 之间')
    return value


def objects(value, label, allow_empty=False):
    require(isinstance(value, list) and (allow_empty or len(value)) and
            all(isinstance(v, dict) for v in value), '请检查' + label)
    return value


def choice(value, values, label):
    require(isinstance(value, str) and value in values, '请检查' + label)
    return value


def stamp():
    return dt.datetime.now(ZONE).strftime('%Y-%m-%d %H:%M:%S')


def day(offset=0):
    return (dt.datetime.now(ZONE).date() + dt.timedelta(days=offset)).isoformat()


def confirmed_write(s, operation, data, action):
    s.medical()
    require(data.get('confirmed') is True, '请核对后确认')
    return write_once(s, operation, data, action)


def write_once(s, operation, data, action):
    """调用方先核对权限和目标，在同一写事务内凭请求编号与完整内容重试。"""
    request = text(data.get('request_id'), '请求编号', 80)
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    key = (s.owner, operation, request)
    saved = one(s.db, 'SELECT * FROM write_receipt WHERE owner=? AND operation=? AND request=?', *key)
    if saved:
        require(saved['fingerprint'] == fingerprint, '请求内容已改变，请重新确认', 409)
        return json.loads(saved['result'])
    result = action()
    s.db.execute('INSERT INTO write_receipt VALUES(?,?,?,?,?,?)', (*key, fingerprint, j(result), stamp()))
    return result


def date_string(value):
    try:
        return dt.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise Fault('日期无效')


def phone_owner(value):
    require(isinstance(value, str) and re.fullmatch(r'1[3-9]\d{9}', value), '请输入 11 位测试手机号')
    return 'family-' + hashlib.sha256(('local-demo/' + value).encode()).hexdigest()


def auth(c, role, name, d):
    now = time.time()
    require(role in ('doctor', 'patient'), '登录角色无效')
    if role == 'doctor':
        require(name == 'login' and d.get('user') == 'doctor' and d.get('password') == 'demo',
                '用户名或密码错误')
        owner = DOCTOR
    else:
        owner = phone_owner(d.get('mobile'))
        if name == 'code':
            code = f'{secrets.randbelow(1000000):06d}'
            c.execute('INSERT OR REPLACE INTO challenge VALUES (?,?,?)', (owner, code, now + 60))
            return {'code': code, 'seconds': 60}
        item = one(c, 'SELECT * FROM challenge WHERE family=?', owner)
        require(item and item['expires'] > now, '验证码已过期，请重新获取')
        require(name == 'login' and str(d.get('code', '')) == item['code'], '验证码不正确')
        c.execute('DELETE FROM challenge WHERE family=?', (owner,))
    return create_session(c, owner)


def create_session(c, owner):
    now = time.time()
    c.execute('DELETE FROM sessions WHERE expires<=?', (now,))
    key = secrets.token_urlsafe(32)
    c.execute('INSERT INTO sessions VALUES (?,?,?)', (key, owner, now + 43200))
    return {'token': key}


def owner_for(c, role, token):
    owner = scalar(c, 'SELECT owner FROM sessions WHERE token=? AND expires>?', token, time.time())
    require(owner and role == ('doctor' if owner == DOCTOR else 'patient'), '请重新登录', 401)
    return owner


def hydrate(r, *keys):
    for key in keys:
        if r.get(key):
            r[key] = json.loads(r[key])
    return r


ENROLL = """SELECT e.*,m.name,m.mrn,m.code AS member_code,m.sex,m.birth,m.family,p.code,coalesce(v.disease,p.disease) AS disease,p.archived,
           coalesce(v.title,p.title) AS title,s.title AS stage_title
           FROM enrollment e JOIN member m ON e.member=m.id JOIN program p ON e.program=p.ref
           JOIN version v ON e.program=v.ref AND e.ver=v.ver
           LEFT JOIN stage s ON e.program=s.ref AND e.ver=s.ver AND e.stage=s.position """


@dataclass
class Scope:
    db: object
    owner: str
    bound_member: int = None
    legacy_qa: bool = False
    session_owner: object = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        # 固定咨询仅接受绑定的单一成员，不能叠加家庭或医生权限。
        if self.bound_member is not None:
            require(self.owner is None, '绑定范围无效', 403)

    @property
    def doctor(self):
        return self.owner == DOCTOR

    def medical(self):
        require(self.doctor, '仅医生端可用', 403)

    def revalidate(self):
        """长请求进入下一段事务时重查登录。绑定设备在咨询入口按轮次另行核验。"""
        if self.session_owner is not None:
            require(self.session_owner() == self.owner, '请重新登录', 401)

    def patient(self):
        require(not self.doctor, '仅患者端可用', 403)

    def member(self, mid):
        r = one(self.db, 'SELECT * FROM member WHERE id=? AND (? OR family=? OR id=?)',
                integer(mid), self.doctor, self.owner, self.bound_member)
        found(r, '成员')
        r.pop('family')
        return r

    def enrollment(self, eid, active=True):
        r = one(self.db, ENROLL + 'WHERE e.id=? AND (? OR m.family=? OR m.id=?)',
                integer(eid), self.doctor, self.owner, self.bound_member)
        found(r, '入组')
        r.pop('family')
        require(not active or r['state'] == '在管', '该入组已经结束', 409)
        return r

    def optional_enrollment(self, data):
        if data.get('eid') is None:
            self.medical()
            return None
        return self.enrollment(data['eid'])['id']

    # 表名只能从服务端所属角色选择。调用方仍须核对具体入组。
    @property
    def task_table(self):
        return 'task' if self.doctor or self.bound_member is not None else 'legacy_task'

    @property
    def document_table(self):
        return 'document' if self.doctor or self.bound_member is not None else 'legacy_document'

    def task(self, task_id, active=True):
        row = found(one(self.db, f'SELECT * FROM {self.task_table} WHERE id=?', integer(task_id)), '任务')
        self.enrollment(row['eid'], active)
        return hydrate(row, 'payload', 'response')

    def dialogue(self, cid, active=True):
        r = found(one(self.db, 'SELECT * FROM conversation WHERE id=? AND owner=?', integer(cid), self.owner), '会话')
        if r['eid']:
            self.enrollment(r['eid'], active)
        else:
            self.medical()
        return r


def notice(c, e, content, task=None):
    c.execute('INSERT INTO notice(member,eid,content,created,task) VALUES (?,?,?,?,?)',
              (e['member'], e['id'], content, stamp(), task))


def job(c, eid, kind, details, state='完成'):
    c.execute('INSERT INTO job(eid,kind,state,created,details) VALUES (?,?,?,?,?)',
              (eid, kind, state, stamp(), j(details)))
