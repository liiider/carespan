"""业务词典。只供匹配与解释，别名不替代本人事实或权限条件。"""
from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class Concept:
    name: str
    aliases: tuple
    relation: str
    excludes: str
    source: str

    def matches(self, q):
        return any(word in q for word in self.aliases)


OUTSIDE = Concept('外院', ('外院', '外地医院', '其他医院', '别处医院', '别的医院', '另一家医院',
                         '其他院', '外面的医院', '其它医院', '院外', '外部医院', '外院的', '别院', '别家医院',
                         '其他医疗机构', '外单位', '其他机构', '其他的医院', '别的地方做的',
                         '异地', '外地做的', '别家做的', '别处做的', '另一所医院'),
                  '资料与出具机构的关系', '不能假设所有未指明来源的都是外院', '阅读原文与本次提问')
MATERIAL = Concept('材料', ('材料', '资料', '要带', '带什么', '准备什么', '准备啥', '备齐', '备好'),
                   '复查与所需文件', '需要准备不代表已经提交', '医生确认的准备说明')
RECEIPT = Concept('收件', ('收件', '收到', '收到了', '回执', '交过', '送达', '已交', '传上去', '传过去'),
                  '本次入组的派发任务与回执', '不把收到当成医生已阅', '任务与提交记录')
REPEAT = Concept('重复上传', ('重复上传', '再交', '重交', '再传', '重传', '重新传', '补传', '重复提交'),
                 '一次提交与再次需要的材料', '不能从已收推断材料齐全', '收件原文与材料要求')
CONCEPTS = (OUTSIDE, MATERIAL, RECEIPT, REPEAT)


def normalized(q):
    return unicodedata.normalize('NFKC', q).casefold()


def expand(q):
    q = normalized(q)
    return ' '.join([q] + [x.name for x in CONCEPTS if x.name not in q and x.matches(q)])


# 同义词只影响已有获准规则的适用性，不授予一项新的可见权限。
UNCLEAR = Concept('模糊', ('模糊', '看不清', '不清楚', '不清晰', '拍糊', '字迹不清', '糊了', '辨认不出'),
                  '原件与可辨认性', '不能凭文件已收断言清晰', '问题中的原件状况')
MISSED = Concept('漏测', ('漏测','未测','没测','忘了测','忘测','忘记测','忘量','没有量','未量','漏记','没量','漏了',
                            '没带仪器','没带测量','没测量','没能测','没法测','没来得及测','忘记量','忘了量','没有测量','忘了做','估计数','没做'),
                 '自测任务与缺测记录', '不能把未测计作零或估值', '原始自测任务与批准说明')
MEASUREMENT = Concept('自测', ('监测','自测','测量','晨间','早上测','早晨测','量的','测的','读数','测了','测得'),
                      '原始填报与测量时间', '排除内部复核、AI 提取和其他入组', '本人提交的监测任务')
PLAN = Concept('随访安排', ('下次安排','随访计划','复查计划','下回安排','下次联系','再联系','再随访','再随诊',
                               '再跟进','下次随访','下一次随诊','哪天联系'),
               '在管入组与有效计划', '已取消或已发起不算待发起，计划不是预约', '本人随访安排')


def excluded(word, q):
    """只等价已知的完整例外词。对复杂和带否定的表达保留原词判定。"""
    if word in q:
        return True
    for aliases in (OUTSIDE.aliases,
                    UNCLEAR.aliases, MISSED.aliases):
        if word in aliases and any(x in q for x in aliases):
            return True
    return False


REVIEW_DUE = Concept('到期复查核对', ('到期未复查', '到期还没复查', '复查到期', '逾期未复查', '复查逾期',
                                '过期未复查', '过了复查日期', '应复查未复查'),
                     '在管且到期的复查安排，沿其派发任务逐一核对报告原件与确认记录',
                     '不含已取消、已结案、其他任务的材料。缺证据不能认定患者未复查',
                     '随访安排、任务、转发标记、同一回执的联系登记、原件与医生确认')

# 标记负责查询的服务端实现，供检查业务口径。模型没有选择函数或访问数据库的权限。
QUERIES = ((PLAN, 'inbox.plans'), (RECEIPT, 'inbox.public_progress'),
           (MEASUREMENT, 'records.patient_readings'), (MISSED, 'knowledge.facts'),
           (MATERIAL, 'knowledge.select'), (UNCLEAR, 'knowledge.match_reason'),
           (OUTSIDE, 'knowledge.match_reason'), (REPEAT, 'knowledge.select'),
           (REVIEW_DUE, 'workload.review_due'))
