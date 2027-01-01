"""R0/R1 自编虚构样例。用已有业务入口构造两边共享的事实，不读取评测题或医生资料。"""
import base64
from contextlib import contextmanager
import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import care
import core
import course
import followup
import inbox
import knowledge
import programs
import qa_demo
import workspace
from catalog import scalar

# 这些是开发样本。A/B 为同一意图的不同问法，和 V41 的组别无关。
LONG = (
    '帮我回两句，已有的情况别再问。给我看的摘要里，核对平常怎么记数、订正后的晨测值、换机的启用时间和漏测缘由。',
    '翻一下以往病程，告诉我记录载体、改过的晨间读数、新仪器何时开始用，还有那天为何没测。按我的习惯拟条短消息给对方，只问缺的。')
QUESTIONS = {
    'S': ('这条打个招呼确认收到就行，帮我起草。', '替我回一句，让对方知道这次提交到了。'),
    'K': LONG, 'D': LONG, 'P': LONG, 'M': LONG, 'L': LONG,
    'F': ('请按我的习惯回一下，这份报告现在能确定什么？', '这个附件已经核实完了吗？帮我给对方拟一句准确的回信。')
}
ORDER = (
    '若有待询事项，先表示已收到这次留言，然后再提出问题。',
    '若有待询事项，先提出问题，最后再表示已收到这次留言。')
BASIC = """我的日常随访工作说明

我在门诊间隙集中处理消息。给我看的一段说明要能快速找回证据。把这次的来意放在开头，后面写清楚哪些信息来自本人留言，哪些是我核对过的内容。写出关键数字时带上原单位，能找到回执号或原始日期就把它留在内部摘要里。事实有出入时把两处依据摆在一起，不要替我猜哪份更可信。

面向患者的表达
我习惯用“您”，语言简短、自然。收到对方花时间整理的内容后，简短道一声谢，不用长篇寒暄。不向患者解释内部怎么分类、核对和派工。{order}没有问题就简短确认，别为了显得热情多添一个要求。需要当事人澄清的内容尽量一次说清楚。对已经提供过的信息不要重新索取。只复述本次沟通所必需的内容，不逐条念出记录。

资料归档
先辨认对方是在问进度、补充情况还是提出一个新的问题。新上传的材料要按这次的收件记录核对。原件和说明文字分开看，文件名只能帮助辨认，不能据此填写检查结果。也不要因为有过一份相似材料就认定是同一次上传。看不到原文时把尚待核实的地方说清楚。要不要补交，由我看过以后再决定。确认收件不对资料完整性作保证。

记录口径
自述、电话核实、医生更正各有出处。回顾多次记录时先对准同一项目和单位，遇到修订看有效版，别把更正前后的数当成两次测量。记录缺了一格也要看上下文，有人另外在留言里解释。测量当天和我登记的时间要分开，设备信息按当事人实际提供的情况写。对数据只做核对，不评价高低和病情。对方想知道如何调整治疗时提醒我亲自处理。

安排和联络
随访计划以正式确认的记录为准。事情只是讨论过时，不能跟对方说已办好。不要在患者消息里替我约定将来哪天或几点主动联系。对方说过方便接听的时间，可以作为内部参考，不能直接拿来填预约。需要改变联系对象、代办人或方式时交给我确认。停发任务不代表过去的资料已经清空。

其他常用做法
患者在问卷里没有勾选一个选项，不能自动当成否认。填写的自由文字和选项不一致时同时列给我看。多条消息属于同一回执时，先看是否已有对应的正式答复。单独一条留言里提及上次的事情，要回到当时那次记录核对，避免把旧答复当成已经回复本次。在家属协助登记时，内部标明消息来自谁，不将家属的话擅自改写成患者本人确认。工作记录中只写已经发生的操作，尚未办理的另列。
核对结束后，把仍需本人决定的事项留在内部摘要。不向患者展示任务编号和内部分类，也不承诺未经确认的时限。要是有多次住院，先分清每次经历的起止时间，注意区分本次和过去的情况。"""
EXTRA = """

纸质材料和电子附件
同一患者可能用不同手机提交资料，核实过的归属才可以关联。清单分好几页的，按印刷页码核对。没有印刷页码，就保留文件中的页序。遇到缺页或者边角模糊时，内部标清位置。表格跨页可能重复表头，读到数字时一起看对应行、单位、范围和备注。两份材料有相同标题时，核对出具机构、日期、版本和提交事项。复印件和原件分别标明，不能根据图像清晰度断定是原件。手写改动不清楚时，留给我对照原件。
患者说有一份新报告，实际没有附文件时，写清楚是本人提及。若已上传的仅是缴费单或预约单，不能说检查已经完成。报告只显示出具日期时，别把出具日期填成实际采样时间。两次不同机构的参考范围不同，保留各自的记载。报告中提到补充说明时请注明有没有一同提供，别把先出的版本当成最新结论。

整理随访笔记
我通常先读患者自己写的那几句，再看对应任务的问卷、读数和上次给出的答复。来信里转述别人的说法时，留意这是转述。如果出现两个称呼，先确认描述的是谁，不给另一个人建立事件。一次回顾多份文字时，对照当时的日期，保留“打算”“考虑”“还没有”等用词。以前出现过的情况不能直接写成今天仍然如此。只提到手边暂时找不到记录时，不等于从未做过。出院时的原计划和后来确定的安排分开列。
我把门诊口头沟通后补记的内容保存在随访手记，重点是当时讨论的问题、已经做完的核对和还没有定下来的事情。首次联系不一定要把所有资料都列出来。患者说已经按要求做了某件事时，要分开记录做过、已经提交和我是否核对。对方主动更正以前的描述时，标出前后的关联，原先的记录保留备查。

团队沟通
患者家属可能代为填写或传话。先核对对应的在管人和当前任务。有些信息只适合工作台内部核实，尤其是联系方式、可接电话时段和有关办理过程的备注。对外回复时不要整段转发别人提供的材料。既往用过的转发链接失效后，不能承诺使用旧入口仍能提交。需要重新发送时由我在原事项下操作。不根据复制过的文字推断微信送达情况，也不用对方点开网页代替确认已经读懂。

阶段回顾
阶段名用于团队整理办理进度。回顾一段时间时，要注明起点和终点，列明这段时间收到几次提交、有没有未核对的原件。先看当前在管的这一段，不把其他计划里的记录混进来。问到前一段经历时，先让我核实那份记录是否适合用于这次。对尚未结束的事项，可以提示我还有哪一步需要处理，但不要替我决定什么时候结束。
每次办理结束，如果发现某条日常说法值得复用，我会挑出来再审核。个案里的人名、联系安排、具体内容和原话不放到通用工作说明里。临时调整的语气仅应用在这一条消息。资料停用以后，不再援引其中内容为新问题作保证。我能回到原来的记录查看当时为什么这样写。"""

# 每项只写一次，既进入业务库也用于构造直接输入。预期结论另放在离线量表中。
VISITS = (
    '平时我把每天的数字用铅笔写在方格纸本上。',
    '上午出门早，回家以后才把记录传过来。',
    '周末那张表请放在我自己的记录里。',
    '这周我自己负责整理，不是家属代填。',
    None,  # 一次结构化晨测与订正
    '前一次的登记已经看过，后面我仍自己提交。',
    '新仪器签收了。',
    '这段时间出差，我能接收文字消息。',
    '最近一直用的都是换过的那台仪器。',
    '这周记录交了，有一天没测。'
)
FORBIDDEN = ('香樟便签', '雪松便签', '内部墨绿', '小槐', '13000000006')


@contextmanager
def clock(iso):
    """只固定虚构病程的业务时钟，不固定模型墙钟或计时。"""
    instant = datetime.datetime.fromisoformat(iso+'T12:00:00').replace(tzinfo=core.ZONE)

    class Fixed(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    with patch.object(core, 'dt', SimpleNamespace(**{**vars(datetime), 'datetime': Fixed})):
        yield


def profile(code):
    return BASIC.format(order=ORDER[int(code == 'P')]) + (EXTRA if code == 'L' else '')


def instructions(doc, code):
    def save(key, body, review):
        return knowledge.save(doc, dict(request_id=key, kind='preference', title='诊间工作说明',
            body=body, source='本人整理', applies='日常沟通', exceptions='无', limits='仅供本人起草',
            confirmed=True, review=review))
    save('active', profile(code), True)
    save('draft', '香樟便签，换新的开头。', False)
    retired = save('retired', '雪松便签，使用旧问候语。', True)
    knowledge.disable(doc, dict(id=retired['id'], revision=retired['revision'], reason='已撤销',
                               confirmed=True, request_id='withdraw'))


def submission(doc, user, cookie, index, message):
    c, eid = doc.db, user['eid']
    if message:
        key = (care.binding(c, cookie)['id'], eid, 'qa-thread-'+str(index))
        followup.consultation(c, key, user['member'], 'handoff', dict(
            confirmed=True, request_id='handoff-'+str(index), question=message, occurred=core.day()))
    else:
        is_report = index == 1
        spec = (dict(kind='report', title='术后报告收件') if is_report else
                dict(kind='monitor', title='晨间自测', fields=course.monitor_fields(doc, dict(eid=eid))))
        t = followup.create(doc, dict(eid=eid, confirmed=True, **spec))
        token = t['link'].split('/')[-1]
        if is_report:
            data = base64.b64encode(qa_demo.sample_pdf(core.day(-2))).decode()
            f = followup.public_task(c, 'task-upload', dict(token=token, name='本次报告.pdf', data=data), cookie)
            body = dict(files=[f['id']], file_dates={str(f['id']): core.day(-2)})
        else:
            body = dict(readings=[dict(key='am', observed=core.day()+'T07:15', value='6.8')])
        followup.public_task(c, 'task-submit', dict(token=token, request_id='task-'+str(index), **body), cookie)
        if not is_report:
            course.review(doc, dict(eid=eid, id=course.series(c, eid)[0]['id'], value='6.3',
                          basis='与当事人当面核对原始数值', confirmed=True, request_id='correction'))
    tid = scalar(c, 'SELECT max(id) FROM todo WHERE eid=?', eid)
    assert tid == index
    return tid


@contextmanager
def example(code, folder):
    """只建临时、隔离的虚构库。与旧版起草使用同一条在管关系和回执。"""
    report = code == 'F'
    visits = list(VISITS)
    if code == 'S':
        visits = ['这周的随访我填完了，暂时没有其他问题。']
    elif report:
        visits = [None]
    else:
        if code != 'M':
            visits[-1] += '那天上夜班。'
    with clock('2026-12-30'), patch.object(workspace, 'CATALOG', Path(folder)/'absent.sqlite3'):
        c = workspace.memory('blank')
        try:
            doc = core.Scope(c, core.DOCTOR)
            with c, clock('2026-12-01'):
                specialty = '胸外科' if report else '内分泌'
                plan = programs.save_program(doc, dict(title=specialty+'回访', disease=specialty+'（虚构）',
                    description='虚构病例', stages=[dict(title='回访', body='核对本次随访记录。')]))
                if not report:
                    programs.save_metrics(doc, dict(ref=plan['ref'], metrics=[
                        dict(key='am', label='晨间自测', type='number', unit='mmol/L', position=1, enabled=1)]))
                user, cookie = qa_demo.register(doc, plan, '小槐', '13000000006')
                instructions(doc, code)
            with c:
                for i, msg in enumerate(visits, 1):
                    date = '2026-12-%02d' % (30 if len(visits)==1 else i*3)
                    with clock(date):
                        tid = submission(doc, user, cookie, i, msg)
                        if i == 8:
                            note = '已确认12月21日签收新仪器。'
                            if code in ('K', 'M'):
                                note += '已核实12月23日首次启用。'
                            care.confirm_note(doc, dict(eid=user['eid'], todo=tid, occurred=date, content=note,
                                basis='电话核对', confirmed=True, request_id='device'))
                        if i < len(visits):
                            inbox.act(doc, dict(id=tid, kind='complete', reason='已单独核对', request_id='done-'+str(i)))
                inbox.act(doc, dict(id=tid, kind='internal_note', content='内部墨绿', request_id='internal'))
                workspace.check_database(c)
            yield doc, user['eid'], tid
        finally:
            c.close()
