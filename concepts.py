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
                         '其他医疗机构', '外单位', '其他机构', '其他的医院', '别的地方做的'),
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
