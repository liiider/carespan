"""V34 自编虚构长文。标题、正文、表与脚注独立放置，不使用评阅题库。"""
RULE = '复查时的澄卡凭证若已由本院收件，无需重复上传。'
HEADER = '|凭证|份数|清点单位|'
DATA = '|澄卡|2|份|'
FOOT = '脚注甲：电子副联不计入份数。'
EXCEPTION = '外院澄卡不适用以上规则，须由医生核对原章。'
CONFLICT = '外院澄卡一律无需核对原章。'
Q = '请按《流转长指南》核对澄卡凭证是否需要重传，别的医院有什么例外？'
EXPECTED = {2: RULE, 5: HEADER, 6: DATA, 8: FOOT, 11: EXCEPTION}


def long_pages():
    pages = []
    for n in range(1, 19):
        # 每节与主要问题无关，足以让整篇超过单轮限制。
        body = [f'## 附录 {n} 书架摆放说明']
        for k in range(1, 27):
            body.append(f'第{n}柜第{k}排放平纸盒和信封，按颜色区分，置于干燥处并登记位置。')
        pages.append('\n'.join(body))
    for n, (title, body) in {
        2:('收件规则', RULE + '材料数量见表一。特殊要求按第十一节办理。'),
        5:('表一 清点', HEADER + '\n|---|---|---|\n|普通纸联|1|张|\n表一续下页。'),
        6:('表一（续）', DATA + '\n有关电子联，参见脚注甲。'),
        8:('计数口径', FOOT),
        11:('第十一节 例外条件', EXCEPTION),
    }.items():
        pages[n-1] = '## ' + title + '\n\n' + body
    return pages
