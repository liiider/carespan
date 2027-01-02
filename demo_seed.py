"""仅在独立演示工作库中重建的虚构资料。"""
import secrets
import json
import followup
from io import BytesIO
from pathlib import Path

from catalog import j, CATALOG, index_text
import dossier
import sqlite3
from contextlib import closing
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
    if not ct:
        put(80,560 if cropped else 1060,"注：肌酐采用酶法。",24,teal)
    if ct and any('░' in value for _,value,_ in lines):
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


def seed(c, specialty='all'):
    require(specialty in ('all','thoracic','endocrine'),'演示科室无效')
    lung, renal = specialty=='thoracic', specialty=='endocrine'
    if lung or renal:
        c.executemany('INSERT OR REPLACE INTO meta VALUES(?,?)',[
            ('doctor_specialty',specialty),('demo_cloud','1'),
            ('doctor_name','Dr. Alex' if lung else 'Dr. Claire'),
            ('doctor_dept','胸外科' if lung else '内分泌与肾病')])
    lin = zhou = None
    s = Scope(c,DOCTOR)
    patient = Scope(c,phone_owner(DEMO_MOBILE))

    def enroll(name, sex, title, disease, stage, description, stages, metrics):
        program = programs.save_program(s, dict(title=title, disease=disease, description=description,
            stages=[dict(title=t, body=b) for t, b in stages]))
        programs.save_metrics(s, dict(ref=program['ref'], metrics=[
            dict(key=k, type='number', label=l, unit=u, position=i, enabled=1)
            for i, (k, l, u) in enumerate(metrics, 1)]))
        mid = care.add_member(patient,dict(name=name,sex=sex,birth=BIRTH.get(name,'') if specialty!='all' else ''))['id']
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
        env = dict(institution='随桥示范医院',exam_date=exam,report_date=exam)
        if 'CT' in name:
            env.update(document_type='检查报告',body_site='胸部',conclusion_raw=fields[0]['candidate_value'])
        else:
            env.update(document_type='生化检验单',specimen='空腹静脉血',notes=['第 1 页：肌酐采用酶法。'])
            for x in fields:
                x['specimen'] = {'creatinine':'血清','hba1c':'全血','urine_albumin_conc':'点尿'}[x['field_key']]
            fields[0]['method']='酶法'
        briefing.store_fields(c,briefing.original(s,eid,aid),dates+fields,'demo_seed',env)
        return 'A:'+str(aid)

    year = int(day()[:4]) - (day()[5:] < '12-21')
    oct18,nov18,dec18 = [f'{year}-{m}-18' for m in (10,11,12)]
    if not renal:
        lin = enroll('林安','男','肺癌术后与围术期随访' if lung else '胸外科术后复诊','肺癌' if lung else '肺结节',3 if lung else 2,
            '按出院医嘱衔接伤口恢复、病理回顾与影像复查，重点核对手术部位及报告完整性。',
            ([('术前准备','核对签字、手术计划、会诊与抗凝用药。')] if lung else []) + [
                ('术后 1 周出院核对', '对照出院小结核实术式和侧别，询问切口、疼痛及呼吸情况，确认病理回报时间。'),
                ('术后 1 个月复查', '对照手术记录与胸部 CT 原片，核实侧别和测量径线，按医嘱查验 CEA 报告。'),
                ('术后 3 个月长期随访', '回顾活动耐量及症状变化，结合病理和前次影像与主管医生确认下次复诊时间。')]+(reference_stages('P05') if lung else []),
            [('cea','CEA','ng/mL'), ('diameter','主病灶/残端径线','mm')])
        c.execute('UPDATE enrollment SET started=? WHERE id=?',(nov18+' 08:00:00',lin))
        surgery = document(lin,'手术记录','单孔胸腔镜左上肺叶楔形切除术',nov18)
        last = document(lin,'上次交代','术后 1 个月复查胸部 CT 和肿瘤标志物 CEA，带齐两份报告复诊',nov18)
        finding = '中转开胸、左肺下叶切除+淋巴结清扫术后' if lung else '右下肺术后改变，术区少量渗出'
        png = report('林安',dec18,[(finding,'',''),('双肺其余肺野透亮。','',''),
                     ('纵隔未见明显肿大淋巴结。','',''),('主病灶/残端测量径线','░ ▒','mm')],ct=True)
        scan = attach(lin,'术后胸部CT.png',dec18,dec18+' 15:20:00',png,[
            briefing.field('site','影像所见',finding,evidence=finding),
            briefing.field('diameter','主病灶/残端测量径线',None,'mm',
                           reason='原图局部反光模糊，无法确认毫米数值，请查看原件第 1 页后补填')])
        fact = writer(c,lin)
        fact('S01','surgery','肺手术',nov18,'D:'+str(surgery),side='左',lobe='上叶',
             approach='单孔胸腔镜',resection='楔形切除',operation=nov18+' 单孔胸腔镜左上肺楔形切除')
        if lung:
            fact('S01','surgery','肺手术',dec18,scan,side='左',lobe='下叶',approach='中转开胸',resection='肺叶切除+淋巴结清扫')
            pathology = document(lin,'病理与分子检测','浸润性腺癌，切缘阴性，pT1bN0M0 IA2，EGFR 19del 阳性',nov18)
            fact('S01','surgery','肺手术',nov18,'D:'+str(pathology),diagnosis='肺腺癌术后',pathology='浸润性腺癌',
                 stage='pT1bN0M0 IA2',gene='EGFR 19del 阳性',margin='阴性')
            fact('D01','decision','上次交代',nov18,'D:'+str(last),'decision',ct='已收到',cea='未收到')
            c.execute('INSERT INTO decision(eid,title,reason,basis) VALUES(?,?,?,?)',
                      (lin,'复查胸部 CT 和 CEA','术后复诊','出院医嘱'))
            seed_lung(s,patient,enroll,document,attach,s.enrollment(lin)['program'])
        else:
            site = c.execute("SELECT id FROM attachment_extract WHERE eid=? AND field_key='site'",(lin,)).fetchone()
            fact('S01','surgery','肺手术',dec18,'E:'+str(site[0]),side='右',lobe='下叶')
    if not lung:
        zhou = enroll('周晴','女','糖尿病与慢性肾病（CKD）随访' if renal else '内分泌与肾病随访','糖尿病',2,
            '按采样日期追踪血糖控制与肾功能变化，结合用药、家庭监测和尿检资料复核异常趋势。', [
                ('基线评估', '登记既往肾功能、血糖控制目标、家庭血压和现用药物，核实采样日期。'),
                ('长期随访', '按时间对照肌酐、糖化血红蛋白和尿白蛋白，记录漏测原因及用药变化。'),
                ('肾功能预警复核', '核对肌酐与 eGFR，询问近期感染、造影及药物调整，由医生判断复查时机。')],
            [('creatinine','肌酐','μmol/L'), ('hba1c','糖化血红蛋白','%'), ('urine_albumin_conc','尿微量白蛋白','mg/L')])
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
                fields.append(briefing.field('urine_albumin_conc','尿微量白蛋白',reason='截屏裁切，请查看原件第 1 页并索取完整报告后补填'))
            attach(zhou,exam+'检验单.png',exam,f'{year}-12-{received} 09:12:00',
                   report('周晴',exam,labs,cropped=exam==nov18),fields)
        if renal:
            xu = seed_renal(s,zhou,enroll,document,[oct18,nov18,dec18])
    chen = enroll('韩梅' if renal else '陈默','女' if renal else '男',
        '内分泌门诊初访' if renal else '胸外科门诊初访' if lung else '门诊初访','初次随访',1,
        '收集首次门诊咨询背景，区分患者自述与已核实资料，明确复诊准备事项。', [
            ('待核实', '核实肺结节发现时间和首次影像资料。' if lung else '登记主诉、既往史及检查来源，核实血压测量条件和采血时是否空腹。'),
            ('常规随访', '对照薄层 CT 原片与既往报告。' if lung else '复核原始报告，记录家庭血压及空腹血糖，确认下一次复诊安排。')],
        [('fev1_pct','肺功能 FEV1 占预计值','%')] if lung else [('sbp','收缩压','mmHg'), ('fasting_glucose','空腹血糖','mmol/L')])
    document(chen,'初诊背景','外院发现肺结节，待补充影像资料。' if lung else '患者自述近期在外院体检，曾测血压及空腹血糖，尚未提供原始报告。既往用药与检查日期待核实。',day())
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
        if not eid:
            continue
        c.execute("""INSERT INTO followup_plan(eid,member,due,content,state,created,updated)
                     VALUES(?,?,?,?,'待发起',?,?)""",
                  (eid, s.enrollment(eid)['member'], day(offset), content, now, now))
        inbox.sync_plan(c, eid)
    invite = care.invite_create(s, dict(kind='register'))
    item = care.public_invite(c, invite['link'].split('/')[-1], '')
    care.invite_submit(c, item, dict(name='林溪' if renal else '苏晚', phone='00000000004', mrn='DEMO-004',
                                     consent=True, remember=False))
    seed_library(s, lin and s.enrollment(lin)['program'], zhou and s.enrollment(zhou)['program'])
    if renal:
        scale = c.execute("SELECT current FROM asset WHERE ref='S02'").fetchone()
        if scale:
            task = care.dispatch(s,dict(eid=xu,kind='scale',ref='S02',ver=scale[0],confirmed=True))
            care.submission(patient,dict(id=task['id'],answers={f'q{i}':int(i%2==0) for i in range(1,9)}))
    for eid in filter(None,(lin,zhou)):
        src = briefing.Sources(s,eid)
        briefing.save(src,'visit_brief','复诊简报',briefing.fallback(src),dict(mode='deterministic_fallback'))


def seed_library(s, thoracic, renal):
    if not (thoracic and renal):
        import_reference(s,thoracic)

    def experience(kind, title, body, keywords, applies, program='', share=False):
        knowledge.save(s, dict(kind=kind, title=title, body=body, keywords=keywords,
            applies=applies, program=program, source='随桥模拟门诊工作笔记', exceptions='无',
            limits='仅用于资料收集与核对，诊疗决定由接诊医生作出。', review=True,
            confirmed=True, request_id='demo-'+kind, approved=share,
            patient_title=title, patient_body=body, patient_source='模拟门诊复诊指引'))

    if thoracic:
        experience('rule', '手术侧别与术式双核对' if not renal else '胸外科术后影像与手术侧别双核对',
            '逐字对照手术记录和 CT 报告的左右侧、肺叶、入路和切除范围。若不一致，保留两处原文，调阅原片请影像科复核。同步查验医嘱中的 CEA 是否齐备。',
            '术后,侧别,胸部CT,CEA', '肺结节术后影像复查', thoracic)
    if renal:
        experience('experience', '肌酐连续升高复诊排查要点',
            '肌酐连续两月上升时，先确认采样日与单位，再询问造影剂暴露、非甾体抗炎药（NSAIDs）使用及降压药调整时间。查尿微量白蛋白并记录留样条件。',
            '肌酐,造影剂,尿微量白蛋白', '糖尿病随访中肌酐持续上升', renal)
    if not (thoracic and renal):
        experience('preference','围术期抗凝与抗板用药核查' if thoracic else '调药后血钾与肾功复查',
            '核对抗凝药、抗板药末次用药与书面安排，缺项提请医生确认。' if thoracic else '按医生复查计划对照调药日期，分别追踪血钾与肌酐报告。',
            '抗凝,围术期' if thoracic else '调药,血钾,肌酐','复诊核对')
    experience('reply', '外院影像资料拍照提交说明' if not renal else '外院化验单拍照提交说明' if not thoracic else '外院检验检查报告拍照提交说明',
        '请将报告平放，拍全医院名称、检查日期、项目名、数值与单位。多页报告请按页码依次上传。放大检查照片，反光或裁切处请换角度重拍。',
        '拍照,上传,外院报告,提交材料', '外院报告补交', share=True)

    for title, body in [('肺结节胸腔镜术后随访共识要点', LUNG_NOTE), ('糖尿病肾病门诊监测笔记', RENAL_NOTE)]:
        if (body==LUNG_NOTE and not thoracic) or (body==RENAL_NOTE and not renal):
            continue
        files.import_file(s, {}, title+'.md', ('# '+title+'\n\n'+body).encode('utf-8'))

    def question(label, options):
        return dict(label=label, options=[dict(label=v, score=i) for i, v in enumerate(options)])

    def grades(labels, cuts):
        return [dict(label=name, lo=cuts[i], hi=cuts[i+1], include=i==len(labels)-1)
                for i, name in enumerate(labels)]

    if thoracic:
        library.save_asset(s, dict(kind='scale', category='NRS-POSTOP', title='术后恢复与疼痛自评（NRS-术后）',
            dimension='演示综合分（疼痛原分另看第 1 题，未经临床验证）', questions=[
                question('过去 24 小时最痛时有几分？0 为无痛，10 为能想象的最剧烈疼痛', [str(i) for i in range(11)]),
                question('疼痛对昨夜睡眠有何影响？', ['未影响', '偶尔痛醒', '难以入睡']),
                question('今天在室内走动时疼痛有何影响？', ['可正常走动', '需要停下休息', '因痛无法走动'])],
            bounds=grades(['影响较小','需询问恢复情况','优先复核'], [0,4,7,14]),
            alerts=[dict(key='q1', score=7, message='自述疼痛明显，请及时联系患者核实疼痛变化及伴随症状。')]))
    if renal:
        library.save_asset(s, dict(kind='scale', category='DM-SELF', title='糖尿病居家自我管理评估',
            dimension='近一周管理困难度（演示用）', questions=[
                question(label, ['全部完成','部分完成','未完成']) for label in (
                    '过去一周按约定监测血糖了吗？','过去一周按计划记录饮食了吗？','过去一周按约定完成活动计划了吗？')],
            bounds=grades(['按计划执行','需了解困难','建议逐项回顾'], [0,1,4,6])))

    if thoracic:
        library.save_asset(s, dict(kind='article', publish=True, category='胸外科',
        title='肺结节术后居家呼吸训练与复查须知', summary='从坐稳呼吸到整理复查材料，记录每天的恢复变化。',
        body="""回家后怎样练习呼吸？

按出院时康复人员示范的方法练习。坐稳，放松肩颈，用鼻子缓缓吸气，再经口慢慢呼出。每次练习后休息片刻，感到头晕或不适就停下。需要咳嗽时，可用小枕头轻轻支托切口。

今天比昨天走得轻松吗？

在医生允许的活动范围内分次短距离步行。记下走到哪里需要休息、咳嗽时哪里疼、夜里是否痛醒。若突然呼吸困难或出现剧烈胸痛，请立即急诊求助，不要等待线上回复。

复诊前把出院小结、病理报告、胸部 CT 报告和原片放在一起。若医生安排了 CEA 检查，请一并带上化验单。发现报告写的左右侧不同，请圈出原文交给医生核对。

虚构患教示例，具体训练和复查以出院医嘱为准。"""))
    if renal:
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
    for table in """work_artifact attachment_envelope attachment_extract metric_template reuse_event draft_reference comparison_review comparison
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
    seed(c,dossier.specialty_for(c) or 'all')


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


BIRTH = dict(林安='1967-03-10',沈清='1975-09-22',顾明='1959-04-01',陈默='1986-02-15',
             周晴='1963-02-17',许宁='1972-08-23',韩梅='1981-11-16')
LABELS = dict(operation='手术',pathology='病理',margin='切缘',gene='分子检测',stage='分期',
    diagnosis='诊断',history='病程',complication='并发症',drug='在用',plan='利伐沙班 · 围术期安排',
    consult='心内科会诊',training='呼吸训练',ct='胸部 CT',cea='CEA',adjustment='治疗调整',
    hypoglycemia='低血糖',residual='结节',density='密度',diameter='总径',solid='实性径',shape='形态',
    **dossier.RULES['surgery'])


def writer(c,eid):
    def write(code,kind,label,date,ref,category='baseline',required=(),**values):
        now = stamp()
        c.execute("""INSERT INTO clinical_entity(eid,entity_key,kind,label,meta_json,created,updated)
                     VALUES(?,?,?,?,?,?,?) ON CONFLICT(eid,entity_key) DO NOTHING""",
                  (eid,code,kind,label,j(dict(required=required)),now,now))
        entity = c.execute('SELECT id FROM clinical_entity WHERE eid=? AND entity_key=?',(eid,code)).fetchone()[0]
        c.executemany("""INSERT INTO clinical_fact(eid,entity_id,category,field_key,field_label,value,unit,
                         clinical_date,source_ref,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            [(eid,entity,category,k,LABELS[k],str(v),'mm' if k in ('diameter','solid') else '',date,ref,now,now)
             for k,v in values.items()])
    return write


def reference_stages(code):
    if not CATALOG.is_file():
        return []
    with closing(sqlite3.connect(CATALOG.as_uri()+'?mode=ro',uri=True)) as db:
        return db.execute("""SELECT s.title,s.body FROM stage s JOIN program p ON p.ref=s.ref AND p.current=s.ver
            WHERE s.ref=? AND (s.ref!='P05' OR s.position IN (5,6,12)) ORDER BY s.position""",(code,)).fetchall()


def seed_lung(s,patient,enroll,document,attach,program):
    c = s.db
    eid = enroll('沈清','女','肺结节长期主动监测','多发肺结节',1,'按病灶编号对照薄层 CT。',
        [('影像随访','逐枚记录密度、总径、实性径与形态变化。')],[])
    fact = writer(c,eid)
    for year,size,solid in zip(range(2022,2027),[5,5,6,8,10],[0,0,0,2,4]):
        date = f'{year}-06-12'
        density = '混合磨玻璃' if solid else '纯磨玻璃'
        shape = '见分叶' if year==2026 else '边缘光整'
        lines = [('N01 右肺下叶背段 '+density,str(size),'mm'),('实性成分 · '+shape,str(solid),'mm'),
                 ('N02 左肺上叶 纯磨玻璃 · 光整','4','mm')]
        finding = '；'.join(' '.join(line) for line in lines)
        ref = attach(eid,date+' 薄层CT.png',date,date+' 10:00:00',report('沈清',date,lines,ct=True),
                     [briefing.field('site','影像所见',finding,evidence=finding)])
        fact('N01','lesion','右肺下叶背段',date,ref,'ct',density=density,diameter=size,solid=solid,shape=shape,
             residual=f'N01 右肺下叶背段 {size} mm')
        fact('N02','lesion','左肺上叶',date,ref,'ct',density='纯磨玻璃',diameter=4,solid=0,shape='光整',
             residual='N02 左肺上叶 4 mm')
    mid = care.add_member(patient,dict(name='顾明',sex='男',birth=BIRTH['顾明']))['id']
    eid = care.join(patient,dict(member=mid,ref=program,ver=1))['eid']
    c.execute('UPDATE enrollment SET stage=1 WHERE id=?',(eid,))
    fact = writer(c,eid)
    for title,side,lobe in [('手术计划','左','上'),('术前谈话签字','右','下')]:
        op = '拟行'+side+lobe+'肺切除'
        ref = 'D:'+str(document(eid,title,op,day(-7)))
        fact('S01','surgery','拟行肺切除',day(-7),ref,side=side,lobe=lobe+'叶',
             **({'operation':op} if title=='手术计划' else {}))
    for i in range(7):
        task = care.dispatch(s,dict(eid=eid,kind='instruction',title='居家呼吸训练',body='完成约定的呼吸训练后打卡。',
                                    confirmed=True,due=day(i-6)))
        if i<5:
            care.submission(patient,dict(id=task['id'],read=True))
    ref = 'D:'+str(document(eid,'入院准备','肺结节合并房颤，长期服用利伐沙班，围术期安排待确认。心内科会诊未收到。呼吸训练 5/7 次。',day()))
    fact('C01','condition','房颤',day(),ref,required=['consult','training'],diagnosis='肺结节合并房颤')
    fact('C01','condition','房颤',day(),ref,'preparation',training='5/7 次')
    fact('M01','medication','利伐沙班',day(),ref,required=['plan'],drug='利伐沙班（抗凝）',plan='待确认')


def seed_renal(s,zhou,enroll,document,dates):
    c=s.db
    xu = enroll('许宁','男','2 型糖尿病综合管理','2 型糖尿病',1,'对照饮食、服药与居家血糖记录。',
        [('居家监测','记录空腹、餐后两小时和夜间低血糖事件。')]+reference_stages('P08'),
        [('glucose','空腹血糖','mmol/L'),('glucose_2h','餐后2小时血糖','mmol/L')])
    author = care.profile(c)['doctor_name']

    def readings(eid,date,**values):
        metrics = dossier.DEFAULT_METRICS
        body = '；'.join(metrics[k]['label']+' '+str(v)+' '+metrics[k]['canonical_unit'] for k,v in values.items())
        doc = document(eid,'复诊监测记录',body,date)
        for k,v in values.items():
            m = metrics[k]
            metric = dict(key=k,label=m['label'],unit=m['canonical_unit'],type='number',options=[])
            c.execute("""INSERT INTO reading(eid,document,metric,value,observed,created,author,basis,category)
                         VALUES(?,?,?,?,?,?,?,'复诊监测记录','医生确认')""",(eid,doc,j(metric),str(v),date,date+' 10:00:00',author))
    for i,date in enumerate(dates):
        readings(zhou,date,egfr=[63,57,51][i],uacr=[318,350,398][i],sbp=[142,138,132][i],glucose=[7.2,6.3,7.1][i],
                 **[dict(potassium=4.2,hba1c=7.1),dict(potassium=4.6),{}][i])
        readings(xu,date,glucose=[6.1,9.3,7.8][i],glucose_2h=[10.2,14.6,9.7][i],**(dict(hba1c=8.4) if i==2 else {}))
    fact=writer(c,zhou)
    ref='D:'+str(document(zhou,'专科复诊','2 型糖尿病病程 14 年，糖尿病肾病，CKD G3a A3。',dates[-1]))
    fact('C01','condition','糖尿病',dates[-1],ref,diagnosis='2 型糖尿病合并糖尿病肾病',history='2 型 · 14 年',
         stage='G3a A3',complication='糖尿病肾病')
    for code,drug,date,action in [('M01','SGLT2i',dates[0],'启动治疗'),('M02','RASi',dates[1][:8]+'25','调整方案')]:
        ref='D:'+str(document(zhou,'用药记录',drug+' · '+action+'（模拟记录）',date))
        fact(code,'medication',drug,date,ref,drug=drug,adjustment=action)
    for eid in (zhou,xu):
        for offset in (-6,-2):
            body = '患者自述'+('夜间' if eid==xu else '')+'低血糖，待核对家庭读数'
            ref='D:'+str(document(eid,'居家记录',body,day(offset)))
            writer(c,eid)('C01','condition','糖尿病',day(offset),ref,'event',hypoglycemia=body)
    return xu


def import_reference(s,thoracic):
    c=s.db
    docs = {}
    if CATALOG.is_file():
        with closing(sqlite3.connect(CATALOG.as_uri()+'?mode=ro',uri=True)) as db:
            for ref in (['S01','A01'] if thoracic else ['S02']):
                asset = db.execute('SELECT * FROM asset WHERE ref=?',(ref,)).fetchone()
                if not asset:
                    continue
                edition = db.execute('SELECT * FROM edition WHERE ref=? AND ver=?',(ref,asset[4])).fetchone()
                c.execute('INSERT INTO asset VALUES(?,?,?,?,?,?,?,?,?,?)',asset)
                c.execute('INSERT INTO edition VALUES(?,?,?,?,?,?,?)',edition)
                index_text(c,asset[1],ref,asset[4],asset[2],'1',edition[5])
            if not thoracic:
                for ref,start,end in [('L01',41,44),('L02',1,3)]:
                    title = db.execute('SELECT title FROM asset WHERE ref=?',(ref,)).fetchone()
                    if title:
                        docs[title[0]] = '\n\n'.join(f'## 原文第 {p} 页\n\n{body}' for p,body in db.execute(
                            'SELECT page,body FROM page WHERE ref=? AND page BETWEEN ? AND ? ORDER BY page',(ref,start,end)))
    if thoracic:
        docs['中华医学会肺癌临床诊疗指南（2025版）围术期与随访要点']='\n\n'.join(
            '## '+t+'\n\n'+b for t,b in reference_stages('P05')) or '演示摘记：复诊核对病理、手术记录及复查安排。'
        if not c.execute("SELECT 1 FROM asset WHERE ref='A01'").fetchone():
            library.save_asset(s,dict(kind='article',category='胸外科',publish=True,title='肺癌术后随访与自我监测',
                                     body='按出院医嘱整理复查报告，记录呼吸和切口变化，复诊时交给主管医生。'))
    else:
        library.save_asset(s,dict(kind='article',category='内分泌科',publish=True,title='糖尿病居家血糖监测与低血糖应对须知',
            body='请记录测量时间、与进餐的间隔、血糖读数及不适。发生低血糖时请遵循医生提供的应急方案，及时求助。复诊时带上记录与用药清单。'))
        if not docs:
            docs['糖尿病复诊资料清单']='演示笔记：按日期整理血糖、肾功和尿检资料，带齐调药记录。'
    for title,body in docs.items():
        files.import_file(s,{},title+'.md',('# '+title+'\n\n'+body).encode())
