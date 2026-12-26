"""M1C — 智能立项：结构化解析、六类抽取、字段级追溯、建项联动。

覆盖任务书第八步的可自动化部分（浏览器验收另由 Chromium 脚本完成）：
  1. DOCX / XLSX / TXT 三种解析的结构化块与真实位置；
  2. 基本信息命中的原文片段与位置（拿不到位置必须是 None，不伪造）；
  3. 建设内容 / 技术要求按章节抽取，缺失字段标 missing；
  4. 评分项带 trace（来源文件 + 表格行）；
  5. 多来源冲突标 conflict，人工确认后收敛；
  6. 建项创建 Project/BizProject/Tender/TenderDocument/ScoreCard/Requirement/BizScoreItem；
  7. 幂等提交、重复编号拦截、租户隔离、SHA256 完整性。
"""
from __future__ import annotations

import io

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import docparse
import import_intel_service as svc
from database import Base
from models import (BizProject, BizScoreItem, ImportSession, Project,
                    Requirement, ScoreCard, Tenant, Tender, TenderDocument)


class _User:
    id = 1
    username = "m1c-tester"
    role = "admin"


def _docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("一、项目基本情况", level=1)
    d.add_paragraph("项目名称：视频会议系统采购项目")
    d.add_paragraph("项目编号：M1C-2026-001")
    d.add_paragraph("采购单位：某某市大数据局")
    d.add_paragraph("招标代理机构：某某招标有限公司")
    d.add_heading("二、建设内容", level=1)
    d.add_paragraph("采购视频会议终端 20 台，配套 MCU 与录播服务器。")
    d.add_paragraph("建设范围覆盖主会场与 12 个分会场。")
    d.add_heading("三、技术要求", level=1)
    d.add_paragraph("功能要求：支持 4K 双流与终端注册管理。")
    d.add_paragraph("性能要求：端到端时延不高于 200 毫秒。")
    d.add_heading("四、技术评分", level=1)
    t1 = d.add_table(rows=2, cols=4)
    for i, h in enumerate(["序号", "评审项目", "评审内容及规则", "分值"]):
        t1.rows[0].cells[i].text = h
    for c, v in enumerate(["1", "技术方案", "方案完整可行", "40"]):
        t1.rows[1].cells[c].text = v

    d.add_heading("五、商务评分", level=1)
    t2 = d.add_table(rows=2, cols=4)
    for i, h in enumerate(["序号", "评审项目", "评审内容及规则", "分值"]):
        t2.rows[0].cells[i].text = h
    for c, v in enumerate(["1", "商务业绩", "近三年同类业绩", "10"]):
        t2.rows[1].cells[c].text = v

    d.add_heading("六、价格评分", level=1)
    t3 = d.add_table(rows=2, cols=4)
    for i, h in enumerate(["序号", "评审项目", "评审内容及规则", "分值"]):
        t3.rows[0].cells[i].text = h
    for c, v in enumerate(["1", "投标报价", "低价优先", "50"]):
        t3.rows[1].cells[c].text = v
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "技术参数"
    ws.append(["序号", "设备名称", "技术参数"])
    ws.append([1, "视频会议终端", "支持 4K30 双流"])
    ws.append([2, "MCU", "支持 64 路并发"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    t = Tenant(code="m1c-t1", name="M1C 租户", status="active")
    s.add(t); s.commit(); s.refresh(t)
    yield s, t
    s.close(); engine.dispose()


# --------------------------------------------------------------- 解析层

def test_docx_blocks_carry_real_positions():
    blocks = docparse.extract_blocks(_docx_bytes(), "招标.docx")
    assert blocks, "docx 应解析出块"
    heads = [b for b in blocks if b["text"].startswith("二、建设内容")]
    assert heads and heads[0]["section_title"].startswith("二、建设内容")

    cells = [b for b in blocks if b["kind"] == "table_cell"]
    assert cells, "表格单元格应作为独立块"
    # 表头第一格：第 1 张表、第 0 行、第 0 列
    first = [c for c in cells if c["table_index"] == 0 and c["row_index"] == 0]
    assert first and first[0]["col_index"] == 0
    assert first[0]["text"] == "序号"
    # Word 无分页概念：页码必须为 None，不能编造
    assert all(b["page_no"] is None for b in blocks)


def test_xlsx_blocks_have_sheet_and_cell_range():
    blocks = docparse.extract_blocks(_xlsx_bytes(), "参数.xlsx")
    rows = [b for b in blocks if b["kind"] == "sheet_row"]
    assert rows and rows[0]["sheet_name"] == "技术参数"
    assert rows[0]["row_index"] == 0
    assert rows[0]["cell_range"] == "A1:C1"
    assert rows[1]["cell_range"] == "A2:C2"


def test_plain_text_blocks_have_no_position():
    blocks = docparse.extract_blocks("第一行\n第二行".encode("utf-8"), "补充.txt")
    assert len(blocks) == 2
    for b in blocks:
        assert b["page_no"] is None and b["table_index"] is None
        assert b["sheet_name"] is None and b["cell_range"] is None


# --------------------------------------------------------------- 抽取层

def test_basic_fields_have_excerpt_and_locator(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    p = svc.parse_session(s, t.id, sess.id)

    name_row = p["fields"]["project_name"][0]
    assert name_row["value"] == "视频会议系统采购项目"
    assert name_row["raw_excerpt"] and "项目名称" in name_row["raw_excerpt"]
    assert name_row["source_filename"] == "招标.docx"
    # 位置来自真实块：docx 段落无页码无表格坐标 → locator 只可能是章节或未定位
    assert name_row["page_no"] is None
    assert name_row["status"] == "auto"


def test_section_extraction_builds_construction_and_technical(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    p = svc.parse_session(s, t.id, sess.id)

    content = p["fields"]["construction_content"][0]
    assert "视频会议终端 20 台" in content["value"]
    assert content["section_title"].startswith("二、建设内容")
    assert content["raw_excerpt"]

    func = p["fields"]["tech_function"][0]
    assert "4K 双流" in func["value"]

    # 未出现的章节必须标 missing，不能拿空串冒充已识别
    for key in ("tech_interface", "tech_security", "tech_acceptance"):
        assert p["fields"][key][0]["status"] == "missing", key


def test_score_items_carry_source_trace(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    src = svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    p = svc.parse_session(s, t.id, sess.id)

    assert p["score_totals"]["technical"] == 40.0
    assert p["score_totals"]["commercial"] == 10.0
    assert p["score_totals"]["price"] == 50.0
    for it in p["score_items"]:
        tr = it["trace"]
        assert tr["source_id"] == src.id
        assert tr["filename"] == "招标.docx"
        assert tr["table_index"] in (0, 1, 2)   # 三张评分表各自的真实序号（0 起）
        assert tr["row_index"] is not None and tr["row_index"] >= 0


def test_multi_source_conflict_and_manual_convergence(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    svc.add_source(s, t.id, sess.id, filename="补充.txt",
                   text="项目名称：视频会议系统采购项目（二次）\n采购单位：某某市大数据局")
    p = svc.parse_session(s, t.id, sess.id)

    assert "project_name" in p["conflicts"]
    rows = p["fields"]["project_name"]
    assert len(rows) == 2 and all(r["status"] == "conflict" for r in rows)

    svc.patch_field(s, t.id, rows[0]["id"], value="视频会议系统采购项目", status="manual")
    p2 = svc.preview(s, t.id, sess.id)
    assert "project_name" not in p2["conflicts"]
    assert all(r["status"] == "manual" for r in p2["fields"]["project_name"])


# --------------------------------------------------------------- 建项层

def test_commit_creates_full_chain_and_links(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    svc.parse_session(s, t.id, sess.id)
    out = svc.commit_session(s, t.id, sess.id, user=_User)

    assert out["idempotent"] is False
    biz = s.get(BizProject, out["project_id"])
    assert biz is not None and biz.code == "M1C-2026-001" and biz.tenant_id == t.id
    assert s.query(Project).filter_by(tenant_id=t.id).count() == 1
    tender = s.get(Tender, out["tender_id"])
    assert tender is not None and tender.biz_project_id == biz.id
    assert s.query(TenderDocument).filter_by(tender_id=tender.id).count() == 1

    cards = s.query(ScoreCard).filter_by(tender_id=tender.id).all()
    assert len(cards) == 3, [c.name for c in cards]
    assert sorted(c.total_score for c in cards) == [10.0, 40.0, 50.0]
    assert s.query(BizScoreItem).count() == 3

    # 建设内容 / 技术要求 → Requirement（带原文出处）
    reqs = s.query(Requirement).filter_by(tender_id=tender.id).all()
    names = {r.name for r in reqs}
    assert "建设内容" in names and "功能要求" in names
    content_req = next(r for r in reqs if r.name == "建设内容")
    assert "视频会议终端 20 台" in (content_req.content or "")
    assert content_req.source_ref
    assert out["content_requirements"] >= 2


def test_commit_is_idempotent(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())
    svc.parse_session(s, t.id, sess.id)
    first = svc.commit_session(s, t.id, sess.id, user=_User)
    second = svc.commit_session(s, t.id, sess.id, user=_User)

    assert second["idempotent"] is True
    assert second["project_id"] == first["project_id"]
    assert s.query(BizProject).filter_by(tenant_id=t.id).count() == 1
    assert s.query(ScoreCard).count() == 3


def test_duplicate_code_blocked(db):
    s, t = db
    for i in (1, 2):
        sess = svc.create_session(s, t.id, _User)
        svc.add_source(s, t.id, sess.id, filename=f"招标{i}.docx", data=_docx_bytes())
        svc.parse_session(s, t.id, sess.id)
        if i == 1:
            svc.commit_session(s, t.id, sess.id, user=_User)
        else:
            with pytest.raises(svc.DuplicateProjectCode) as ei:
                svc.commit_session(s, t.id, sess.id, user=_User)
            assert ei.value.code == "M1C-2026-001"
            assert ei.value.existing_id > 0
    assert s.query(BizProject).count() == 1


def test_blank_code_normalized_to_null(db):
    s, t = db
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="补充.txt",
                   text="项目名称：无编号项目\n采购单位：某单位")
    p = svc.parse_session(s, t.id, sess.id)
    for row in p["fields"].get("project_code", []):
        svc.patch_field(s, t.id, row["id"], value="   ", status="manual")
    out = svc.commit_session(s, t.id, sess.id, user=_User)
    assert s.get(BizProject, out["project_id"]).code is None


def test_tenant_isolation_on_session(db):
    s, t = db
    other = Tenant(code="m1c-t2", name="他租户", status="active")
    s.add(other); s.commit(); s.refresh(other)
    sess = svc.create_session(s, t.id, _User)
    svc.add_source(s, t.id, sess.id, filename="招标.docx", data=_docx_bytes())

    with pytest.raises(LookupError):
        svc.parse_session(s, other.id, sess.id)
    with pytest.raises(LookupError):
        svc.preview(s, other.id, sess.id)


def test_source_sha256_matches_file_bytes(db):
    s, t = db
    data = _docx_bytes()
    sess = svc.create_session(s, t.id, _User)
    src = svc.add_source(s, t.id, sess.id, filename="招标.docx", data=data)
    import hashlib
    assert src.sha256 == hashlib.sha256(data).hexdigest()

    # 同文件重复上传不新增来源（按 sha 去重）
    again = svc.add_source(s, t.id, sess.id, filename="招标.docx", data=data)
    assert again.id == src.id
    assert s.query(svc.ImportSource).filter_by(session_id=sess.id).count() == 1


def _pdf_bytes(pages):
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for lines in pages:
        for i, ln in enumerate(lines):
            c.drawString(72, 720 - 18 * i, ln)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_pdf_blocks_carry_page_numbers():
    """PDF 有真实页序：页码必须逐页正确，且不伪造表格/工作表坐标。"""
    data = _pdf_bytes([["Section one", "alpha content"], ["Section two", "beta content"]])
    blocks = docparse.extract_blocks(data, "招标.pdf")
    assert blocks, "PDF 应解析出文本块"
    pages = {b["page_no"] for b in blocks}
    assert pages == {1, 2}, pages
    joined = " ".join(b["text"] for b in blocks)
    assert "alpha content" in joined and "beta content" in joined
    for b in blocks:
        assert b["table_index"] is None and b["sheet_name"] is None
        assert b["cell_range"] is None


def test_pdf_source_is_parsed_and_measured(db):
    """PDF 走与其它格式相同的解析管线：来源登记、块数统计、可定位块计数正确。"""
    s, t = db
    data = _pdf_bytes([["Section one", "alpha content"], ["Section two", "beta content"]])
    sess = svc.create_session(s, t.id, _User)
    src = svc.add_source(s, t.id, sess.id, filename="招标.pdf", data=data)
    stats = __import__("json").loads(src.stats_json or "{}")
    assert stats["blocks"] > 0
    assert stats["located_blocks"] > 0      # 页码可定位
    p = svc.parse_session(s, t.id, sess.id)
    assert p["sources"][0]["kind"] == "pdf"
