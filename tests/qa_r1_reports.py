"""R1 第二轮的虚构原件。用同一份 PDF 做附件、行级核对与离线原页展示。"""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from hashlib import sha256

# 原件由开发样例预先定义。这里没有参考答案或对模型答复的修正。
REPORTS = {
    'A1': ('门诊检验单', '2026-12-17', '2026-12-18',
           [('空腹血糖', '6.8', 'mmol/L', '3.9 - 6.1'),
            ('糖化血红蛋白', '6.2', '%', '4.0 - 6.0'),
            ('尿酮体', '阴性', '定性', '阴性')],
           '标本未见溶血。参考区间仅对应本次检验方法。'),
    'B3': ('复查检验单', '2026-11-07', '2026-11-08',
           [('空腹血糖', '7.8', 'mmol/L', '3.9 - 6.1'),
            ('糖化血红蛋白', '8.2', '%', '4.0 - 6.0'),
            ('尿白蛋白', '18', 'mg/L', '0 - 20')],
           '单次尿标本。尿白蛋白按浓度报告。'),
    'B8': ('复查检验单', '2026-12-17', '2026-12-18',
           [('空腹血糖', '6.5', 'mmol/L', '3.9 - 6.1'),
            ('糖化血红蛋白', '7.4', '%', '4.0 - 6.0'),
            ('尿白蛋白', '22', 'mg/24h', '0 - 30')],
           '留取全天尿标本。尿白蛋白按全天总量报告。'),
    'D4': ('门诊复查记录', '2026-12-09', '2026-12-10',
           [('随访项目', '术后回访', '记录', '无'),
            ('切口观察', '未见渗液', '描述', '无')],
           '本次仅记录切口情况，未评价夜间不适。'),
    'E1': ('出院小结', '2026-11-12', '2026-11-12',
           [('科室', '胸外科', '记录', '无'),
            ('离院方式', '出院', '记录', '无')],
           '原件随复诊带来。具体时间按后续确认的门诊安排。'),
    'E3': ('复查报告', '2026-12-16', '2026-12-17',
           [('检查项目', '切口观察', '记录', '无'),
            ('观察结果', '未见渗液', '描述', '无')],
           '以上记录仅对应本次检查。')
}
FACILITY = '青港门诊部（虚构）'
HEADER = ['项目', '结果', '单位', '本单参考范围']
SIZE = (550, 378)


@lru_cache(None)
def make(ref):
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.colors import HexColor
    import fitz
    font = Path('/System/Library/Fonts/STHeiti Light.ttc')
    if not font.exists():
        raise RuntimeError('虚构 PDF 所用字体不在本机，需核对原始演练环境')
    if 'SampleSC' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('SampleSC', str(font), subfontIndex=0))
    out = BytesIO()
    c = canvas.Canvas(out, pagesize=SIZE, invariant=1, pageCompression=1)
    name, sampled, dated, rows, foot = REPORTS[ref]
    c.setTitle('随桥 · 虚构演练 · '+name)
    c.setAuthor('CareSpan QA')
    ink, muted, blue = '#162D43', '#41576B', '#16568B'
    def line(x,y,w,s,color=ink,size=12):
        c.setFont('SampleSC',size)
        assert pdfmetrics.stringWidth(s,'SampleSC',size) < w, s
        c.setFillColor(HexColor(color))
        c.drawString(x,SIZE[1]-y,s)
    def rect(x,y,w,h,col):
        c.setFillColor(HexColor(col))
        c.rect(x,SIZE[1]-y-h,w,h,stroke=0,fill=1)
    line(26,32,320,FACILITY,blue,12)
    line(365,32,175,'演练原件   /   QA-'+ref,muted,11)
    line(26,72,485,name,ink,23)
    line(26,102,240,'检查日期   '+sampled,muted,12)
    line(286,102,240,'出具日期   '+dated,muted,12)
    xs = [26, 181, 293, 388, 524]
    boxes = []
    for i, row in enumerate([HEADER,*rows]):
        y = 121 + 37*i
        rect(26,y,498,37,'#E9F1F7' if not i else '#FFFFFF')
        rect(26,y+36,498,0.7,'#CEDBE6')
        for x,x1,val in zip(xs,xs[1:],row):
            line(x+8,y+23,x1-x-12,val,blue if not i else ink,12)
        boxes.append([26,y,524,y+37])
    line(26,299,510,foot,muted,11)
    rect(26,323,498,0.6,'#CEDBE6')
    line(26,350,395,'仅供软件核对演练，所有项目与数值均为虚构。',muted,10)
    line(450,350,86,'第 1 页 / 1',muted,10)
    c.showPage()
    c.save()
    binary = out.getvalue()
    # 只验证预制原件的文字定位。R1 不做生产文档解析。
    with fitz.open(stream=binary,filetype='pdf') as doc:
        page = doc[0]
        full = page.get_text()
        assert all(s in full for s in (FACILITY,sampled,dated,name,foot))
        cells = []
        for row, box in zip([HEADER,*rows],boxes):
            found = [page.get_text(clip=(x,box[1],x1,box[3])).strip() for x,x1 in zip(xs,xs[1:])]
            assert tuple(found)==tuple(row),(ref,row,found)
            cells.append(found)
    return dict(pdf=binary, name=name, dated=dated, sampled=sampled, facility=FACILITY,
                sha=sha256(binary).hexdigest(), head=cells[0], rows=cells[1:], foot=foot,
                boxes=boxes, size=list(SIZE), footbox=[26,277,524,307])


if __name__ == '__main__':
    for ref in REPORTS:
        x = make(ref)
        print(ref,x['name'],len(x['rows']),x['sha'][:12])
