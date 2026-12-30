"""咨询中的并列问句、指代和资料主题。此处不取患者数据，也不推断医疗事实。"""
import re

import concepts
import records

PREPARATION = re.compile(
    '带(?:齐|些|点|上|的|哪些|哪几|什么|啥|原件|材料|资料|报告)|拿(?:些|点|什么|啥|哪些)|'
    '(?:复查|复诊|门诊|随访|去医院).{0,12}(?:清单|准备|备齐|备点|备些|携带|带着|[要需必]带)|'
    '(?:准备|备齐|携带).{0,9}(?:啥|什么|哪些|清单|报告|材料|资料)|'
    '(?:复查|复诊)(?:的)?(?:材料|资料).{0,8}(?:哪些|什么|清单|准备)|'
    '(?:还要|需要|是不是|要不要|需不需要|用不用|还用).{0,6}(?:[再重].{0,3}[交传发]|[交传发]一[遍次])')
MISS_HELP = re.compile('忘|漏|没测|没量|没做|未测|没带|没有量|补|怎么填|咋填|如何填|空着|估计数')
READINGS = re.compile('最近|上次|上[两二三四五\\d]+次|第.次|查[看下询一]|前天|昨天|哪天|多少|哪几|数值|填了|'
                      '以前|历史|记录|上回|读数|几次|看一?看|哪次')
NEXT = re.compile('(?:下[一]?[次回趟]|之后|下回|接下来|后面).{0,12}(?:联系|跟进|随[诊访]|哪天|几号|时间|日期|安排|计划|打电话|回电|来电)|'
                  '(?:啥时候|啥时|什么时候|哪天|几号).{0,8}(?:联系|跟进|随[诊访]|找我|打电话|回电|来电)|'
                  '随[访诊].{0,10}(哪天|几号|时间|日期|什么时候)|再随[诊访]')
KEEP = re.compile('留存|保管|保存|保留|留着|收好|留哪|留下|存放|暂存|先收着')
DELIVERED = re.compile('传成功|送达|查收|到您|到你|到没|到了|看到|收[到没]|收到|收了|收着|收下|传了|传上|传过|'
                       '送到|发过去|交上|交过|提交|交了|回执|有没收到|有没有收到|上传成功|传给|发给|发成功')
SHARED = re.compile('那份|那一份|那张|那个单子|上次那[份张]|上一份|这个报告|那一张')
DIRECT_ASK = re.compile('吗|嘛|呢|么|啥|哪|几|谁|咋|如何|有没有|要不要|能否|可否|是否|多少|怎么|正常|需要|没[有呀啊]*$')
HARD_BREAK = re.compile(r'([?？；;\n]+|[。！!]+|此外|另外|再请问|还想问|顺便问|再问一下|还有(?=.{3,}))')
SOFT_BREAK = re.compile('([，,、]|以及|和|与|(?<=[吗嘛呢])(?=下次|接下来|复查|医生|我上次|报告|上次))')
HINTS = {
    '材料准备': '复查材料 准备材料 要带什么',
    '缺测填写': '居家监测 漏测 没测 怎么补',
    '材料留存': '',
}


def classify(q):
    """先辨别读本人填报和询问填写方法，再决定是否需要独立说明。"""
    measure = concepts.MEASUREMENT.matches(q)
    if measure and READINGS.search(q) and not MISS_HELP.search(q):
        return '自测记录'
    if (measure or concepts.MISSED.matches(q)) and MISS_HELP.search(q) and not (
            re.search('漏了|没做|忘了做', q) and not measure and re.search('复查|随访|问卷|量表', q)):
        return '缺测填写'
    if records.EDITION.search(q) or records.PAST_FORM.search(q):
        return '历次任务'
    if records.OUTSTANDING.search(q) and not re.search('复查|报告|材料|资料', q):
        return '待交任务'
    if KEEP.search(q) and not records.REPLY.search(q) and not records.STATUS.search(q):
        return '材料留存'
    if PREPARATION.search(q) or concepts.REPEAT.matches(q):
        return '材料准备'
    if (NEXT.search(q) or concepts.PLAN.matches(q)) and not records.INSTRUCTIONS.search(q):
        return '随访安排'
    if records.APPOINTMENT.search(q):
        return '就诊预约'
    if records.REPLY.search(q.replace('回执', '')):
        return '公开回复'
    if ((DELIVERED.search(q) or records.STATUS.search(q)) and not records.INSTRUCTIONS.search(q)) or SHARED.search(q):
        return '收件状态'
    return ''


def boundary(left, separator, right):
    if not left or not right:
        return False
    # 标题里的标点、作答前提和限定词不能被分离。明确提问即使无法分类也要保留为独立项。
    if left.rfind('《') > left.rfind('》'):
        return False
    if records.RECEIPT.search(left) and records.MORE_RECEIPT.match(separator+right):
        return False
    # 问号后的补充也可能只是背景，例如“我已经交过了”。不能因此列出其他事项的回执。
    if (classify(left) in HINTS and not DIRECT_ASK.search(right)
            and re.search('已经|早就|之前|上次|交过了|传过了|提交过|还没交|尚未交|没有交', right)
            and not records.RECEIPT.search(right) and not NEXT.search(right)):
        return False
    if re.search('[?？；;\n]|此外|另外|还想问|再请问|顺便问|再问一下', separator):
        return True
    if left.endswith(('如果', '假如', '假设', '比如')) or re.search('^(?:若|如果|假如|假设)', left) and not DIRECT_ASK.search(left):
        return False
    a, b = classify(left), classify(right)
    if separator in ('和','与','以及','、'):
        # “报告和原件”是同一意图下的并列对象。“进度和回复”才是可分别核对的两件事。
        if not (a and b and a != b) and not left.endswith(('吗','嘛','呢','么')):
            return False
        if {a,b}=={'收件状态','公开回复'}:
            return True
    if not DIRECT_ASK.search(left) and a == '收件状态' and b == '材料准备':
        return False
    if a == '缺测填写' and not b and re.search('填|记录|写|补|记|空', right):
        return False
    if a and b and a != b and (DIRECT_ASK.search(left) or a not in ('收件状态', '缺测填写')):
        return True
    return bool(DIRECT_ASK.search(left) and DIRECT_ASK.search(right)
                and (a != b or separator in ('。', '还有') or left.endswith(('吗', '呢'))))


def split(q):
    sections = []
    # 外层只做自然问句分段，保留尚未表达完整的条件。内层再处理一句里的并列问题。
    for pattern in (HARD_BREAK, SOFT_BREAK):
        lines = sections or [q]
        sections = []
        for line in lines:
            pieces = pattern.split(line.strip())
            current = pieces[0]
            for delimiter, right in zip(pieces[1::2], pieces[2::2]):
                if boundary(current.strip(), delimiter, right.strip()):
                    if current.strip():
                        sections.append(current.strip())
                    current = right
                else:
                    current += delimiter + right
            if current.strip():
                sections.append(current.strip())
    return sections


def locate_report(q):
    """口语收件问题缺少报告二字时，只消歧有原件的一组回执。"""
    if (not records.REPORT.search(q) and not records.RECEIPT.search(q)
            and not re.search('转交|问卷|随访表|量表|自测|监测|任务|《', q)
            and re.search('资料|我传的|我发的|那[份张]|单子|材料', q)):
        q += ' 报告'
    if not records.RECEIPT.search(q) and not re.search('医生.{0,4}回|回复|答复|怎么说', q):
        q = q.replace('回执', '收到')
    return q


def reference_target(q, previous):
    """只复用本轮一个问题的指向。重新查询当下记录，不能把旧答复拼回材料。"""
    parts = split(previous)
    if len(parts) < 2:
        return previous
    if SHARED.search(q) or records.REPLY.search(q) or records.RECEIPT.search(q):
        target = [x for x in parts if classify(x) in ('收件状态', '公开回复', '历次任务')]
    elif concepts.OUTSIDE.matches(q) or concepts.UNCLEAR.matches(q):
        target = [x for x in parts if classify(x) == '材料准备']
    else:
        target = [x for x in parts if classify(x) == classify(q)]
    return target[0] if len(target) == 1 else ''


def prior_scope(q, parts):
    """同条消息中的回答要求可指向前一项的回执，但编号、日期和标题不能自行替换。"""
    if (not parts or classify(q) != '公开回复' or records.RECEIPT.search(q) or
            records.query_date(q) or records.REPORT.search(q) or re.search('《|转交', q)):
        return q
    anchors = [x for x in parts if classify(x) == '收件状态']
    if len(anchors) != 1:
        return q
    return locate_report(anchors[0]) + ' ' + q
