"""价格评分导出与得分曲线（PRICE_EXPORT_VISUAL_01）。

要点
----
* 曲线每个采样点都调用 ``price_evaluation.simulate``，与页面/接口完全同一套逻辑；
  基准价随我方报价变化（最低价/平均价法），因此每点重算，绝不固定。
* 情景模拟必须显式标注「情景模拟，非正式报价依据」。
* 正式模式只读 Quote 真实报价；没有就显示「暂无已核验报价」，不造数。
* 只算适用的价格评分项（如「报价」22.5 分），不把价格类总分 25 分当报价分。
"""
from __future__ import annotations

import hashlib
import io
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import price_evaluation as pe
from models import BizProject, BizScoreItem, Quote, ScoreCard, Tender

DISCLAIMER = "情景模拟，非正式报价依据"


def _price_item(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    if tender is None:
        return {"name": "报价", "score": 22.5, "note": "未找到招标记录，使用默认价格分"}
    best = None
    for card in (db.query(ScoreCard)
                 .filter(ScoreCard.tenant_id == tenant_id,
                         ScoreCard.tender_id == tender.id).all()):
        for it in (db.query(BizScoreItem)
                   .filter(BizScoreItem.tenant_id == tenant_id,
                           BizScoreItem.score_card_id == card.id).all()):
            name = it.name or ""
            rank = 0 if "报价" in name else (1 if getattr(it, "category", "") == "price" else 2)
            if rank <= 1 and (best is None or rank < best[0]):
                best = (rank, it)
    if best is None:
        return {"name": "报价", "score": 22.5, "note": "未找到报价评分项，使用默认 22.5 分"}
    it = best[1]
    return {"name": it.name, "score": float(it.max_score or 0),
            "note": "仅使用该价格评分项，不并入价格类其它分值"}


def compute_curve(payload: Dict[str, Any], *, points: int = 21,
                  low: Optional[float] = None, high: Optional[float] = None) -> Dict[str, Any]:
    """按同一引擎逐点算分；基准价每点重算。"""
    rule = payload.get("rule") or {}
    cap = payload.get("max_price")
    our = float(payload.get("our_price") or 0)
    cap_f = float(cap) if cap not in (None, "") else our * 1.1
    lo = float(low) if low is not None else round(cap_f * 0.80, 2)
    hi = float(high) if high is not None else round(cap_f * 1.02, 2)
    if hi <= lo:
        raise ValueError("报价区间上界必须大于下界")
    step = (hi - lo) / max(points - 1, 1)

    samples = []
    for i in range(points):
        price = round(lo + step * i, 2)
        body = dict(payload)
        body["our_price"] = f"{price:.2f}"
        body.pop("token", None)
        try:
            r = pe.simulate(body)
            samples.append({"price": price, "score": float(r["score"]),
                            "base": float(r["base_price"]),
                            "deviation": float(r["deviation_pct"])})
        except pe.PriceRuleError:
            # 超限价等无效点跳过，曲线上留空
            samples.append({"price": price, "score": None, "base": None,
                            "deviation": None})

    current = pe.simulate({**payload, "our_price": f"{our:.2f}"})
    return {"samples": samples,
            "current": {"price": our, "score": float(current["score"]),
                        "base": float(current["base_price"]),
                        "deviation": float(current["deviation_pct"])},
            "cap": cap_f,
            "rule": rule,
            "is_scenario": bool(current.get("is_scenario")),
            "disclaimer": DISCLAIMER,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M")}


def formal_quotes(db: Session, tenant_id: int, pid: int) -> Dict[str, Any]:
    tender = (db.query(Tender)
              .filter(Tender.tenant_id == tenant_id,
                      Tender.biz_project_id == pid).first())
    if tender is None:
        return {"rows": [], "note": "暂无已核验报价（未找到招标记录）"}
    rows = (db.query(Quote)
            .filter(Quote.tenant_id == tenant_id,
                    Quote.tender_id == tender.id).all())
    if not rows:
        return {"rows": [], "note": "暂无已核验报价"}
    return {"rows": [{"id": q.id, "currency": q.currency,
                      "created_by": q.created_by, "created_at": q.created_at}
                     for q in rows],
            "note": "来自报价模块的真实记录"}


def build_xlsx(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    p = (db.query(BizProject)
         .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    if p is None:
        raise LookupError("项目不存在或不属于当前租户")
    item = _price_item(db, tenant_id, pid)
    curve = compute_curve(payload)
    mode = (payload.get("mode") or "scenario").lower()

    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="2F6FEB")

    def setup(ws, headers):
        ws.append(headers)
        for i, h in enumerate(headers, start=1):
            ws.column_dimensions[get_column_letter(i)].width = max(14, min(40, len(h) * 2 + 8))
        for c in ws[1]:
            c.font = head_font
            c.fill = head_fill
            c.alignment = Alignment(horizontal="center", wrap_text=True)

    # 说明
    ws0 = wb.active
    ws0.title = "说明"
    ws0["A1"] = "价格评分与报价分析"
    ws0["A1"].font = Font(bold=True, size=14)
    rows = [
        ("项目", f"{p.name}（{p.code or '待确认'}）"),
        ("模式", "情景模拟" if mode == "scenario" else "正式报价分析"),
        ("适用评分项", f"{item['name']}（{item['score']} 分）"),
        ("最高限价", curve["cap"]),
        ("生成时间", curve["generated_at"]),
        ("免责声明", DISCLAIMER if mode == "scenario" else "正式模式仅读取报价模块已核验数据"),
        ("说明", item["note"]),
    ]
    for i, (k, v) in enumerate(rows, start=3):
        ws0.cell(i, 1, k).font = Font(bold=True)
        ws0.cell(i, 2, v)
    ws0.column_dimensions["A"].width = 16
    ws0.column_dimensions["B"].width = 70

    # 评分规则
    ws1 = wb.create_sheet("评分规则")
    setup(ws1, ["参数", "值"])
    rule = payload.get("rule") or {}
    for k in ("method", "base_method", "base_score", "up_per_pct", "down_per_pct",
              "down_bonus_per_pct", "max_bonus", "floor", "confirmed"):
        if k in rule:
            ws1.append([k, str(rule[k])])
    if rule.get("segments_above"):
        ws1.append(["segments_above", str(rule["segments_above"])])
    if rule.get("segments_below"):
        ws1.append(["segments_below", str(rule["segments_below"])])

    # 报价输入
    ws2 = wb.create_sheet("报价输入")
    setup(ws2, ["项目", "值"])
    for k, label in (("max_price", "最高限价"), ("cost", "成本"),
                     ("our_price", "拟投标报价")):
        if payload.get(k) not in (None, ""):
            ws2.append([label, float(payload[k])])
    comp = payload.get("competitors") or []
    ws2.append(["竞争报价（假设）" if mode == "scenario" else "竞争报价", ", ".join(map(str, comp)) or "未提供"])

    # 基准价与得分
    ws3 = wb.create_sheet("测算结果")
    setup(ws3, ["项目", "值"])
    cur = curve["current"]
    ws3.append(["评标基准价", cur["base"]])
    ws3.append(["我方报价", cur["price"]])
    ws3.append(["偏离率(%)", cur["deviation"]])
    ws3.append(["价格得分", cur["score"]])
    ws3.append(["价格满分", float((payload.get("rule") or {}).get("base_score") or item["score"])])
    if payload.get("cost"):
        cost = float(payload["cost"])
        ws3.append(["毛利", round(cur["price"] - cost, 2)])
        ws3.append(["毛利率(%)", round((cur["price"] - cost) / cur["price"] * 100, 2)])
    ws3.append(["占最高限价(%)", round(cur["price"] / curve["cap"] * 100, 2)])

    # 曲线数据（含图表）
    ws4 = wb.create_sheet("价格得分曲线")
    setup(ws4, ["报价(元)", "价格得分", "对应基准价", "偏离率(%)"])
    first = 2
    for s in curve["samples"]:
        ws4.append([s["price"], s["score"], s["base"], s["deviation"]])
    last = first + len(curve["samples"]) - 1
    chart = LineChart()
    chart.title = f"报价—得分曲线（{DISCLAIMER if mode == 'scenario' else '正式模式'}）"
    chart.x_axis.title = "拟投标报价（元）"
    chart.y_axis.title = "价格得分"
    data = Reference(ws4, min_col=2, min_row=1, max_row=last)
    cats = Reference(ws4, min_col=1, min_row=first, max_row=last)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.height, chart.width = 9, 20
    ws4.add_chart(chart, "F2")

    # 正式模式：报价来源
    ws5 = wb.create_sheet("报价来源")
    setup(ws5, ["来源", "说明"])
    fq = formal_quotes(db, tenant_id, pid)
    ws5.append(["正式报价", fq["note"]])
    for r in fq["rows"]:
        ws5.append([f"Quote#{r['id']}", f"{r['currency']} · {r['created_by']} · {r['created_at']}"])
    ws5.append(["本表性质", DISCLAIMER if mode == "scenario" else "正式报价分析"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_pptx(db: Session, tenant_id: int, pid: int, payload: Dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.util import Inches, Pt

    p = (db.query(BizProject)
         .filter(BizProject.id == pid, BizProject.tenant_id == tenant_id).first())
    if p is None:
        raise LookupError("项目不存在或不属于当前租户")
    curve = compute_curve(payload)
    item = _price_item(db, tenant_id, pid)
    mode = (payload.get("mode") or "scenario").lower()

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = f"{p.name} — 价格评分分析"
    s.placeholders[1].text = (f"评分项：{item['name']}（{item['score']} 分）\n"
                              f"{DISCLAIMER if mode == 'scenario' else '正式报价分析'}\n"
                              f"{curve['generated_at']}")

    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "报价—得分曲线"
    valid = [x for x in curve["samples"] if x["score"] is not None]
    data = CategoryChartData()
    data.categories = [f"{x['price']:,.0f}" for x in valid]
    data.add_series("价格得分", [x["score"] for x in valid])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(0.6), Inches(1.5),
                                Inches(12.1), Inches(4.6), data)
    gf.has_title = False
    if gf.chart.has_legend:
        gf.chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        gf.chart.legend.include_in_layout = False
    gf.chart.category_axis.has_title = True
    gf.chart.category_axis.axis_title.text_frame.text = "拟投标报价（元）"
    gf.chart.value_axis.has_title = True
    gf.chart.value_axis.axis_title.text_frame.text = "价格得分"

    note = slide.shapes.add_textbox(Inches(0.6), Inches(6.35), Inches(12.1), Inches(0.8))
    tf = note.text_frame
    tf.text = (f"评分方法：{(payload.get('rule') or {}).get('method', 'deduction')}　"
               f"最高限价：{curve['cap']:,.2f} 元　当前报价：{curve['current']['price']:,.2f} 元　"
               f"得分：{curve['current']['score']}")
    tf.paragraphs[0].font.size = Pt(11)
    p2 = tf.add_paragraph()
    p2.text = (f"{DISCLAIMER if mode == 'scenario' else '正式报价分析'}　生成日期：{curve['generated_at']}")
    p2.font.size = Pt(10)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
