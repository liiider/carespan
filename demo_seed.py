"""仅在独立演示工作库中重建的虚构资料。"""
import secrets
import json
import followup
from io import BytesIO
from pathlib import Path

from catalog import j
import briefing
import care
import course
import inbox
import files
import knowledge
import library
import programs
from core import DEMO_MOBILE, DOCTOR, Scope, day, phone_owner, require, stamp


def report(name, exam, lines, ct=False, cropped=False):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    font = next((p for p in ('/System/Library/Fonts/STHeiti Light.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                 '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc','C:/Windows/Fonts/msyh.ttc')
                 if Path(p).is_file()), 'NotoSansCJK-Regular.ttc')
    im = Image.new('RGB',(1240,1300),'#fffefa')
    draw = ImageDraw.Draw(im)
    ink, teal = '#233343','#155d60'

    def put(x,y,value,size=31,color=ink):
        draw.text((x,y),value,font=ImageFont.truetype(font,size,index=1 if 'Heiti' in font else 0),fill=color)

    put(80,65,'随桥模拟医院',54,teal)
    put(830,70,'虚构病例 · 仅供演示',32,'#ad4137')
    put(395,170,'胸部 CT 检查报告单' if ct else '临床检验报告单',46)
    draw.line((72,257,1168,257),teal,5)
    put(80,295,'姓名    '+name)
    put(425,295,'送检科室    '+('胸外科' if ct else '内分泌科'))
    put(870,295,'门诊   SQ'+exam[5:].replace('-',''))
    put(80,370,'检查日    '+exam)
    put(630,370,'报告日    '+exam)
    draw.rectangle((72,464,1168,540),'#e5efef')
    put(94,485,'影像所见' if ct else '检验项目',32,teal)
    if not ct:
        put(660,485,'结果',32,teal)
        put(940,485,'单位',32,teal)
    for i,(label,value,unit) in enumerate(lines):
        y = 595+115*i
        put(94,y,label)
        put(660,y,value,35)
        put(940,y,unit)
        draw.line((80,y+75,1160,y+75),'#c9d5d7',2)
    if ct:
        draw.ellipse((644,921,830,984),'#bcc5c7')
        draw.polygon([(624,974),(676,1003),(837,929),(787,900)],fill='white')
        box = (600,890,890,1010)
        im.paste(im.crop(box).filter(ImageFilter.GaussianBlur(13)),box)
    draw.line((72,1110,1168,1110),teal,3)
    put(80,1143,'报告人    模拟医师甲         审核人    模拟医师乙',27)
    put(80,1210,'演示资料，无临床效力',25,teal)
    put(1020,1210,'第 1 页',25)
    if cropped:
        im=im.crop((0,0,1240,845))
        im.paste('#fffefa',(630,810,1240,845))
    out=BytesIO()
    im.save(out,'PNG')
    return out.getvalue()


def seed(c):
    s = Scope(c,DOCTOR)
    patient = Scope(c,phone_owner(DEMO_MOBILE))

    def enroll(name, sex, title, disease, stage, description, stages, metrics):
        program = programs.save_program(s, dict(title=title, disease=disease, description=description,
            stages=[dict(title=t, body=b) for t, b in stages]))
        programs.save_metrics(s, dict(ref=program['ref'], metrics=[
            dict(key=k, type='number', label=l, unit=u, position=i, enabled=1)
            for i, (k, l, u) in enumerate(metrics, 1)]))
        mid = care.add_member(patient,dict(name=name,sex=sex))['id']
        eid = care.join(patient,dict(member=mid,**program))['eid']
        c.execute('UPDATE enrollment SET stage=? WHERE id=?',(stage,eid))
        return eid

    def document(eid,title,body,date):
        doc = care.record(c,eid,'随访记录',title,body)
        course.describe(c,eid,doc,date,'医生确认','演示医生')
        c.execute('UPDATE document SET created=? WHERE id=?',(date+' 10:00:00',doc))
        return doc

    def attach(eid,name,exam,received,png,fields):
        tid = c.execute("""INSERT INTO task(eid,kind,title,due,created,submitted,payload,response,allow_upload)
                         VALUES(?,'report',?,?,?,?,'{}','[]',1)""",
                        (eid,'复诊资料 · '+name,received[:10],received[:10]+' 08:00:00',received)).lastrowid
        aid = c.execute("""INSERT INTO attachment(owner,eid,name,mime,body,created)
            VALUES(?,?,?,'image/png',?,?)""",(f'task:{tid}',eid,name,png,received)).lastrowid
        doc = care.record(c,eid,'报告',name,'患者上传报告',task=tid,file=aid)
        course.describe(c,eid,doc,exam,'原始资料','患者')
        c.execute('UPDATE document SET created=? WHERE id=?',(received,doc))
        dates = [briefing.field(k,v,exam,evidence=v+' '+exam) for k,v in
                 [('exam_date','检查日'),('report_date','报告日')]]
        briefing.store_fields(c,briefing.original(s,eid,aid),dates+fields,'demo_seed')

    year = int(day()[:4]) - (day()[5:] < '12-21')
    oct18,nov18,dec18 = [f'{year}-{m}-18' for m in (10,11,12)]
    lin = enroll('林安','男','胸外科术后复诊','肺结节',2,
        '按出院医嘱衔接伤口恢复、病理回顾与影像复查，重点核对手术部位及报告完整性。', [
            ('术后 1 周出院核对', '对照出院小结核实术式和侧别，询问切口、疼痛及呼吸情况，确认病理回报时间。'),
            ('术后 1 个月复查', '对照手术记录与胸部 CT 原片，核实侧别和测量径线，按医嘱查验 CEA 报告。'),
            ('术后 3 个月长期随访', '回顾活动耐量及症状变化，结合病理和前次影像与主管医生确认下次复诊时间。')],
        [('cea','CEA','ng/mL'), ('diameter','主病灶/残端径线','mm')])
    c.execute('UPDATE enrollment SET started=? WHERE id=?',(nov18+' 08:00:00',lin))
    document(lin,'手术记录','单孔胸腔镜左上肺叶楔形切除术',nov18)
    document(lin,'上次交代','术后 1 个月复查胸部 CT 和肿瘤标志物 CEA，带齐两份报告复诊',nov18)
    finding = '右下肺术后改变，术区少量渗出'
    png = report('林安',dec18,[(finding,'',''),('双肺其余肺野透亮。','',''),
                 ('纵隔未见明显肿大淋巴结。','',''),('主病灶/残端测量径线','░ ▒','mm')],ct=True)
    attach(lin,'术后胸部CT.png',dec18,dec18+' 15:20:00',png,[
        briefing.field('site','影像所见',finding,evidence=finding),
        briefing.field('diameter','主病灶/残端测量径线',None,'mm',
                       reason='原图局部反光模糊，无法确认毫米数值，请查看原件第 1 页后补填')])
    zhou = enroll('周晴','女','内分泌与肾病随访','糖尿病',2,
        '按采样日期追踪血糖控制与肾功能变化，结合用药、家庭监测和尿检资料复核异常趋势。', [
            ('基线评估', '登记既往肾功能、血糖控制目标、家庭血压和现用药物，核实采样日期。'),
            ('长期随访', '按时间对照肌酐、糖化血红蛋白和尿白蛋白，记录漏测原因及用药变化。'),
            ('肾功能预警复核', '核对肌酐与 eGFR，询问近期感染、造影及药物调整，由医生判断复查时机。')],
        [('creatinine','肌酐','μmol/L'), ('hba1c','糖化血红蛋白','%'), ('albumin','尿微量白蛋白','mg/L')])
    c.execute('UPDATE enrollment SET started=? WHERE id=?',(oct18+' 08:00:00',zhou))
    doc = document(zhou,'基线检验','肌酐 88.0 μmol/L',oct18)
    c.execute("""INSERT INTO reading(eid,document,metric,value,observed,created,author,basis,category)
        VALUES(?,?,?,'88.0',?,?,'演示医生','基线检验','医生确认')""",
        (zhou,doc,j(course.monitor_fields(s,dict(eid=zhou))[0]),oct18,oct18+' 10:00:00'))
    for exam,received,cr,hb in [(dec18,'19','106.8','6.8'),(nov18,'20','96.5','6.4')]:
        labs = [('肌酐',cr,'μmol/L'),('糖化血红蛋白',hb,'%')]
        fields = [briefing.field(k,label,value,unit,label+' '+value+' '+unit)
                  for k,(label,value,unit) in zip(('creatinine','hba1c'),labs)]
        if exam==nov18:
            labs.append(('尿微量白蛋白','',''))
            fields.append(briefing.field('albumin','尿微量白蛋白',reason='截屏裁切，请查看原件第 1 页并索取完整报告后补填'))
        attach(zhou,exam+'检验单.png',exam,f'{year}-12-{received} 09:12:00',
               report('周晴',exam,labs,cropped=exam==nov18),fields)
    chen = enroll('陈默','男','门诊初访','初次随访',1,
        '收集首次门诊咨询背景，区分患者自述与已核实资料，明确复诊准备事项。', [
            ('待核实', '登记主诉、既往史及检查来源，核实血压测量条件和采血时是否空腹。'),
            ('常规随访', '复核原始报告，记录家庭血压及空腹血糖，确认下一次复诊安排。')],
        [('sbp','收缩压','mmHg'), ('fasting_glucose','空腹血糖','mmol/L')])
    document(chen,'初诊背景','患者自述近期在外院体检，曾测血压及空腹血糖，尚未提供原始报告。既往用药与检查日期待核实。',day())
    mid = s.enrollment(chen)['member']
    question = '刚做完检查，复诊前还需要带哪些材料？'
    hid = c.execute('INSERT INTO handoff(eid,member,question,created) VALUES(?,?,?,?)',
                    (chen,mid,question,stamp())).lastrowid
    inbox.enqueue(c,chen,mid,'handoff:'+str(hid),'首次咨询待核实',question,['患者转交'],handoff=hid)
    now = stamp()
    for eid, offset, content in [
        (lin, 3, '复查 CEA 并对照核实术后 CT 侧别'),
        (zhou, 7, '补交完整尿微量白蛋白报告并复测肌酐'),
    ]:
        c.execute("""INSERT INTO followup_plan(eid,member,due,content,state,created,updated)
                     VALUES(?,?,?,?,'待发起',?,?)""",
                  (eid, s.enrollment(eid)['member'], day(offset), content, now, now))
        inbox.sync_plan(c, eid)
    invite = care.invite_create(s, dict(kind='register'))
    item = care.public_invite(c, invite['link'].split('/')[-1], '')
    care.invite_submit(c, item, dict(name='苏晚', phone='00000000004', mrn='DEMO-004',
                                     consent=True, remember=False))
    seed_library(s, s.enrollment(lin)['program'], s.enrollment(zhou)['program'])
    for eid in (lin,zhou):
        src = briefing.Sources(s,eid)
        briefing.save(src,'visit_brief','复诊简报',briefing.fallback(src),dict(mode='deterministic_fallback'))


def seed_library(s, thoracic, renal):
    def experience(kind, title, body, keywords, applies, program='', share=False):
        knowledge.save(s, dict(kind=kind, title=title, body=body, keywords=keywords,
            applies=applies, program=program, source='随桥模拟门诊工作笔记', exceptions='无',
            limits='仅用于资料收集与核对，诊疗决定由接诊医生作出。', review=True,
            confirmed=True, request_id='demo-'+kind, approved=share,
            patient_title=title, patient_body=body, patient_source='模拟门诊复诊指引'))

    experience('rule', '胸外科术后影像与手术侧别双核对',
        '逐字对照手术记录和 CT 报告的左右侧及肺叶。若不一致，保留两处原文，调阅原片请影像科复核。同步查验医嘱中的 CEA 是否齐备。',
        '术后,侧别,胸部CT,CEA', '肺结节术后影像复查', thoracic)
    experience('experience', '肌酐连续升高复诊排查要点',
        '肌酐连续两月上升时，先确认采样日与单位，再询问造影剂暴露、非甾体抗炎药（NSAIDs）使用及降压药调整时间。查尿微量白蛋白并记录留样条件。',
        '肌酐,造影剂,尿微量白蛋白', '糖尿病随访中肌酐持续上升', renal)
    experience('reply', '外院检验检查报告拍照提交说明',
        '请将报告平放，拍全医院名称、检查日期、项目名、数值与单位。多页报告请按页码依次上传。放大检查照片，反光或裁切处请换角度重拍。',
        '拍照,上传,外院报告,提交材料', '外院报告补交', share=True)

    for title, body in [('肺结节胸腔镜术后随访共识要点', LUNG_NOTE), ('糖尿病肾病门诊监测笔记', RENAL_NOTE)]:
        files.import_file(s, {}, title+'.md', ('# '+title+'\n\n'+body).encode('utf-8'))

    def question(label, options):
        return dict(label=label, options=[dict(label=v, score=i) for i, v in enumerate(options)])

    def grades(labels, cuts):
        return [dict(label=name, lo=cuts[i], hi=cuts[i+1], include=i==len(labels)-1)
                for i, name in enumerate(labels)]

    library.save_asset(s, dict(kind='scale', category='NRS-POSTOP', title='术后恢复与疼痛自评（NRS-术后）',
        dimension='演示综合分（疼痛原分另看第 1 题，未经临床验证）', questions=[
            question('过去 24 小时最痛时有几分？0 为无痛，10 为能想象的最剧烈疼痛', [str(i) for i in range(11)]),
            question('疼痛对昨夜睡眠有何影响？', ['未影响', '偶尔痛醒', '难以入睡']),
            question('今天在室内走动时疼痛有何影响？', ['可正常走动', '需要停下休息', '因痛无法走动'])],
        bounds=grades(['影响较小','需询问恢复情况','优先复核'], [0,4,7,14]),
        alerts=[dict(key='q1', score=7, message='自述疼痛明显，请及时联系患者核实疼痛变化及伴随症状。')]))
    library.save_asset(s, dict(kind='scale', category='DM-SELF', title='糖尿病居家自我管理评估',
        dimension='近一周管理困难度（演示用）', questions=[
            question(label, ['全部完成','部分完成','未完成']) for label in (
                '过去一周按约定监测血糖了吗？','过去一周按计划记录饮食了吗？','过去一周按约定完成活动计划了吗？')],
        bounds=grades(['按计划执行','需了解困难','建议逐项回顾'], [0,1,4,6])))

    library.save_asset(s, dict(kind='article', publish=True, category='胸外科',
        title='肺结节术后居家呼吸训练与复查须知', summary='从坐稳呼吸到整理复查材料，记录每天的恢复变化。',
        body="""回家后怎样练习呼吸？

按出院时康复人员示范的方法练习。坐稳，放松肩颈，用鼻子缓缓吸气，再经口慢慢呼出。每次练习后休息片刻，感到头晕或不适就停下。需要咳嗽时，可用小枕头轻轻支托切口。

今天比昨天走得轻松吗？

在医生允许的活动范围内分次短距离步行。记下走到哪里需要休息、咳嗽时哪里疼、夜里是否痛醒。若突然呼吸困难或出现剧烈胸痛，请立即急诊求助，不要等待线上回复。

复诊前把出院小结、病理报告、胸部 CT 报告和原片放在一起。若医生安排了 CEA 检查，请一并带上化验单。发现报告写的左右侧不同，请圈出原文交给医生核对。

虚构患教示例，具体训练和复查以出院医嘱为准。"""))
    library.save_asset(s, dict(kind='article', publish=True, category='内分泌科',
        title='看懂肌酐、糖化血红蛋白与尿微量白蛋白', summary='区分两项血检和一项尿检，学会带着日期、单位与用药记录复诊。',
        body="""先找采样日期，再看项目名称

血肌酐和肾脏清除代谢产物的能力有关。医生会结合估算肾小球滤过率（eGFR）和既往结果一起看。近期如有发热、腹泻或换药，请记下发生日期，复诊时说明。

糖化血红蛋白反映近两三个月的平均血糖水平。它无法告诉医生哪天出现了低血糖，请把家里测得的血糖、测量时间和当时的不适一起带来。

尿微量白蛋白来自尿样。报告上的 mg/L 表示浓度，mg/g 常用于尿白蛋白与肌酐的比值。两种数字不能直接比较。拍照时请把项目名、结果、单位和参考范围都拍全。

若照片只拍到项目名，请补交完整页。看不清的结果先留空，不要填零，也不要凭单次结果自行调药。

虚构患教示例，复查时间请与接诊医生确认。"""))


LUNG_NOTE = """虚构病例讨论用笔记，非正式学会共识。以下时间点仅对应演示方案，复查项目由主管医生结合术式与病理决定。

## 一、术后 1 个月，先还原恢复过程

复诊前把出院小结、手术记录、病理结论和本次复查资料按日期排好。分别记录手术日、出院日、检查日及报告签发日。外院资料晚到时，仍以实际检查日期定位，避免把补传的旧片当成新变化。

从患者能完成的活动问起：出院时走多远需要休息，现在能否完成同样的路程？追问静息与咳嗽时的疼痛、夜间睡眠、咳痰变化和切口情况。对新发或加重的不适，先交由医生评估紧急程度，再继续常规核对。

## 二、侧别与径线的核对红线

在手术记录中找到切除部位和术式，在 CT 所见中分别标记术区和其他结节。双肺均有描述时，先确定影像所指是否为同一靶区。例如手术记录写左上肺，报告写右下肺术后改变，应并列保留两段原文，不能把其中一处直接改成另一处。

调阅术前定位图和术后原始序列，记录层面、窗位、测量对象与单位。残端软组织影与其他肺叶的小结节应分开追踪。反光遮住数字时，即使能辨认单位也须留空；向患者索取清晰整页，必要时请影像科复阅并记录反馈日期。

## 三、CEA 缺项与异常分开处理

先确认出院医嘱是否安排了 CEA。已采血但尚未出结果、未做检查、报告漏页，分别登记。未收到结果时不能填零，也不能默认正常。补交时核实采样日期、检测机构、单位和本次参考区间。

若结果超出参考区间，先对照历史检验方法与基线，补问吸烟史及近期炎症情况，再结合病理和影像判断是否需要复测。单次数值不能确定复发。结束复诊前写明谁负责追踪补件、何时复核、如何向患者反馈。"""


RENAL_NOTE = """虚构门诊教学笔记，仅用于演示结构化复诊记录。监测间隔应结合个体风险和接诊医生安排。

## 一、把肌酐和 eGFR 放回同一条时间线

按采血日期整理历次血肌酐和估算肾小球滤过率（eGFR），保留检测机构、单位、参考范围和报告注明的估算公式。同日有多张报告时，先看标本编号，避免将重复打印件当成两次检测。肌酐单位不同时，在核实换算前分列展示。

用相对稳定时期的结果作参照。若连续两次肌酐上升，逐次查看同期 eGFR 变化，追问发热、腹泻、进食饮水减少及尿量变化。把造影检查、止痛药使用和降压药调整日期标在采血日旁边，区分患者回忆和处方记录。时间接近只能提供排查线索，不能据此自行停药。

## 二、糖化血红蛋白的监测周期

糖化血红蛋白反映近两至三个月的平均血糖水平。治疗方案调整后或尚未达到个体目标时，可与医生讨论约三个月后复查；控制稳定时可讨论每半年复查。记录下一次计划采血日期，避免将短期内的重复送检误解为两个完整观察周期。

若糖化结果和家庭血糖记录差异明显，询问测量时段、近期低血糖、贫血和输血情况。保留空腹、餐后等标记，避免单用平均值掩盖血糖波动。

## 三、尿微量白蛋白留样与补件

先核对医嘱要求的是单次尿样还是定时收集。单次检测优先按检验科要求留清晨中段尿，使用指定的清洁容器，标注留样时间并及时送检。近期剧烈运动、发热、尿路感染症状或经期可能影响结果，采样前应主动说明，由医生决定是否改期。

尿白蛋白浓度常以 mg/L 表示，尿白蛋白与肌酐比值（UACR）可用 mg/g 表示。两者分别登记，不能直接连成趋势线。若截图在项目名处截断，保留空值，索取含结果和单位的完整页。异常结果结合留样条件与既往记录复核，必要时安排重复检测。"""


def reset(s,d):
    s.medical()
    require(briefing.demo_enabled(s),'仅演示服务可以重置',403)
    c = s.db
    c.execute('SAVEPOINT demo_reset')
    try:
        rebuild(c)
        c.execute('RELEASE demo_reset')
    except Exception:
        c.execute('ROLLBACK TO demo_reset')
        c.execute('RELEASE demo_reset')
        raise
    return dict(ok=True)


def rebuild(c):
    c.execute("DELETE FROM meta WHERE key GLOB 'demo-upload:*'")
    c.execute('DELETE FROM chunks')
    for table in """work_artifact attachment_extract reuse_event draft_reference comparison_review comparison
        assist_use assist_edit assist_draft reading_candidate reading document_detail todo_action todo
        followup_plan handoff staged_file task_link invite_receipt invite device_binding notice message
        action_request conversation assessment document attachment task observation decision job journey_state enrollment
        member write_receipt wiki_action wiki_impact wiki_entry wiki_scan wiki_topic
        knowledge_proposal knowledge_action knowledge_version knowledge_item kb_change kb_job kb_page
        kb_version kb_file article_draft uploaded_library edition page asset metric stage version program""".split():
        c.execute('DELETE FROM '+table)
    c.execute("DELETE FROM sessions WHERE owner!=?",(DOCTOR,))
    c.execute("DELETE FROM challenge")
    c.execute("DELETE FROM sqlite_sequence")
    seed(c)


UPLOAD_TITLES = {'林安': '补交 CEA 或新报告', '周晴': '补交完整化验单'}


def upload_link(s, d):
    s.medical()
    require(briefing.demo_enabled(s), '仅演示服务可生成上传链接', 403)
    e = s.enrollment(d.get('eid'))
    require(e['name'] in UPLOAD_TITLES, '请选择演示患者')
    token = secrets.token_urlsafe(18)
    expires = care.after(1)
    s.db.execute("DELETE FROM meta WHERE key GLOB 'demo-upload:*' AND substr(value,1,19)<=?", (stamp(),))
    s.db.execute('INSERT INTO meta VALUES(?,?)', ('demo-upload:'+care.digest(token),
                 expires+j([e['id'], e['member'], e['name']])))
    return dict(link='/demo-upload/'+token, expires=expires, title=UPLOAD_TITLES[e['name']])


def upload(s, d):
    require(briefing.demo_enabled(s), '仅演示服务可上传', 403)
    token = d.get('token')
    require(isinstance(token, str) and len(token)==24, '上传链接无效', 410)
    key = 'demo-upload:'+care.digest(token)
    row = s.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    require(row and row[0][:19]>stamp(), '上传链接已使用或过期', 410)
    eid, member, name = json.loads(row[0][19:])
    e = s.enrollment(eid)
    require((e['member'], e['name']) == (member, name), '入组已变化', 410)
    filename, ext, body = care.decode_file(d, ['.png','.jpg','.jpeg','.webp'])
    if ext == '.webp':
        require(body[:4]==b'RIFF' and body[8:12]==b'WEBP', '图片格式不符')
    mime = {'.png':'image/png','.webp':'image/webp'}.get(ext,'image/jpeg')
    title = UPLOAD_TITLES[name]
    now = stamp()
    tid = s.db.execute("""INSERT INTO task(eid,kind,title,due,created,submitted,payload,response,allow_upload)
        VALUES(?,'report',?,?,?,?,'{}','[]',1)""",(eid,title,day(),now,now)).lastrowid
    aid = followup.archive_report(s.db, eid, dict(name=filename,mime=mime,body=body), f'task:{tid}', tid)
    inbox.enqueue(s.db,eid,member,f'task:{tid}',title,filename,['随访提交','新报告'],task=tid)
    s.db.execute('DELETE FROM meta WHERE key=?', (key,))
    return eid, aid
