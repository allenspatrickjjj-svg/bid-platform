"""招标文件文本提取：PDF / DOCX / TXT。"""
import io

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
