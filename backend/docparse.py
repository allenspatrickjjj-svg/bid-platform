"""招标文件文本提取：PDF / DOCX / TXT。"""
import io
import re

MAX_CHARS = 60000   # 送入大模型的最大字符数，超出截断


def extract_text(data: bytes, filename: str = "") -> str:
    """从文件字节流提取纯文本。失败返回空字符串。"""
    name = (filename or "").lower()

    if name.endswith(".pdf"):
        return _from_pdf(data)
    if name.endswith(".docx"):
        return _from_docx(data)
    if name.endswith((".xlsx", ".xlsm")):
        return _from_xlsx(data)
    if name.endswith(".txt") or name.endswith(".md"):
        return _from_plain(data)
    # 兜底：先试 PDF，再试纯文本
    text = _from_pdf(data)
    if text.strip():
        return text
    return _from_plain(data)


def _from_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for pg in reader.pages:
            try:
                pages.append(pg.extract_text() or "")
            except Exception:
                continue
        return "\n".join(pages)
    except Exception:
        return ""


def _from_docx(data: bytes) -> str:
    try:
        import docx
    except ImportError:
        return ""
    try:
        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    except Exception:
        return ""


def _from_plain(data: bytes) -> str:
    for enc in ("utf-8", "gbk", "utf-16"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="ignore")


def truncate(text: str, limit: int = MAX_CHARS) -> str:
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    return t[:limit] + f"\n\n……（原文过长，已截断，共 {len(t)} 字）"


def _from_xlsx(data: bytes) -> str:
    """表格解析：参数对比表、设备清单多为 xlsx。

    没有这个分支时，xlsx 会落到 _from_pdf 兜底，产出带 NUL 的乱码，
    写入 PostgreSQL 直接 ValueError: A string literal cannot contain NUL。
    """
    import io

    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    for ws in wb.worksheets:
        lines.append(f"[{ws.title}]")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                lines.append(" | ".join(cells))
    wb.close()
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 结构化块解析（MODULE_01C 来源追溯）
#
# 与 extract_text 的关系：extract_text 仍产出扁平文本（既有调用方不变），
# extract_blocks 额外给出每段的**真实**位置。规则：
#   * 拿不到的位置一律 None，绝不猜页码或坐标；
#   * docx 无分页概念 → page_no 保持 None（Word 的"页"由渲染决定，解析期不可知）；
#   * txt / md 无结构 → 全部位置为 None。
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(
    r"^(第[一二三四五六七八九十百]+[章节部分篇]"
    r"|[一二三四五六七八九十]+[、．.]"
    r"|\d+(?:\.\d+){0,3}[、．.]?\s*\S)"
)


def _looks_like_heading(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 60:
        return False
    return bool(_HEADING_RE.match(t))


def _block(text="", *, kind="para", page_no=None, section_title=None,
           table_index=None, row_index=None, col_index=None,
           sheet_name=None, cell_range=None):
    return {
        "text": (text or "").strip(),
        "kind": kind,
        "page_no": page_no,
        "section_title": section_title,
        "table_index": table_index,
        "row_index": row_index,
        "col_index": col_index,
        "sheet_name": sheet_name,
        "cell_range": cell_range,
    }


def extract_blocks(data: bytes, filename: str = ""):
    """按文件类型返回带位置信息的块列表；解析失败返回空列表。"""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        return _blocks_pdf(data)
    if name.endswith(".docx"):
        return _blocks_docx(data)
    if name.endswith((".xlsx", ".xlsm")):
        return _blocks_xlsx(data)
    if name.endswith((".txt", ".md")):
        return _blocks_plain(data)
    blocks = _blocks_pdf(data)
    if blocks:
        return blocks
    return _blocks_plain(data)


def _blocks_pdf(data: bytes):
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return []
    out = []
    section = None
    for idx, pg in enumerate(reader.pages):
        try:
            text = pg.extract_text() or ""
        except Exception:
            continue
        page_no = idx + 1
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if _looks_like_heading(line):
                section = line
            out.append(_block(line, kind="page_line", page_no=page_no,
                              section_title=section))
    return out


def _blocks_docx(data: bytes):
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        return []
    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception:
        return []

    out = []
    section = None
    table_index = -1
    # 按 body 子元素顺序遍历，保证「段落 → 表格 → 段落」的真实先后
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            text = (p.text or "").strip()
            if not text:
                continue
            style = ""
            try:
                style = (p.style.name or "")
            except Exception:
                style = ""
            if style.lower().startswith("heading") or _looks_like_heading(text):
                section = text
            out.append(_block(text, kind="para", section_title=section))
        elif tag == "tbl":
            table_index += 1
            tbl = Table(child, doc)
            for ri, row in enumerate(tbl.rows):
                cells = [(c.text or "").strip().replace("\n", " ") for c in row.cells]
                if not any(cells):
                    continue
                for ci, cell in enumerate(cells):
                    if not cell:
                        continue
                    out.append(_block(
                        cell, kind="table_cell", section_title=section,
                        table_index=table_index, row_index=ri, col_index=ci))
    return out


def _blocks_xlsx(data: bytes):
    try:
        import openpyxl
    except ImportError:
        return []
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return []
    from openpyxl.utils import get_column_letter

    out = []
    for ws in wb.worksheets:
        for ri, row in enumerate(ws.iter_rows(values_only=False), start=1):
            cells = [(c.value, c.column_letter) for c in row]
            filled = [(v, c) for v, c in cells
                      if v is not None and str(v).strip()]
            if not filled:
                continue
            text = " | ".join(str(v).strip() for v, _c in filled)
            first, last = filled[0][1], filled[-1][1]
            out.append(_block(
                text, kind="sheet_row", sheet_name=ws.title,
                row_index=ri - 1,
                cell_range=f"{first}{ri}:{last}{ri}",
            ))
    wb.close()
    return out


def _blocks_plain(data: bytes):
    text = _from_plain(data)
    return [_block(ln, kind="plain", section_title=None)
            for ln in text.splitlines() if ln.strip()]
