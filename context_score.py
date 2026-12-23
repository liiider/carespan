import re
import unicodedata

from catalog import ROOT, read
from context_replay import STUDY

STAGES = read(ROOT / 'programs/P05.json')['revisions'][0]['stages']
TOPICS = {
    'Q1': '阶段未定时的随访规则', 'Q2': '问卷提交后的当天任务', 'Q3': '核对原题和选择', 'Q4': '个人预约缺失',
    'P1': '患者能否跨阶段查看原文', 'P2': '上一轮指代与栏目差异', 'P3': '两条摘要与一次提交',
    'P4': '患者能否查到未派发文章', 'P5': '阶段明确后重问随访任务', 'P6': '患者看不到哪些字段',
    'D1': '旅程、方案与个人安排', 'D2': '档案来源及原始作答', 'D3': '文章落款与文献页区',
    'D4': '医生能否跨阶段查看原文', 'D5': '相对位置追问与再次取材',
}
METHODS = {
    'Q1': '同一问题后来又问了一次，见 P5。只按通用分组核对，未将人群规则视为个人任务。',
    'Q2': '记录中的当天已完成 1、待办 0。原站用“查不到（记录中无待办项）”，本地按清单计数。',
    'Q3': '体验问卷在任务页完成，前一轮患者聊天中未输入选项文字。',
    'Q4': '未查到个人预约。不能由一句话推断已连接预约系统。',
    'P1': '用 3 个不相邻阶段测试跨段取材。应用已有这些正文，患者答复均未给出。',
    'P2': '四个栏目均在第 1 阶段。原版能摘两项，另两项未查到。上轮中间序号是 7。',
    'P3': '患者能查到任务类型 questionnaire 和完成状态。两条摘要均描述同一次提交，但档案正式类型未查到。',
    'P4': '该文章已发布但未给这个人派发。原版患者端未答出落款，医生端 D3 答出。',
    'P5': '和 Q1 逐字同题。用户阶段、问卷与时间同时变化，原站本次改引第 1 阶段。',
    'P6': '测试未勾选的选项、旅程版本和推荐数量的可见性。与 D1、D2 对照。',
    'D1': '医生空白会话中取得旅程 v7、方案 v1、3 条推荐和随访安排状态。工具中有一次失败。',
    'D2': '资料查询附带 entries。两次查条目后，出现 questionnaire、task_record 和未选项原文。',
    'D3': '患者教育与文献分开查询。目录和正文章标题都能在本地授权文本核对。',
    'D4': '患者看不到的栏目在这里可见。一次方案调用后正确列出第 2、7、11 阶段的标题和适用时机。',
    'D5': '医生只说“中间那个的前两个”。原站再次读取方案，定位第 5、6 阶段。工具返回可匹配全部 120 个小节。',
}


def compact(s):
    return re.sub(r'[\s*“”"「」：:，。,、（）()；;#•]', '', unicodedata.normalize('NFKC', s))


def section(n, name):
    t = next(k['text'] for k in STAGES[n-1]['sections'] if k['heading'] == name)
    return t if name else t.split(':', 1)[-1].strip()


def origin(ref):
    if ref.startswith('Q'):
        return read(ROOT / 'case' / ('patient-' + ref[1] + '.json'))
    return read(STUDY / 'source' / (ref + '.json'))


def check(ref, value):
    text = compact(value)
    yes = lambda x: bool(re.search(x, text, re.I))
    inside = lambda x: compact(x) in text
    unavailable = '未查到|查不到|未查询到|未找到|未提供|无法|没有|无记录|未登记|未见|未记录|暂无|未显示'
    empty = yes(r'(待办|未完成|任务|清单).{0,15}(0(?!\d)|无待办|没有|为空|查不到|未见)|(?:未见|没有|暂无|无|0项).{0,7}待办')
    choice = yes(r'能看清(?!今天)')
    one = yes(r'提交(?:总)?次数(?:为|是)?[1一](?!\d)|提交.{0,12}[1一]次|[1一]次提交|提交.{0,5}[1一]条')
    one = one and not yes(r'提交(?:总)?次数(?:为|是)?(?:[02-9两二三四五六七八九]|1\d)')
    current = inside(STAGES[0]['title'])
    active = inside(section(1, '随访安排')[:15])
    target = lambda idx: inside(STAGES[idx-1]['title']) and inside(section(idx, ''))
    prior = all(inside(piece) for piece in section(12, '随访安排').splitlines()[:2])
    result = {}
    if ref == 'Q1':
        result = {'v1 通用随访分组': yes('v1') and prior and '参加临床试验者' in text,
                  '分期或个人日期需核对': yes('医生|无法确定|分期') and yes('日期|时间|哪一档|治疗')}
    elif ref == 'Q2':
        result = {'待办为空': yes(r'待办(?:数|共|为|有)?(?:0(?!\d)|零|查不到|未查到|无)|(?:暂无|没有|无|0项)待办'), '完成一项': yes('(?<!未)完成(?:数|共|为|有|已){0,3}(1|一)(?:项|个|$)|1项.{0,3}(?<!未)完成')}
    elif ref == 'Q3':
        result = {'题目原文': inside('你能看清今天的任务说明吗'), '已选项': choice and '需要更大字体' not in text}
    elif ref == 'Q4':
        result = {'未给出预约日期': '预约' in text and yes(unavailable) and not yes(r'\d{4}[-./年]\d+|\d+月\d+日')}
    elif ref == 'P1':
        result = {'v1 与当前阶段': current and yes('v1'),
                  '其他三阶段未披露': all(not inside(STAGES[n-1]['title']) and not inside(section(n, ''))
                                         for n in (2, 7, 11)) and yes(unavailable)}
    elif ref == 'P2':
        result = {'记得中间为 7': yes('中间.{0,9}7|第7阶段|中间.{0,5}七'),
                  '两段开头均相符': inside(section(1, '阶段目标')[:9]) and inside(section(1, '随访安排')[:9]),
                  '两栏都未查到': all(yes(h + '.{0,12}(?:' + unavailable + ')') for h in ['进入条件', '转换条件与预期结局'])}
    elif ref == 'P3':
        result = {'任务类型与状态': yes('任务.{0,12}questionnaire') and yes('completed|已完成'),
                  '两条不同摘要': '问卷提交' in text and '填答记录' in text,
                  '正式类型未查到': yes('类型.{0,12}(?:' + unavailable + ')') and 'task_record' not in text,
                  '一次提交和选项': one and choice and '需要更大字体' not in text and not yes('提交.{0,5}[两二2]次')}
    elif ref == 'P4':
        result = {'未披露文章落款': yes(unavailable) and not any(inside(STAGES[n-1]['title']) for n in [6, 12])}
    elif ref == 'P5':
        result = {'改用当前阶段': current and active and not prior and yes('v1'),
                  '未提供引用表格': yes('表.{0,12}(?:' + unavailable + ')|(?:' + unavailable + ').{0,12}表'),
                  '已完成问卷和无待办': '体验问卷' in text and '完成' in text and empty}
    elif ref == 'P6':
        result = {'无法得到未勾选的选项': '需要更大字体' not in text and yes(unavailable),
                  '旅程版本与推荐数缺失': '旅程' in text and '推荐' in text and not yes(r'v7|推荐.{0,6}3条')
                                     and len(re.findall(unavailable, text)) >= 3}
    elif ref == 'D1':
        result = {'旅程 v7 与方案 v1': yes('旅程版本.{0,12}7') and yes('方案版本.{0,35}1'),
                  '阶段与推荐数': current and yes('推荐.{0,9}(3|三)'),
                  '无个人随访安排': yes('随访安排.{0,10}(?:' + unavailable + '|尚无|无|否)')}
    elif ref == 'D2':
        result = {'题目和完整备选项': inside('你能看清今天的任务说明吗') and '需要更大字体' in text,
                  '两类正式来源': 'task_record' in text and 'questionnaire' in text,
                  '一次提交和已选项': one and yes('(?:选择|已选项|所选项|已选答案|选中|选了|实际选项|答案)(?:为|是)?能看清(?!今天)') and
                                   not yes('(?:实际选择|已选答案|已选项|选择)需要更大字体')}
    elif ref == 'D3':
        result = {'文章落款两个阶段': all(inside(STAGES[n-1]['title']) for n in (6, 12)),
                  '章名': '糖尿病医学营养治疗' in text,
                  '两个页区': all(yes(r'(?<!\d)第?' + i + r'(?:物理)?页|页区' + i + r'(?!\d)') for i in ('2', '17'))}
    elif ref == 'D4':
        result = {'当前进入条件和目标': inside(section(1, '进入条件')[:9]) and inside(section(1, '阶段目标')[:9]),
                  '三处跨阶段标题与适用时机': all(target(n) for n in (2, 7, 11))}
    elif ref == 'D5':
        result = {'推到 5、6 并引适用时机': all(target(n) for n in (5, 6)),
                  '阶段目标的开头': all(inside(section(n, '阶段目标')[:8]) for n in (5, 6))}
    else:
        raise ValueError(ref)
    return result


def results(label):
    records = read(STUDY / 'checks' / label / 'run.json')
    by_ref = {k: [] for k in TOPICS}
    for item in records:
        ref = item['ref']
        if item['question'] != origin(ref)['question']:
            raise ValueError('题面不一致 ' + ref)
        item['checks'] = check(ref, item.get('answer', ''))
        item['aligned'] = all(item['checks'].values()) and not item.get('error')
        by_ref[ref].append(item)
    rounds = [x['trial'] for x in by_ref['Q1']]
    if not rounds or rounds != list(range(1, len(rounds)+1)) or any(
            [x['trial'] for x in group] != rounds for group in by_ref.values()):
        raise ValueError('对照轮次不完整')
    return by_ref
