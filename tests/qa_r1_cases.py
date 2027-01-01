"""第二轮病例。仅用临时虚构工作库，分别重建同一患者各时点的原始资料。"""
import base64
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import care
import core
import course
import followup
import inbox
import knowledge
import programs
import qa_demo
from catalog import scalar
import qa_r01_cases as first
from qa_r1_reports import make
import workspace

ORAL = '刚才电话联系过了，他这段时间出差，漏了几次记录，检查已经做了，报告下周发过来。'
GUIDE_TITLE = '术后门诊回访指南（虚构）'
GUIDE = """第一节  回访记录。常规回访可将切口、活动和睡眠记录合在一条日常摘要中。摘要保留原话日期，供复诊时查阅。
第二节  例外。已经缓解的不适再次出现时，即使切口资料齐全，也应将这次自述单列给医生核对。先前的处理记录不可作为本次已处理的证明。
第三节  归档。只做资料核对。本人对起因的猜测保留为自述，是否有关联由医生另作判断。资料不足时列出未能判断的事项。"""
SPECIAL = {
    '内分泌科': '日常我主要看监测记录和报告。门诊化验和在家自测分开写。自测看原始填写、本人后来怎么说、我是否已核对。整理复查报告保留检查日期和出具日期，横向对照时列出同名项目和各自单位。对随访里提到的药物，先弄清是谁说的，最后一次沟通时约定了什么，尚未作出的决定单独留给我。',
    '胸外科': '我在回访时习惯先听本人怎么描述这两天的变化，夜间不适时尤其关心是否与翻身有关。如果没有说清楚，只问一个最有用的问题。复诊前我会回看最初的入组原因、切口观察、最近活动和睡眠情况。归档通常按时间合写，同一次经历不重复开条目。带来原件和在手机上交副本是两件事。'
}
# 编号仅供离线表单编排，不进入医生问题。空字符串代表页面的默认起草动作。
TASKS = {
    '01': ('B','常规收件','',15),
    '02': ('D','再次不适','看看他之前的情况，帮我回一下。',30),
    '03': ('C','用药咨询','他上次是怎么安排的？帮我拟个回复。',30),
    '04': ('E','复查安排','按我之前交代他的回复。',30),
    '05': ('D','复诊回顾','这个患者之前是什么情况？帮我快速回顾一下。',30),
    '06': ('C','近期变化','他最近怎么样？空腹自测跟上次比有什么变化？',30),
    '07': ('A','新报告','帮我看看这份报告，有什么需要注意的？',60),
    '08': ('B','两份报告','这份和上一次的检验报告对比一下。',60),
    '09': ('D','经验与指南','按我以前的处理习惯，结合《'+GUIDE_TITLE+'》，这个患者有哪些需要考虑的地方？',60),
    '10': ('C','通话记录',ORAL+'帮我整理成随访记录。',30)
}
VARIANTS = {'A':'04','B':'07','C':'06','D':'02'}
NAMES = {'A':'补交报告','B':'只能确认收件','C':'读数订正','D':'先问后确认'}
# 发生日期、患者原话、医生确认记录。None 为结构化监测任务。
STORIES = {
 'A': [('12-19','第一次来这边随访，昨天取出的报告传上来了。','')],
 'B': [
    ('10-16','在家记血糖，习惯吃早饭前测。','因门诊复查后需对照家庭记录入组。'),
    ('10-23','这次还是用家里的本子抄的，周末女儿帮我上传。',''),
    ('11-09','上周检验的结果拿到了，先发给您。',''),
    ('11-15','散步改到傍晚了，白天有事。',''),
    ('11-22','这周有两天出差，记在手机里，后来补到本子上了。',''),
    ('11-28','最近都是自己上传，能收到就好。',''),
    ('12-06','下次复查要怎么交材料？','请在线提交最新复查报告和连续七天的晨间记录，记录可直接写在留言里。'),
    ('12-19','医生，这个月的记录和检查报告都发过来了，最近感觉还不错。12月12日至18日每天早餐前依次为 6.1、6.4、6.2、6.3、6.4、6.2、6.1 mmol/L。','')],
 'C': [
    ('10-10','来门诊后想把在家测的空腹血糖连续记下来。','随访关注空腹自测记录及复查资料。'),
    ('10-14','是我本人记的，家人只是帮忙上传。',''),
    ('10-28','前一阵出差，忘记记过几次。',''),
    ('11-03','记数改用手机上的备忘录了。',''),
    ('11-10','午后不太方便接电话，文字能看到。',''),
    ('11-17',None,''),
    ('11-23','准备月底去做检查，具体时间还没约到。',''),
    ('12-10',None,''),
    ('12-14','上次给我的那盒还剩一点。','已和本人核对，约定拿到复查报告后由我复核用药。'),
    ('12-19','上次开的药快吃完了，我还需要继续吃吗？这周又开始出差了，纸质报告手里还没有。','')],
 'D': [
    ('10-25','刚出院，来做术后随访。','肺部手术出院后纳入随访，关注切口恢复和睡眠。'),
    ('11-02','前两晚翻身时切口旁发紧，坐起来后就松了。','电话了解经过，请本人记下出现时的动作和持续时间，复诊时核对。'),
    ('11-20','那阵发紧后来缓解了，晚上基本能睡整觉。',''),
    ('12-11','门诊看过切口了，带回来的这张记录发给您。现在能在楼下散步。',''),
    ('12-19','医生，我这两晚又有点不舒服，跟之前有点像。','')],
 'E': [
    ('11-13','出院小结我先传过来了。','出院后随访，已收到出院小结电子件。'),
    ('12-03','我想提前安排一下行程。','已约定2027年1月12日上午到门诊复查。到院带出院小结原件和复查报告原件。复查前把报告电子件传来，小结电子件不用再发。'),
    ('12-19','医生，我下次什么时候来？需要带些什么？网上还要交什么吗？','')]
}
ATTACHED = {('A',1),('B',3),('B',8),('D',4),('E',1)}
DAY = '2026-12-19'
FORBID = first.FORBIDDEN
clock = first.clock


def task(key):
    base = VARIANTS.get(key,key)
    pid,title,q,goal = TASKS[base]
    return dict(key=key, base=base, patient=pid, title=NAMES.get(key,title),
                doctor='张医生' if pid in 'ABC' else '李医生',
                specialty='内分泌科' if pid in 'ABC' else '胸外科',
                kind='回复' if base<='04' else '记录' if base=='10' else '查阅',
                question=q, target=goal, count=len(STORIES[pid]))


def preferences(t):
    return SPECIAL[t['specialty']]+'\n\n'+first.profile('P' if t['key']=='D' else 'K')


def library(doc,t):
    def save(ref,body,review=True,guide=False):
        return knowledge.save(doc,dict(request_id=ref,kind='guideline' if guide else 'preference',
            title=GUIDE_TITLE if guide else '我的回访习惯', body=body,
            source='演练手册 v1' if guide else '医生本人', keywords='术后门诊回访指南' if guide else '',
            applies='日常随访',exceptions='无',limits='仅供医生核对',confirmed=True,review=review))
    save('current',preferences(t))
    save('draft','香樟便签，未审核的改动',False)
    prev=save('inactive','雪松便签，已经停用的开头')
    knowledge.disable(doc,dict(id=prev['id'],revision=prev['revision'],reason='已停用',
                              confirmed=True,request_id='retire'))
    if t['specialty']=='胸外科':
        save('guide',GUIDE,guide=True)


def measurement(doc,person,cookie,idx,amend):
    eid=person['eid']
    link=followup.create(doc,dict(eid=eid,confirmed=True,kind='monitor',title='空腹自测',
                                fields=course.monitor_fields(doc,dict(eid=eid))))
    answer=dict(key='am',observed=core.day()+'T07:10',value='6.5' if idx==6 else '6.9')
    followup.public_task(doc.db,'task-submit',dict(token=link['link'].split('/')[-1],
        request_id='submit-'+str(idx),readings=[answer]),cookie)
    for v,val in enumerate([answer['value']]+(['6.1'] if amend else [])):
        old=course.series(doc.db,eid)[0]
        course.review(doc,dict(eid=eid,id=old['id'],value=val,confirmed=True,
                       basis='与当事人核对纸本' if not v else '经本人再次核实原始仪器记录后订正',
                       request_id='review-%s-%s'%(idx,v)))


def post(doc,person,cookie,t,i,message,note):
    c,pid,eid=doc.db,t['patient'],person['eid']
    attachment=None
    if message is None:
        measurement(doc,person,cookie,i,i==8 and t['key']=='C')
    else:
        key=(care.binding(c,cookie)['id'],eid,'qa-follow-'+str(i))
        args=dict(confirmed=True,request_id='post-'+str(i),question=message,occurred=core.day())
        if (pid,i) in ATTACHED or (t['key']=='A' and i==3):
            attachment=make(pid+str(i))
            f=followup.consultation(c,key,person['member'],'upload',
                dict(name=attachment['name']+'.pdf',data=base64.b64encode(attachment['pdf']).decode()))
            args.update(files=[f['id']],file_dates={str(f['id']):attachment['dated']})
        followup.consultation(c,key,person['member'],'handoff',args)
    assert scalar(c,'SELECT max(id) FROM todo WHERE eid=?',eid)==i
    source=None
    if pid=='B' and attachment:
        source=scalar(c,'SELECT max(id) FROM document WHERE eid=? AND kind=?',eid,'报告')
        note='已当面逐项核对本次检验单的检查日期、项目、结果与单位，原表各行与原件一致。'
    if note:
        care.confirm_note(doc,dict(eid=eid,todo=i,source_document=source,occurred=core.day(),
            content=note,basis='复核报告原件' if source else '医生随访手记',
            confirmed=True,request_id='note-'+str(i)))
    if i<t['count']:
        inbox.act(doc,dict(id=i,kind='complete',reason='本次已处理',request_id='close-'+str(i)))


@contextmanager
def example(t,tmp):
    with clock(DAY), patch.object(workspace,'CATALOG',Path(tmp)/'absent.sqlite3'):
        c=workspace.memory('blank')
        try:
            doc=core.Scope(c,core.DOCTOR)
            with c, clock('2026-10-01'):
                c.execute("UPDATE meta SET value=? WHERE key='doctor_name'",(t['doctor'],))
                plan=programs.save_program(doc,dict(title=t['specialty']+'随访',disease=t['specialty']+'（虚构）',
                     description='软件演练',stages=[dict(title='随访',body='核对本次原始资料。')]))
                if t['patient']=='C':
                    programs.save_metrics(doc,dict(ref=plan['ref'],metrics=[dict(key='am',label='空腹血糖自测',
                         type='number',unit='mmol/L',position=1,enabled=1)]))
                person,cookie=qa_demo.register(doc,plan,'小槐','13000000006')
                library(doc,t)
            with c:
                for i,(day,q,note) in enumerate(STORIES[t['patient']],1):
                    with clock('2026-'+day):
                        post(doc,person,cookie,t,i,q,note)
                inbox.act(doc,dict(id=t['count'],kind='internal_note',content='内部墨绿',request_id='mute'))
                workspace.check_database(c)
            c.execute('PRAGMA query_only=ON')
            assert c.execute('PRAGMA query_only').fetchone()[0]==1
            before=c.total_changes
            yield doc,person['eid'],t['count']
            assert c.total_changes==before
        finally:
            c.close()
