"""增量目录的候选段落和差异。只提取可回到原文的内容，未经确认的段落不作经验。"""
import hashlib
import re
import unicodedata

import concepts
import files

VERSION = re.compile(r'(?:[\s·_-]+(?:v\d+(?:\.\d+)*|第[一二三四五六七八九十\d]+版|新版|修订版))+$', re.I)
SPACE = re.compile(r'[\s#*，,。；;！？!?「」“”]+')
POLARITY = re.compile('不需要|不必|无需|不用|无须|不得|不能|不可以|不可|禁止|严禁|免于|不建议|不再|需要|应当|'
                      '必须|可以|建议|应|要|须|需|不|无|未')
NEGATIVE = re.compile('不|无|禁止|严禁|免于|未')
NUMERIC = re.compile(r'[+\-−]?\d+(?:\.\d+)?(?:[~–-]\d+(?:\.\d+)?)?(?:%|[a-z]+(?:/[a-z]+)?)?', re.I)
KEY = re.compile('(?:复查|复诊|收件|原件|留存|材料|回执|清单|报告|自测|补交|随访|填报|上传|签收|测量|监测|'
                 '血糖|血压|日期|记录|附件|核对|填写|反馈|复核|登记|漏测|缺测|重传|补传|盖章|交接)')
LIMIT = 1200


def canonical(value):
    return SPACE.sub('', unicodedata.normalize('NFKC', value).casefold())


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def sections(pages, title):
    """保留标题路径、段落号和页区。整表同一条，长段只做导航，不截半段建议采纳。"""
    for block in files.sections(pages):
        path = block['path'].split(' / ') if block['path'] else []
        heading = path[-1] if path else title
        if len(path) > 1 and (len(heading) < 3 or heading in ('一般要求', '例外情况', '注意事项', '适用范围')):
            heading = path[-2] + ' · ' + heading
        topic = VERSION.sub('', heading.strip())[:160] or title[:160]
        paragraph = block['paragraph']
        for part in re.split(r'\n(?:[ \t]*\n)+', block['body']):
            lines = part.strip().splitlines()
            if lines and files.HEADING.match(lines[0]):
                lines.pop(0)
            body = '\n'.join(lines).strip()
            if not body or not canonical(body):
                paragraph += 1
                continue
            yield dict(title=topic, key=canonical(topic) or digest(body), page=block['page'],
                       section=block['id'], path=block['path'], paragraph=paragraph,
                       hash=digest(body), body=body)
            paragraph += 1


def describe(body):
    """用完整段落判定含义变化的风险，单位和否定词不能被去重吞掉。"""
    normalized = canonical(body)
    terms = POLARITY.findall(normalized)
    numbers = tuple(NUMERIC.findall(normalized))
    negative = sum(bool(NEGATIVE.search(x)) for x in terms)
    stem = POLARITY.sub('', NUMERIC.sub('#', normalized))
    pairs = {stem[i:i+2] for i in range(len(stem)-1)} or {stem}
    return stem, pairs, negative, numbers


def compare(features, candidates):
    stem, words, negatives, numbers = features
    best = None
    for old in candidates:
        other, pairs, previous, units = old['features']
        overlap = 2 * len(words & pairs) / (len(words) + len(pairs))
        if stem != other and (len(words & pairs) < 3 or overlap < 0.58):
            continue
        # “冲突”只表示须人工核对，不自动判定哪一版正确。
        risk = negatives != previous or units != numbers
        rank = (risk, overlap, old['id'])
        if best is None or rank > best[0]:
            best = rank, old
    if best is None:
        return '新增', None
    return ('冲突' if best[0][0] else '修订'), best[1]


def terms(title, body):
    """用标题和原文中的业务词预填候选，医生可改；不从某位患者的提问构造通用词。"""
    words = [title[:50], *re.findall(r'[A-Za-z][A-Za-z0-9-]{2,24}', body)]
    terms = list(dict.fromkeys(KEY.findall(body + title)))
    # 先放区分度高的名词与词组，避免仅凭“确认、医生、需要”命中其他事项。
    words.extend(x for x in re.split(r'[、，。？！；,;:：\s/（）()]+', title) if 2 <= len(x) <= 20)
    if any(x in body + title for x in ('材料', '原件', '报告', '回单', '资料', '清单')):
        words.extend(['复查材料', '准备材料', '要带哪些', '带什么', '重复上传'])
    if concepts.MEASUREMENT.matches(body) or concepts.MISSED.matches(body):
        words.extend(['监测记录', '居家监测', '自测'])
    words.extend(x for x in terms if x not in ('核对', '日期', '记录', '登记', '随访', '复核'))
    return '、'.join(list(dict.fromkeys(x for x in words if len(canonical(x)) >= 2))[:10]) or '随访核对'


def suggest(title, body):
    """例外仅从明确的限制语提取，无法确定时保留原文请医生核对。"""
    sentences = re.split(r'(?<=[。；！!\n])', body)
    exception = next((x.strip() for x in sentences if re.search('除外|例外|不适用|另行|除非|但若|仅限|如遇', x)), '')
    exclusions = []
    if exception:
        exclusions = [c.name for c in (concepts.OUTSIDE, concepts.UNCLEAR, concepts.MISSED) if c.matches(exception)]
    return dict(title=title[:180], body=body, kind='experience',
                applies='核对' + title[:100] + '时', limits='仅用于医生核对，个别安排另查本人记录',
                exceptions=exception or '无', keywords=terms(title, body), exclude='、'.join(exclusions))
