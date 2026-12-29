"""单任务 Docling 进程。标准输入只接收当前原件，不接收工作库、客户端路径、网址和模型凭证。"""
from contextlib import closing
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import resource
import sys
import zipfile

LIMIT = 20 * 1024 * 1024
EXPANDED = 96 * 1024 * 1024
ENGINE = 'Docling ' + version('docling-slim')


class Invalid(Exception):
    """用户可见的固定错误，不包含文档、运行路径或解析器堆栈。"""


def restrict(event, args):
    if event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo', 'socket.sendto',
                 'socket.gethostbyname', 'socket.gethostbyaddr'):
        raise PermissionError('offline')


def check_office(data, ext):
    from defusedxml.ElementTree import fromstring
    main = 'word/document.xml' if ext == 'docx' else 'ppt/presentation.xml'
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            names = z.namelist()
            if main not in names or '[Content_Types].xml' not in names or len(set(names)) != len(names):
                raise Invalid('Office 文件与扩展名不符或内容不完整。')
            if len(names) > 4096 or sum(x.file_size for x in z.infolist()) > EXPANDED:
                raise Invalid('压缩内容过大，请按章节拆分后重试。')
            for item in z.infolist():
                name = item.filename
                if (item.flag_bits & 1 or item.file_size > LIMIT or name.startswith(('/', '\\'))
                        or '\\' in name or '..' in PurePosixPath(name).parts
                        or name.casefold().endswith(('vbaproject.bin', '.exe', '.dll'))):
                    raise Invalid('不支持加密、宏、无效路径或过大的单个部件。')
                if name.endswith(('.rels', '.xml')):
                    content = z.read(item)
                    if re.search(br'<!\s*(?:DOCTYPE|ENTITY)', content, re.I):
                        raise Invalid('不支持外部实体，请使用纯文本文件。')
                    if name.endswith('.rels'):
                        for rel in fromstring(content, forbid_dtd=True):
                            target = rel.get('Target', '').strip()
                            if (rel.get('TargetMode', '').lower() == 'external' or
                                    re.match(r'^(?:[a-zA-Z][\w+.-]*:|//|\\)', target)):
                                raise Invalid('文档引用了外部资源，请移除外链后重新上传。')
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError) as exc:
        raise Invalid('Office 文件损坏，请检查原件。') from exc


def pdf_text(data):
    import pypdfium2 as pdf
    try:
        with pdf.PdfDocument(data) as doc:
            if len(doc) > 800:
                raise Invalid('文档超过 800 页，请分册导入。')
            if pdf.raw.FPDF_GetSecurityHandlerRevision(doc) >= 0 and not pdf.raw.FPDF_GetDocPermissions(doc) & 16:
                raise Invalid('原件限制复制，未提取内容。')
            pages = []
            for page in doc:
                with closing(page), closing(page.get_textpage()) as layer:
                    pages.append(layer.get_text_bounded().strip())
            return pages
    except pdf.PdfiumError as exc:
        raise Invalid('无法打开 PDF，请检查是否损坏或加密。') from exc


def convert(data, ext, models):
    if ext in ('docx', 'pptx'):
        check_office(data, ext)
    elif ext != 'pdf' or not data.startswith(b'%PDF-'):
        raise Invalid('文件格式不匹配。')
    source_pages = pdf_text(data) if ext == 'pdf' else []
    if source_pages and not any(source_pages):
        raise Invalid('第 1 至 ' + str(len(source_pages)) + ' 页未取得文本层，可能是扫描件，请人工补录。')
    from docling.datamodel.base_models import InputFormat, DocumentStream, ConversionStatus
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.datamodel.accelerator_options import AcceleratorOptions, AcceleratorDevice
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import ContentLayer
    fmt = {'docx': InputFormat.DOCX, 'pptx': InputFormat.PPTX, 'pdf': InputFormat.PDF}[ext]
    options = {}
    if fmt == InputFormat.PDF:
        if not models.is_dir():
            raise Invalid('尚未预置 PDF 版面和表格模型。请检查本机解析服务。')
        pdf = PdfPipelineOptions(artifacts_path=models, do_ocr=False, do_table_structure=True,
                                 enable_remote_services=False, allow_external_plugins=False,
                                 document_timeout=110, accelerator_options=AcceleratorOptions(
                                     num_threads=2, device=AcceleratorDevice.CPU))
        options[fmt] = PdfFormatOption(pipeline_options=pdf)
    converter = DocumentConverter(allowed_formats=[fmt], format_options=options)
    result = converter.convert(DocumentStream(name='source.'+ext, stream=BytesIO(data)),
                               max_num_pages=800, max_file_size=LIMIT, max_zip_member_size=LIMIT,
                               max_zip_expanded_size=EXPANDED, max_zip_member_count=4096,
                               raises_on_error=False)
    if result.status not in (ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS):
        raise Invalid('未取得可靠正文。请检查格式、离线模型或手动补录。')
    doc = result.document
    count = len(source_pages) or (max(doc.pages, default=1) if ext == 'pptx' else 1)
    if not 0 < count <= 800:
        raise Invalid('页数超出范围。')
    pages, uncertain = [], set()
    for n in range(1, count+1):
        md = doc.export_to_markdown(page_no=None if ext == 'docx' else n, image_placeholder='',
                                    escape_underscores=False, included_content_layers=set(ContentLayer)).strip()
        if source_pages:
            # PDF 原生文本层独立核对。漏掉的正文和脚注需保留供人工查验。
            source = source_pages[n-1]
            compact = re.sub(r'\s+', '', md)
            absent = [line.strip() for line in source.splitlines() if line.strip() and
                      any(t not in compact for t in re.findall(r'[\u3400-\u9fff]+|[0-9]+[.][0-9]+|[A-Za-z]+/[A-Za-z]+', line))]
            if absent:
                md += '\n\n原件文本层待核对\n' + '\n'.join(absent)
                uncertain.add(n)
            if not source:
                uncertain.add(n)
        pages.append(md)
    for pict in doc.pictures:
        uncertain.update([p.page_no for p in pict.prov] or [1])
    if result.status != ConversionStatus.SUCCESS:
        uncertain.update(range(1, count+1))
    structure = doc.export_to_dict()
    for p in list(structure.get('pages', {}).values()) + structure.get('pictures', []):
        p.pop('image', None)
    return dict(pages=pages, engine=ENGINE, structure=structure, uncertain=sorted(uncertain),
                error='部分内容为图片、版式不确定或与原件文本层有差异，请核对原件。' if uncertain else '')


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CPU, (130, 135))
    resource.setrlimit(resource.RLIMIT_FSIZE, (48 << 20, 48 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.addaudithook(restrict)
    try:
        data = sys.stdin.buffer.read(LIMIT+1)
        if not 0 < len(data) <= LIMIT:
            raise Invalid('文件过大或内容为空。')
        result = convert(data, sys.argv[1], Path(sys.argv[2]))
    except Invalid as exc:
        result = dict(pages=[], engine=ENGINE, error=str(exc))
    except Exception:
        if '--diagnose' in sys.argv:
            raise
        result = dict(pages=[], engine=ENGINE, error='解析未完成，请核对本机组件与文件格式，或手动补录。')
    with Path('result.json').open('x', encoding='utf-8') as out:
        json.dump(result, out, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


if __name__ == '__main__':
    main()
