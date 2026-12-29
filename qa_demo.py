"""新建双专科虚构体验库。所有建档、提交、医生动作和知识审核均为演练。"""
import argparse
import base64
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import care
import course
import followup
import inbox
import knowledge
import programs
import qa_recovery
import workspace
from catalog import connect, scalar
from core import DOCTOR, Fault, Scope, day


def sample_pdf(date):
    """用基本 PDF 字体产生一页虚构收件清单，原件可保存和逐字核对。"""
    stream = (
        '0.1 0.23 0.33 rg 46 680 503 112 re f\n'
        '1 1 1 rg BT /F1 12 Tf 68 759 Td (FOLLOW-UP    /    FICTIONAL SAMPLE) Tj ET\n'
        'BT /F1 26 Tf 68 709 Td (Report delivery checklist) Tj ET\n'
        '0.1 0.23 0.33 rg BT /F1 16 Tf 62 610 Td (File reference      QA-REPORT-001) Tj ET\n'
        f'BT /F1 16 Tf 62 564 Td (Report date         {date}) Tj ET\n'
        'BT /F1 16 Tf 62 518 Td (Page count         1 of 1) Tj ET\n'
        '0.7 0.77 0.8 RG 62 474 m 524 474 l S\n'
        'BT /F1 13 Tf 62 433 Td (Sample for reviewing the original file in a training case.) Tj ET\n'
        'BT /F1 13 Tf 62 405 Td (No test results, patient identifiers or clinical instructions.) Tj ET\n'
        'BT /F1 12 Tf 62 94 Td (DEMONSTRATION ONLY   /   NOT A CLINICAL REPORT) Tj ET\n'
    )
    objects = ['<< /Type /Catalog /Pages 2 0 R >>',
               '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
               '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
               '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
               f'<< /Length {len(stream)} >>\nstream\n{stream}endstream']
    document = b'%PDF-1.4\n'
    offsets = []
    for i, spec in enumerate(objects, start=1):
        offsets.append(len(document))
        document += f'{i} 0 obj\n{spec}\nendobj\n'.encode('ascii')
    start = len(document)
    table = ''.join(f'{n:010} 00000 n \n' for n in offsets)
    document += (f'xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\n'
                 f'startxref\n{start}\n%%EOF\n').encode('ascii')
    return document


def register(doctor, plan, name, phone):
    c = doctor.db
    invite = care.invite_create(doctor, dict(kind='register'))
    token = invite['link'].split('/')[-1]
    _, proof = care.invite_submit(c, care.public_invite(c, token, ''),
                                  dict(name=name, phone=phone, consent=True, remember=False))
    user = care.invite_review(doctor, dict(id=invite['id'], action='approve', program=plan['ref'], ver=plan['ver']))
    cookie, _ = care.invite_claim(c, care.public_invite(c, token, proof))
    return user, cookie


def received(doctor, tid, answer, plan, days):
    def act(kind, **fields):
        inbox.act(doctor, dict(id=tid, kind=kind, request_id=f'sample-{tid}-{kind}', **fields))
    act('read')
    act('public_reply', content=answer, visible_to_patient=True)
    act('schedule_next', content=plan, due=day(days))
    act('contact_log', method='电话已联系', complete=True)


def thoracic(doctor):
    c = doctor.db
    plan = programs.save_program(doctor, dict(
        title='胸外科 · 术后随访', disease='胸外科（虚构）', description='演练资料接收、反馈和下一次安排。',
        stages=[dict(title='核对上次材料', body='先确认报告的日期、页数和清晰度。保留对应回执。'),
                dict(title='继续随访', body='核对是否还有待补材料，医生确认后再安排联系。')]))
    user, cookie = register(doctor, plan, '小桥', '13000000001')
    eid = user['eid']
    task = followup.create(doctor, dict(eid=eid, kind='report', title='复查资料核对', due=day(), confirmed=True))
    followup.change_link(doctor, dict(id=task['link_id'], action='forwarded'))
    token = task['link'].split('/')[-1]
    file = followup.public_task(c, 'task-upload', dict(token=token, name='虚构复查资料清单.pdf',
                    data=base64.b64encode(sample_pdf(day(-3))).decode('ascii')), cookie)
    followup.public_task(c, 'task-submit', dict(token=token, files=[file['id']], request_id='upload-check',
                                               file_dates={str(file['id']): day(-3)}), cookie)
    tid = scalar(c, 'SELECT id FROM todo WHERE task=? AND eid=?', task['id'], eid)
    received(doctor, tid, '已收到您上传的清单，请保留原件。', '电话核对复查资料是否齐全', 3)
    key = (care.binding(c, cookie)['id'], eid, 'sample')
    followup.consultation(c, key, user['member'], 'handoff', dict(confirmed=True, request_id='question',
        question='上次的清单我已经交过了。下次复查要带哪些材料？还需要再交一遍吗？',
        summary='确认复查时需携带的材料及是否要重复上传。', occurred=day()))
    pending = scalar(c, 'SELECT id FROM todo WHERE eid=? AND handoff IS NOT NULL', eid)
    doc = scalar(c, "SELECT id FROM document WHERE eid=? AND task=? AND kind='报告'", eid, task['id'])
    care.confirm_note(doctor, dict(eid=eid, todo=pending, source_document=doc, occurred=day(),
                                  content='已对照复查清单，文件共一页。患者询问是否需要重复提交。',
                                  basis='对照上传原件与转交问题', request_id='check-report', confirmed=True))
    return plan, user


def endocrine(doctor):
    c = doctor.db
    plan = programs.save_program(doctor, dict(
        title='内分泌 · 居家监测', disease='内分泌（虚构）', description='演练多时点自测和未测原因的回顾。',
        stages=[dict(title='回顾监测记录', body='按实际测量时刻整理。记录单位、来源和未测原因。')]))
    programs.save_metrics(doctor, dict(ref=plan['ref'], metrics=[
        dict(key='am', type='number', label='晨间自测', enabled=1, unit='mmol/L', position=1)]))
    user, cookie = register(doctor, plan, '小宁', '13000000002')
    eid = user['eid']
    task = followup.create(doctor, dict(eid=eid, kind='monitor', title='晨间自测记录', confirmed=True,
                                        fields=course.monitor_fields(doctor, dict(eid=eid))))
    followup.change_link(doctor, dict(id=task['link_id'], action='forwarded'))
    readings = [dict(key='am', observed=day(ago)+'T07:45', value=value, missing='' if value else '外出未带仪器')
                for ago, value in [(-3, ''), (-2, '6.1'), (-1, '5.9')]]
    followup.public_task(c, 'task-submit', dict(token=task['link'].split('/')[-1], readings=readings,
                                               request_id='self-report'), cookie)
    tid = scalar(c, 'SELECT id FROM todo WHERE eid=? AND task=?', eid, task['id'])
    course.review(doctor, dict(id=course.series(c, eid)[0]['id'], eid=eid, value='5.8',
                               basis='与患者手写记录逐项核对', request_id='verify', confirmed=True))
    care.confirm_note(doctor, dict(eid=eid, todo=tid, occurred=day(), content='已核对最近两次的自测时刻和单位。外出当天未测。',
                                  basis='电话核对', request_id='check-monitor', confirmed=True))
    received(doctor, tid, '自测记录和外出未测的说明都收到了。', '回顾居家记录和未测原因', 7)
    return plan, user


def materials(doctor, first, second):
    def approve(key, kind, title, body, applies, keywords='', **fields):
        defaults = dict(source='虚构门诊工作笔记 · 演练用', exceptions='无', limits='只用于资料核对，不作诊疗判断')
        knowledge.save(doctor, dict(request_id='material-' + key, confirmed=True, review=True, kind=kind, title=title,
                                    body=body, keywords=keywords, applies=applies, **{**defaults, **fields}))

    words = '复查材料、复查要带、带哪些、再交一遍、重复上传、保留原件'
    approve('source', 'standard', '随访资料收件规范（虚构）',
            '按原回执核对报告日期和页数。没有看到原文时，只能说明收到了文件。',
            '核对复查材料', words, source='虚构资料规范 · 收件章节', program=first['ref'])
    approve('receipt', 'experience', '已交材料不重复催收',
            '先核实哪些材料已收到，再单独列出需要补充的内容。不要要求重复上传同一份清晰的原件。',
            '已交过资料且询问复查清单', words, program=first['ref'], when='report',
            exceptions='外院材料或原件模糊时先由医生核对', exclude='外院、模糊、看不清',
            approved=True, patient_title='复查材料怎么留存', patient_source='张医生的门诊清单（演练）',
            patient_body='请保留已提交的报告原件，复查时可以带上。已经收到的清晰材料无需重复上传。有新材料时请先告诉医生。')
    approve('measure', 'experience', '自测日记缺项核对',
            '只对照同一项目、同一单位的两次读数。保留未测原因与医生核实的依据。',
            '自测记录中有未测项目', '监测记录、居家监测、晨间自测、忘记测、怎么补、漏记、没测',
            program=second['ref'], when='missing', approved=True,
            patient_title='自测记录的填写说明', patient_source='张医生的记录说明（演练）',
            patient_body='请保留已有的记录。没有测量的那次写明原因就可以，不必补填一个估计值。')
    approve('style', 'preference', '先说已核实的内容', '先用一句话说明已收到的内容。再列待核对项，最后说明下一步。',
            '整理给患者的反馈')


def seed(path):
    """供独立浏览器和命令行共用，已有体验库或工作记录不参与。"""
    path = Path(path)
    qa_recovery.check_name(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('请使用新建的独立空库')
    with closing(connect(path)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if (workspace.schema_version(c) != workspace.SCHEMA_VERSION or
                scalar(c, "SELECT value FROM meta WHERE key='initial'") != 'empty' or
                any(scalar(c, f'SELECT 1 FROM {t} LIMIT 1') for t in
                    ('member', 'invite', 'knowledge_item', 'conversation', 'sessions', 'write_receipt'))):
            raise ValueError('只能在全新空白的 qa- 工作库中演练')
        doctor = Scope(c, DOCTOR)
        case, first = thoracic(doctor)
        monitoring, second = endocrine(doctor)
        materials(doctor, case, monitoring)
        result = []
        for user in (first, second):
            # 创建演练资料时的设备不能作为体验者的凭证。换绑仍需当面核对并由医生批准。
            care.binding_revoke(doctor, dict(member=user['member']))
            invite = care.invite_create(doctor, dict(kind='rebind', member=user['member'], hours=168))
            result.append(dict(eid=user['eid'], name=doctor.member(user['member'])['name'],
                               invitation=invite['id'], path=invite['link'], expires=invite['expires']))
        workspace.check_database(c)
        return result


def create(target):
    """先验证完整临时库，再原子创建文件，不覆盖任何已有目标。"""
    target = Path(target)
    qa_recovery.unused(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='qa-build-') as folder:
        temp = workspace.initialize(Path(folder) / 'qa-visit.sqlite3', 'empty')
        users = seed(temp)
        with closing(connect(temp)) as c:
            c.execute('PRAGMA journal_mode=DELETE')
            workspace.check_database(c)
        qa_recovery.unused(target)
        os.link(temp, target)
        return users


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', help='全新 qa- 工作库名，不含扩展名')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        users = create(workspace.working_path(args.name))
    except (Fault, ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.error('未生成体验库。请检查基础目录和资料库，并使用全新的 qa- 名称。')
    print('已创建虚构体验库，医生入口 /doctor 。设备更换仍需在工作台核验。')
    for user in users:
        print(user['name'], '个案 /doctor#case/' + str(user['eid']), '换绑', user['path'], '有效至', user['expires'])


if __name__ == '__main__':
    main()
