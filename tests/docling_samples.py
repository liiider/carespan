"""在独立解析环境动态生成自编资料。包含中文、否定词、表头、单位、跨页例外和不可识别图像。"""
import io
from pathlib import Path
import sys
import zlib


def make_pdf(mode='normal', page_lines=None):
    objects = []

    def add(value):
        objects.append(value if isinstance(value, bytes) else value.encode('ascii'))
        return len(objects)

    def stream(value, attrs=''):
        return add(f'<< {attrs} /Length {len(value)} >>\nstream\n'.encode() + value + b'\nendstream')

    catalog = add('<< /Type /Catalog /Pages 2 0 R >>')
    add('')
    font = add('<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H '
               '/DescendantFonts [4 0 R] >>')
    add('<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light '
        '/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> >>')
    pages = []
    for lines in page_lines or [
        [(57, 765, 22, '资料清点规则'), (58, 710, 15, '已交清晰材料无需重复上传。'),
         (58, 673, 15, '示例仅用于核对版式。'), (64, 595, 14, '项目'), (224, 595, 14, '数值'),
         (385, 595, 14, '单位'), (64, 546, 14, '虚构读数'), (224, 546, 14, '6.2'),
         (385, 546, 14, 'mmol/L'), (57, 455, 14, '脚注：请另核对次页限制。')],
        [(57, 765, 22, '材料例外'), (58, 710, 15, '外院材料必须先核对页码，不能推定完整。')],
    ]:
        commands = []
        extra = ''
        if mode == 'scan':
            im = stream(zlib.compress(bytes([200, 40, 122, 180])*4096),
                        '/Type /XObject /Subtype /Image /Width 128 /Height 128 '
                        '/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode')
            extra = f'/XObject << /Scan {im} 0 R >>'
            commands.append('q 450 0 0 620 50 160 cm /Scan Do Q')
        elif not pages or mode != 'blank':
            commands.extend(f'BT /F1 {size} Tf {x} {y} Td <{line.encode("utf-16-be").hex()}> Tj ET'
                            for x, y, size, line in lines)
            if not pages and page_lines is None:
                commands.extend(f'{x} 530 m {x} 630 l S' for x in (55, 215, 375, 535))
                commands.extend(f'55 {y} m 535 {y} l S' for y in (530, 580, 630))
        content = stream('\n'.join(commands).encode())
        pages.append(add(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] '
                         f'/Resources << /Font << /F1 {font} 0 R >> {extra} >> /Contents {content} 0 R >>'))
    objects[1] = ('<< /Type /Pages /Kids ['+' '.join(f'{p} 0 R' for p in pages)+f'] /Count {len(pages)} >>').encode()
    data = b'%PDF-1.4\n'
    index = '0000000000 65535 f \n'
    for n, obj in enumerate(objects, 1):
        index += f'{len(data):010} 00000 n \n'
        data += f'{n} 0 obj\n'.encode() + obj + b'\nendobj\n'
    return data + (f'xref\n0 {len(objects)+1}\n{index}trailer\n<< /Size {len(objects)+1} '
                   f'/Root {catalog} 0 R >>\nstartxref\n{len(data)}\n%%EOF\n').encode()


def office(ext):
    table = [['项目', '数值', '单位'], ['虚构读数', '6.2', 'mmol/L']]
    rule = '已交清晰材料无需重复上传。'
    exception = '外院材料必须先核对页码，不能推定完整。'
    footnote = '脚注：请另核对次页限制。'
    out = io.BytesIO()
    if ext == 'docx':
        from docx import Document
        doc = Document()
        doc.add_heading('资料清点规则', 1)
        doc.add_paragraph(rule)
        grid = doc.add_table(2, 3)
        doc.add_paragraph(footnote)
        doc.add_page_break()
        doc.add_heading('材料例外', 1)
        doc.add_paragraph(exception)
    else:
        from pptx import Presentation
        from pptx.util import Inches
        doc = Presentation()
        def slide(title, body):
            page = doc.slides.add_slide(doc.slide_layouts[5])
            page.shapes.title.text = title
            page.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(1)).text = body
            return page
        page = slide('资料清点规则', rule)
        grid = page.shapes.add_table(2, 3, Inches(1), Inches(3), Inches(8), Inches(1.5)).table
        page.shapes.add_textbox(Inches(1), Inches(5), Inches(8), Inches(1)).text = footnote
        slide('材料例外', exception)
    for i, cells in enumerate(table):
        for k, cell in enumerate(cells):
            grid.cell(i, k).text = cell
    doc.save(out)
    return out.getvalue()


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    for kind in ('normal', 'blank', 'scan'):
        (folder / (kind+'.pdf')).write_bytes(make_pdf(kind))
    for ext in ('docx', 'pptx'):
        (folder / ('sample.' + ext)).write_bytes(office(ext))
