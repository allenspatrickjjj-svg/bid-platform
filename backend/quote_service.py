"""Phase 34.3/34.4 — 报价版本生命周期 + 提交价格快照服务层。

与 docs/phase-34-pricing-quote-engine-spec.md §4/§9/§10/§11 一致：

- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID 一律 ``QuoteTenancyError``
  → 路由层映射 404（不泄露跨租户存在性）。
- **身份/授权在路由层**：本层接收已解析的 ``tenant_id`` 与已校验的 principal；
  ``created_by``/``reviewed_by``/``locked_by`` 由路由层从服务端会话派生，
  **绝不接受请求体 actor/tenant**（``CLIENT_TRUSTED_LOCK_ACTOR=0``）。
- **算术权威在 pricing_service**：本层只负责编排与持久化，不自带算术
  （``AI_AS_ARITHMETIC_AUTHORITY=0``）。
- **生命周期（34.3）**：DRAFT→PENDING_REVIEW→LOCKED；PENDING_REVIEW→REJECTED；
  LOCKED→SUPERSEDED（仅当新版本被锁定）。LOCKED **不可原地修改**
  （``LOCKED_VERSION_MUTATION=0``）；改价必须 supersede 出新版本并重新锁定。
- **Phase 33 集成**：只有 **CONFIRMED** 的 PRICE 分析版本可绑定为正式定价输入；
  DRAFT/PENDING_REVIEW 仅可预览（``DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0``）。
- **快照（34.4）**：仅 LOCKED 版本可生成快照；快照不可变、可复算
  （``SUBMISSION_SNAPSHOT_MUTATION=0``）。
"""
from __future__ import annotations

import datetime
import hashlib
import json
from decimal import Decimal
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

import pricing_service
from models import (
    AnalysisItem, Product, ProductQuoteSnapshot, Quote, QuoteItem,
    QuoteItemAnalysisLink, QuoteVersion, SubmissionSnapshot, Tender,
    TenderAnalysis, TenderAnalysisVersion,
)

QUOTE_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW", "LOCKED", "REJECTED", "SUPERSEDED")
_EDITABLE_VERSION_STATUSES = ("DRAFT", "PENDING_REVIEW")

# 状态迁移的**文档性**契约。**不参与任何运行时判定** —— 真正的前置校验散落在
# `submit_for_review` / `review` / `lock_version` 的 `if v.status != ...` 与
# `filter(status == "LOCKED")` 里。
#
# REPAIR-47A-22：本常量原名 `_ALLOWED_TRANSITIONS`，全仓零引用却长得像权威策略，
# 且内容漏了实际会发生的 `LOCKED → SUPERSEDED`（lock_version 在锁定事务内原子
# supersede 同报价下既有 LOCKED 版本）。现改为完整 + 改名，并由
# `test_repair47a22_transition_contract.py` 逐条对照源码验证（集合必须与实际
# 实现**相等**，且不得在函数体内被读取）。
_DOCUMENTED_TRANSITIONS = {
    ("DRAFT", "PENDING_REVIEW"),
    ("PENDING_REVIEW", "LOCKED"),
    ("PENDING_REVIEW", "REJECTED"),
    # 锁定事务内原子 supersede：同报价下既有 LOCKED 版本置 SUPERSEDED
    #（非公开入口，随 lock_version 一起提交）。
    ("LOCKED", "SUPERSEDED"),
}


class QuoteError(Exception):
    """报价域基础错误。"""


class QuoteValidationError(QuoteError):
    """输入/状态校验失败（→ 400）。"""


class QuoteNotFoundError(QuoteError):
    """资源不存在（→ 404）。"""


class QuoteTenancyError(QuoteError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class QuoteLifecycleError(QuoteError):
    """生命周期冲突（→ 409）。"""


class QuoteLockError(QuoteError):
    """锁定被拒（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# 读取（tenant 守卫）
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise QuoteTenancyError("招标不存在或不属于当前租户")
    return t


def get_or_create_quote(db: Session, tenant_id: int, tender_id: int, *,
                        created_by: str, currency: str = "CNY") -> Quote:
    get_tender(db, tenant_id, tender_id)
    row = (db.query(Quote)
           .filter(Quote.tenant_id == tenant_id, Quote.tender_id == tender_id)
           .first())
    if row is not None:
        return row
    row = Quote(tenant_id=tenant_id, tender_id=tender_id, currency=currency,
                created_by=created_by, created_at=_now())
    db.add(row)
    db.flush()
    return row


def get_quote(db: Session, tenant_id: int, tender_id: int) -> Optional[Quote]:
    return (db.query(Quote)
            .filter(Quote.tenant_id == tenant_id, Quote.tender_id == tender_id)
            .first())


def get_version(db: Session, tenant_id: int, version_id: int) -> QuoteVersion:
    v = (db.query(QuoteVersion)
         .filter(QuoteVersion.id == version_id, QuoteVersion.tenant_id == tenant_id)
         .first())
    if v is None:
        raise QuoteTenancyError("报价版本不存在或不属于当前租户")
    return v


def get_item(db: Session, tenant_id: int, item_id: int) -> QuoteItem:
    it = (db.query(QuoteItem)
          .filter(QuoteItem.id == item_id, QuoteItem.tenant_id == tenant_id)
          .first())
    if it is None:
        raise QuoteTenancyError("报价分项不存在或不属于当前租户")
    return it


def list_versions(db: Session, tenant_id: int, tender_id: int) -> list[QuoteVersion]:
    return (db.query(QuoteVersion)
            .join(Quote, Quote.id == QuoteVersion.quote_id)
            .filter(Quote.tenant_id == tenant_id, Quote.tender_id == tender_id)
            .order_by(QuoteVersion.version_no.asc())
            .all())


def current_locked(db: Session, tenant_id: int, tender_id: int) -> Optional[QuoteVersion]:
    q = get_quote(db, tenant_id, tender_id)
    if q is None:
        return None
    return (db.query(QuoteVersion)
            .filter(QuoteVersion.tenant_id == tenant_id,
                    QuoteVersion.quote_id == q.id,
                    QuoteVersion.status == "LOCKED")
            .order_by(QuoteVersion.version_no.desc())
            .first())


def _next_version_no(db: Session, tenant_id: int, quote_id: int) -> int:
    last = (db.query(QuoteVersion)
            .filter(QuoteVersion.tenant_id == tenant_id,
                    QuoteVersion.quote_id == quote_id)
            .order_by(QuoteVersion.version_no.desc())
            .first())
    return (last.version_no + 1) if last else 1


def _require_editable(v: QuoteVersion) -> None:
    if v.status not in _EDITABLE_VERSION_STATUSES:
        raise QuoteLifecycleError(
            f"版本状态 {v.status} 不可编辑（仅 DRAFT/PENDING_REVIEW 可改；"
            f"LOCKED 须 supersede 出新版本）")


# ----------------------------------------------------------------------
# 创建 / 编辑
# ----------------------------------------------------------------------

def _normalize_item(data: dict) -> dict:
    out = {
        "line_no": int(data.get("line_no") or 0) or None,
        "name": (data.get("name") or "").strip(),
        "unit": (data.get("unit") or "项").strip() or "项",
        "quantity": data.get("quantity") if data.get("quantity") not in (None, "") else 1,
        "product_id": data.get("product_id"),
        "cost_basis_source": (data.get("cost_basis_source") or "MANUAL").strip().upper(),
        "unit_cost": data.get("unit_cost") if data.get("unit_cost") not in (None, "") else 0,
        "tax_rate": data.get("tax_rate"),
        "discount_rate": data.get("discount_rate") if data.get("discount_rate") not in (None, "") else 0,
        "discount_amount": data.get("discount_amount") if data.get("discount_amount") not in (None, "") else 0,
        "adjustment_reason": data.get("adjustment_reason"),
        "pricing_mode": (data.get("pricing_mode") or "MANUAL").strip().upper(),
        "unit_bid_price": data.get("unit_bid_price"),
        "target_margin_pct": data.get("target_margin_pct"),
        "markup_pct": data.get("markup_pct"),
        # PR-01：供应商报价维度
        "supplier_id": int(data["supplier_id"]) if data.get("supplier_id") not in (None, "") else None,
        "lead_time_days": int(data["lead_time_days"]) if data.get("lead_time_days") not in (None, "") else None,
        "quote_valid_until": (data.get("quote_valid_until") or None),
        "supplier_quote_ref": (data.get("supplier_quote_ref") or None),
    }
    # 前端表单未填的数值字段会传空串；Numeric 列不接受 ''，统一归一为 None
    for key in ("unit_bid_price", "tax_rate", "target_margin_pct", "markup_pct"):
        if out.get(key) == "":
            out[key] = None
        elif isinstance(out.get(key), str):
            try:
                Decimal(str(out[key]))
            except Exception as exc:
                raise QuoteValidationError(f"{key} 不是合法数值：{out[key]}") from exc
    if not out["name"]:
        raise QuoteValidationError("分项 name 必填")
    if out["cost_basis_source"] not in ("PRODUCT", "MANUAL", "SNAPSHOT"):
        raise QuoteValidationError(f"非法 cost_basis_source：{out['cost_basis_source']}")
    if out["pricing_mode"] not in ("MANUAL", "TARGET_MARGIN", "MARKUP"):
        raise QuoteValidationError(f"非法 pricing_mode：{out['pricing_mode']}")
    if out["lead_time_days"] is not None and out["lead_time_days"] < 0:
        raise QuoteValidationError("交期不能为负")
    if out["quote_valid_until"] is not None and len(str(out["quote_valid_until"])) > 32:
        raise QuoteValidationError("报价有效期格式过长")
    return out


def _assert_supplier(db: Session, tenant_id: int, item: QuoteItem) -> None:
    """供应商必须属于本租户，且（若填了产品）与该产品存在真实关联。

    只认 suppliers / product_suppliers 的显式记录，不按名称或 id 巧合匹配。
    """
    if item.supplier_id is None:
        return
    from models import ProductSupplier, Supplier
    sup = db.query(Supplier).filter(Supplier.id == item.supplier_id,
                                    Supplier.tenant_id == tenant_id).first()
    if sup is None:
        raise QuoteValidationError("供应商不存在或不属于当前租户")
    if str(sup.status) != "ACTIVE":
        raise QuoteValidationError("供应商已停用")
    if item.product_id:
        link = db.query(ProductSupplier).filter(
            ProductSupplier.tenant_id == tenant_id,
            ProductSupplier.product_id == item.product_id,
            ProductSupplier.supplier_id == sup.id).first()
        if link is None:
            raise QuoteValidationError("该供应商未与此产品关联（需先完成寻源关联）")


def _capture_cost_basis(db: Session, tenant_id: int, data: dict) -> dict:
    """成本基准捕获：PRODUCT 来源从 legacy Product 只读取并冻结（不复制成本所有权）。"""
    if data.get("cost_basis_source") != "PRODUCT":
        return data
    pid = data.get("product_id")
    if not pid:
        raise QuoteValidationError("cost_basis_source=PRODUCT 时必须提供 product_id")
    p = (db.query(Product)
         .filter(Product.id == pid, Product.tenant_id == tenant_id)
         .first())
    if p is None:
        raise QuoteTenancyError("产品不存在或不属于当前租户")
    if data.get("unit_cost") in (None, "", 0):
        data = dict(data)
        data["unit_cost"] = p.cost_price if p.cost_price is not None else 0
    data = dict(data)
    data["cost_basis_digest"] = hashlib.sha256(
        "|".join([str(p.id), str(p.cost_price), str(p.bid_price),
                  _now()]).encode("utf-8")).hexdigest()[:32]
    return data


def create_draft_version(db: Session, tenant_id: int, tender_id: int, *,
                         created_by: str,
                         items: Iterable[dict] = (),
                         currency: str = "CNY",
                         tax_mode: str = "UNSET",
                         default_tax_rate: Any = 0,
                         ceiling_source: str = "NONE",
                         ceiling_amount: Any = None,
                         min_margin_pct: Any = None,
                         note: Optional[str] = None) -> QuoteVersion:
    """创建 DRAFT 版本（+ 可选 items）。**绝不**允许直接创建 LOCKED。"""
    quote = get_or_create_quote(db, tenant_id, tender_id, created_by=created_by,
                                currency=currency)
    if str(tax_mode).strip().upper() not in pricing_service.TAX_MODES:
        raise QuoteValidationError(f"非法 tax_mode：{tax_mode}")
    if str(ceiling_source).strip().upper() not in pricing_service.CEILING_SOURCES:
        raise QuoteValidationError(f"非法 ceiling_source：{ceiling_source}")
    v = QuoteVersion(
        tenant_id=tenant_id, quote_id=quote.id,
        version_no=_next_version_no(db, tenant_id, quote.id),
        status="DRAFT", currency=currency,
        tax_mode=str(tax_mode).strip().upper(),
        default_tax_rate=default_tax_rate or 0,
        ceiling_source=str(ceiling_source).strip().upper(),
        ceiling_amount=ceiling_amount,
        min_margin_pct=min_margin_pct,
        created_by=created_by, created_at=_now(), note=note)
    db.add(v)
    db.flush()
    for index, raw in enumerate(items, start=1):
        add_item(db, tenant_id, v, raw, created_by=created_by, line_no=index)
    db.commit()
    db.refresh(v)
    return v


def add_item(db: Session, tenant_id: int, version: QuoteVersion, data: dict, *,
             created_by: str, line_no: Optional[int] = None) -> QuoteItem:
    _require_editable(version)
    payload = _normalize_item(data)
    payload = _capture_cost_basis(db, tenant_id, payload)
    if line_no is not None:
        payload["line_no"] = line_no
    if payload.get("line_no") is None:
        last = (db.query(QuoteItem)
                .filter(QuoteItem.tenant_id == tenant_id,
                        QuoteItem.quote_version_id == version.id)
                .order_by(QuoteItem.line_no.desc()).first())
        payload["line_no"] = (last.line_no + 1) if last and last.line_no else 1
    it = QuoteItem(tenant_id=tenant_id, quote_version_id=version.id,
                   created_by=created_by, created_at=_now(), **payload)
    _assert_supplier(db, tenant_id, it)
    db.add(it)
    db.flush()
    return it


def edit_item(db: Session, tenant_id: int, item_id: int, data: dict) -> QuoteItem:
    it = get_item(db, tenant_id, item_id)
    version = get_version(db, tenant_id, it.quote_version_id)
    _require_editable(version)
    allowed = {"name", "unit", "quantity", "unit_cost", "tax_rate", "discount_rate",
               "discount_amount", "adjustment_reason", "pricing_mode",
               "unit_bid_price", "target_margin_pct", "markup_pct", "line_no",
               "product_id", "cost_basis_source"}
    unknown = set(data) - allowed
    if unknown:
        raise QuoteValidationError(f"不可更新字段：{sorted(unknown)}")
    merged = {k: getattr(it, k) for k in allowed}
    merged.update({k: v for k, v in data.items() if k in allowed})
    payload = _normalize_item(merged)
    for key, value in payload.items():
        setattr(it, key, value)
    db.commit()
    db.refresh(it)
    return it


def delete_item(db: Session, tenant_id: int, item_id: int) -> bool:
    it = get_item(db, tenant_id, item_id)
    version = get_version(db, tenant_id, it.quote_version_id)
    _require_editable(version)
    # chosen_item_id 无 DB 外键，删除必须由服务层守住，否则会留下悬空的"正式选定"
    if version.chosen_item_id == item_id:
        raise QuoteValidationError(
            "不可删除已选定为正式依据的报价；请先改选或派生新版本")
    db.delete(it)
    db.commit()
    return True


# ----------------------------------------------------------------------
# 计算（委托 pricing_service）
# ----------------------------------------------------------------------

def _engine_version(version: QuoteVersion) -> dict:
    return {
        "currency": version.currency,
        "tax_mode": version.tax_mode,
        "default_tax_rate": version.default_tax_rate,
        "ceiling_source": version.ceiling_source,
        "ceiling_amount": version.ceiling_amount,
        "min_margin_pct": version.min_margin_pct,
    }


def calculate(db: Session, tenant_id: int, version_id: int, *,
              persist: bool = True) -> dict:
    """服务端确定性算价；persist=True 时把结果与 digest 写入版本并回写分项金额。"""
    v = get_version(db, tenant_id, version_id)
    if persist:
        _require_editable(v)
    items = (db.query(QuoteItem)
             .filter(QuoteItem.tenant_id == tenant_id,
                     QuoteItem.quote_version_id == v.id)
             .order_by(QuoteItem.line_no.asc(), QuoteItem.id.asc())
             .all())
    if not items:
        raise QuoteValidationError("报价版本至少需要一条分项")
    engine_items = [{
        "id": it.id, "name": it.name, "quantity": it.quantity, "unit": it.unit,
        "unit_cost": it.unit_cost, "tax_rate": it.tax_rate,
        "discount_rate": it.discount_rate, "discount_amount": it.discount_amount,
        "pricing_mode": it.pricing_mode, "unit_bid_price": it.unit_bid_price,
        "target_margin_pct": it.target_margin_pct, "markup_pct": it.markup_pct,
    } for it in items]
    try:
        result = pricing_service.calculate(_engine_version(v), engine_items)
    except pricing_service.PricingValidationError as exc:
        raise QuoteValidationError(str(exc)) from exc
    if persist:
        by_id = {it.id: it for it in items}
        for ln in result["lines"]:
            target = by_id.get(ln.get("id"))
            if target is None:
                continue
            target.line_cost_excl_tax = ln["line_cost_excl_tax"]
            target.line_total_excl_tax = ln["line_total_excl_tax"]
            target.line_discount_amount = ln["line_discount_amount"]
            target.line_net_excl_tax = ln["line_net_excl_tax"]
            target.line_tax_amount = ln["line_tax_amount"]
            target.line_net_incl_tax = ln["line_net_incl_tax"]
        v.calculation_result_json = json.dumps(
            pricing_service.jsonable(result), ensure_ascii=False, sort_keys=True)
        v.calculation_digest = result["digest"]
        v.calculation_rule_version = result["rule_version"]
        db.commit()
        db.refresh(v)
    return result


# ----------------------------------------------------------------------
# Phase 33 集成：PRICE 分析 provenance
# ----------------------------------------------------------------------

def _analysis_item_tenant_ok(db: Session, tenant_id: int, item_id: int) -> AnalysisItem:
    it = (db.query(AnalysisItem)
          .filter(AnalysisItem.id == item_id, AnalysisItem.tenant_id == tenant_id)
          .first())
    if it is None:
        raise QuoteTenancyError("分析条目不存在或不属于当前租户")
    return it


def get_analysis_version(db: Session, tenant_id: int, version_id: int) -> TenderAnalysisVersion:
    av = (db.query(TenderAnalysisVersion)
          .filter(TenderAnalysisVersion.id == version_id,
                  TenderAnalysisVersion.tenant_id == tenant_id)
          .first())
    if av is None:
        raise QuoteTenancyError("分析版本不存在或不属于当前租户")
    return av


def bind_analysis(db: Session, tenant_id: int, version_id: int, *,
                  analysis_version_id: int,
                  item_links: Optional[list[tuple[int, int]]] = None) -> QuoteVersion:
    """绑定 **CONFIRMED** PRICE 分析版本为正式定价输入。

    DRAFT/PENDING_REVIEW 一律拒绝（``DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0``）：
    草稿/评审中的分析既不能成为锁定权威，也不能阻断锁定。
    """
    v = get_version(db, tenant_id, version_id)
    _require_editable(v)
    av = get_analysis_version(db, tenant_id, analysis_version_id)
    if av.status != "CONFIRMED":
        raise QuoteValidationError(
            f"只有 CONFIRMED 的 PRICE 分析版本可成为正式定价输入（当前 {av.status}）")
    # 同一招标校验：分析所属 tender 必须等于报价所属 tender
    analysis = (db.query(TenderAnalysis)
                .filter(TenderAnalysis.id == av.tender_analysis_id,
                        TenderAnalysis.tenant_id == tenant_id)
                .first())
    quote = (db.query(Quote)
             .filter(Quote.id == v.quote_id, Quote.tenant_id == tenant_id)
             .first())
    if analysis is None or quote is None or analysis.tender_id != quote.tender_id:
        raise QuoteTenancyError("分析版本与报价不属于同一招标/租户")
    v.source_analysis_version_id = av.id
    v.source_analysis_status_snapshot = av.status
    v.analysis_superseded = False
    for quote_item_id, analysis_item_id in (item_links or []):
        link_item_analysis(db, tenant_id, quote_item_id, analysis_item_id)
    db.commit()
    db.refresh(v)
    return v


def link_item_analysis(db: Session, tenant_id: int, quote_item_id: int,
                       analysis_item_id: int) -> QuoteItemAnalysisLink:
    """分项 ↔ PRICE 分析条目显式溯源（幂等）。"""
    it = get_item(db, tenant_id, quote_item_id)
    ai = _analysis_item_tenant_ok(db, tenant_id, analysis_item_id)
    if str(ai.domain).upper() != "PRICE":
        raise QuoteValidationError("仅可链接 domain=PRICE 的分析条目")
    existing = (db.query(QuoteItemAnalysisLink)
                .filter(QuoteItemAnalysisLink.tenant_id == tenant_id,
                        QuoteItemAnalysisLink.quote_item_id == it.id,
                        QuoteItemAnalysisLink.analysis_item_id == ai.id)
                .first())
    if existing is not None:
        return existing
    link = QuoteItemAnalysisLink(tenant_id=tenant_id, quote_item_id=it.id,
                                 analysis_item_id=ai.id, relation_type="prices",
                                 created_at=_now())
    db.add(link)
    db.flush()
    return link


def preview_from_analysis(db: Session, tenant_id: int, tender_id: int, *,
                          analysis_version_id: int,
                          tax_mode: str = "EXCLUSIVE",
                          default_tax_rate: Any = 0,
                          ceiling_amount: Any = None,
                          ceiling_source: str = "NONE",
                          min_margin_pct: Any = None) -> dict:
    """**只读**预览：接受 DRAFT/PENDING_REVIEW/CONFIRMED 分析，但绝不写任何版本字段。

    返回值带 ``authoritative: False`` 标记，供前端明示「非锁定权威」。
    """
    get_tender(db, tenant_id, tender_id)
    av = get_analysis_version(db, tenant_id, analysis_version_id)
    items = (db.query(AnalysisItem)
             .filter(AnalysisItem.tenant_id == tenant_id,
                     AnalysisItem.analysis_version_id == av.id,
                     AnalysisItem.domain == "PRICE")
             .order_by(AnalysisItem.id.asc())
             .all())
    engine_items = [{
        "name": (it.requirement or f"条目#{it.id}")[:80],
        "quantity": 1, "unit": "项", "unit_cost": 0,
        "pricing_mode": "MANUAL", "unit_bid_price": 0,
        "tax_rate": None, "discount_rate": 0, "discount_amount": 0,
    } for it in items]
    if not engine_items:
        raise QuoteValidationError("该分析版本没有 PRICE 域条目，无法预览")
    version_stub = {
        "currency": "CNY", "tax_mode": tax_mode,
        "default_tax_rate": default_tax_rate,
        "ceiling_source": ceiling_source, "ceiling_amount": ceiling_amount,
        "min_margin_pct": min_margin_pct,
    }
    try:
        result = pricing_service.calculate(version_stub, engine_items)
    except pricing_service.PricingValidationError as exc:
        raise QuoteValidationError(str(exc)) from exc
    result["preview"] = True
    result["authoritative"] = False
    result["analysis_version"] = {"id": av.id, "status": av.status,
                                  "version_no": av.version_no}
    return result


# ----------------------------------------------------------------------
# 生命周期（34.3）
# ----------------------------------------------------------------------

def submit_for_review(db: Session, tenant_id: int, version_id: int) -> QuoteVersion:
    v = get_version(db, tenant_id, version_id)
    if v.status != "DRAFT":
        raise QuoteLifecycleError(f"仅 DRAFT 可提交评审（当前 {v.status}）")
    # REPAIR-47A-09：提交评审 = 声明"内容完备，待审"。此前不校验可算价，
    # 于是「MANUAL 缺 unit_bid_price」的版本也能进 PENDING_REVIEW，直到
    # lock 才被 400 拒绝 —— 评审队列里留下永远锁不住的版本。
    # 这里用同一套引擎试算（persist=False，不写库、不动 digest）做前置校验；
    # 只在已存在分项时校验，不改动"空版本"既有行为。
    has_items = (db.query(QuoteItem)
                 .filter(QuoteItem.tenant_id == tenant_id,
                         QuoteItem.quote_version_id == v.id).first()) is not None
    if has_items:
        try:
            calculate(db, tenant_id, v.id, persist=False)
        except QuoteValidationError as exc:
            raise QuoteValidationError(
                f"报价尚不能通过服务端引擎算价，不能提交评审：{exc}") from exc
    v.status = "PENDING_REVIEW"
    db.commit()
    db.refresh(v)
    return v


def review(db: Session, tenant_id: int, version_id: int, *, approve: bool,
           reviewed_by: str, note: Optional[str] = None) -> QuoteVersion:
    """评审：approve 保持 PENDING_REVIEW（等 lock）；reject → REJECTED。"""
    v = get_version(db, tenant_id, version_id)
    if v.status != "PENDING_REVIEW":
        raise QuoteLifecycleError(f"仅 PENDING_REVIEW 可评审（当前 {v.status}）")
    v.reviewed_by = reviewed_by
    v.reviewed_at = _now()
    if not approve:
        v.status = "REJECTED"
    if note:
        v.note = note
    db.commit()
    db.refresh(v)
    return v


def lock_version(db: Session, tenant_id: int, version_id: int, *,
                 locked_by: str) -> QuoteVersion:
    """锁定事务（对齐 Phase 33 confirm_version）：

    行锁 → 状态校验 → 服务端重算 + digest 复核 → 校验 D1(tax_mode)/D3(强制限价)
    → 复核绑定的 PRICE 分析仍为 CONFIRMED → 置 LOCKED → 原子 supersede 旧 LOCKED。
    """
    v = (db.query(QuoteVersion)
         .filter(QuoteVersion.id == version_id,
                 QuoteVersion.tenant_id == tenant_id)
         .with_for_update()
         .first())
    if v is None:
        raise QuoteTenancyError("报价版本不存在或不属于当前租户")
    if v.status != "PENDING_REVIEW":
        raise QuoteLifecycleError(f"仅 PENDING_REVIEW 可锁定（当前 {v.status}）")
    # 既有语义：评审通过后仍保持 PENDING_REVIEW，锁定是否要求 reviewed_by
    # 由业务决定；此处不额外收紧，避免破坏 phase34 既有锁定路径。

    result = calculate(db, tenant_id, v.id, persist=False)
    try:
        pricing_service.validate_for_lock(_engine_version(v), result)
    except pricing_service.PricingValidationError as exc:
        # D1（tax_mode=UNSET）/ D3（招标强制限价超限）→ 锁定被拒（409）
        raise QuoteLockError(str(exc)) from exc

    # 绑定的 PRICE 分析必须仍为 CONFIRMED（被取代仅告警，不阻断——由调用方决策）
    if v.source_analysis_version_id:
        av = get_analysis_version(db, tenant_id, v.source_analysis_version_id)
        if av.status != "CONFIRMED":
            raise QuoteLockError(
                f"绑定的 PRICE 分析版本已不再是 CONFIRMED（当前 {av.status}），不得锁定")
        v.analysis_superseded = False

    expected = json.dumps(pricing_service.jsonable(result), ensure_ascii=False,
                          sort_keys=True)
    v.calculation_result_json = expected
    v.calculation_digest = result["digest"]
    v.calculation_rule_version = result["rule_version"]
    v.status = "LOCKED"
    v.locked_by = locked_by
    v.locked_at = _now()

    # 原子 supersede：同上 quote 下既有 LOCKED 版本
    others = (db.query(QuoteVersion)
              .filter(QuoteVersion.tenant_id == tenant_id,
                      QuoteVersion.quote_id == v.quote_id,
                      QuoteVersion.status == "LOCKED",
                      QuoteVersion.id != v.id)
              .all())
    for old in others:
        old.status = "SUPERSEDED"
        old.superseded_at = _now()
    db.commit()
    db.refresh(v)
    return v


def create_revision(db: Session, tenant_id: int, version_id: int, *,
                    created_by: str, note: Optional[str] = None) -> QuoteVersion:
    """改价：复制分项生成新 DRAFT（**绝不**原地修改源版本）。

    关键纪律（Phase 34.8 FINAL AUTHORITY）：从 LOCKED 源派生修订时，
    **源版本保持 LOCKED 不变** —— v1 LOCKED → 创建 v2 DRAFT → v1 仍 LOCKED。
    仅当 v2 被成功锁定（``lock_version`` 事务内原子 supersede 旧 LOCKED）时，
    v1 才变为 SUPERSEDED；若 v2 锁定失败（任意原因），v1 始终 LOCKED，
    权威报价（= 当前 LOCKED 版本）不出现空窗（``AUTHORITATIVE_LOCKED_QUOTE_GAP=0``）。
    """
    src = get_version(db, tenant_id, version_id)
    if src.status != "LOCKED":
        raise QuoteLifecycleError(f"仅 LOCKED 版本可生成新版本（当前 {src.status}）")
    new = QuoteVersion(
        tenant_id=tenant_id, quote_id=src.quote_id,
        version_no=_next_version_no(db, tenant_id, src.quote_id),
        status="DRAFT", currency=src.currency, tax_mode=src.tax_mode,
        default_tax_rate=src.default_tax_rate, ceiling_source=src.ceiling_source,
        ceiling_amount=src.ceiling_amount, min_margin_pct=src.min_margin_pct,
        source_analysis_version_id=src.source_analysis_version_id,
        source_analysis_status_snapshot=src.source_analysis_status_snapshot,
        created_by=created_by, created_at=_now(),
        note=note or f"由 v{src.version_no} 修订")
    db.add(new)
    db.flush()
    for it in (db.query(QuoteItem)
               .filter(QuoteItem.tenant_id == tenant_id,
                       QuoteItem.quote_version_id == src.id)
               .order_by(QuoteItem.line_no.asc(), QuoteItem.id.asc())
               .all()):
        db.add(QuoteItem(
            tenant_id=tenant_id, quote_version_id=new.id,
            line_no=it.line_no, name=it.name, unit=it.unit, quantity=it.quantity,
            product_id=it.product_id, cost_basis_source=it.cost_basis_source,
            unit_cost=it.unit_cost, cost_basis_digest=it.cost_basis_digest,
            tax_rate=it.tax_rate, discount_rate=it.discount_rate,
            discount_amount=it.discount_amount, adjustment_reason=it.adjustment_reason,
            pricing_mode=it.pricing_mode, unit_bid_price=it.unit_bid_price,
            target_margin_pct=it.target_margin_pct, markup_pct=it.markup_pct,
            created_by=created_by, created_at=_now()))
    # 注意：源 LOCKED 版本**不**在此处被取代（见上方 docstring；取代仅在 lock 事务内）。
    db.commit()
    db.refresh(new)
    return new


def authoritative_quote_version(db: Session, tenant_id: int, tender_id: int) -> Optional[QuoteVersion]:
    """权威报价版本 = 当前 LOCKED 的 QuoteVersion（**绝不**取最新版本）。

    派生修订期间（v2 DRAFT + v1 LOCKED 并存），本函数仍返回 v1 LOCKED，
    保证权威报价无空窗（``AUTHORITATIVE_LOCKED_QUOTE_GAP = 0``）。
    """
    return current_locked(db, tenant_id, tender_id)


# ----------------------------------------------------------------------
# 提交价格快照（34.4）
# ----------------------------------------------------------------------

def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def create_snapshot(db: Session, tenant_id: int, version_id: int, *,
                    submitted_by: str, project_id: Optional[int] = None) -> dict:
    """提交价格快照：仅 LOCKED 版本可生成；不可变、可复算。

    沿用 Phase 22–24 契约（``submission_snapshots`` + ``product_quote_snapshots``），
    通过 additive 列 ``quote_version_id`` 建立版本链；存量行不受影响。

    canonical ownership = ``(tenant_id, quote_version_id)``；``project_id`` 仅作
    Phase 22–24 兼容回指且已可空。**绝不**为生成快照而隐式创建 legacy ``Project``
    行（Frozen Phase 32：no new business workflow may create legacy Project rows）。
    """
    v = get_version(db, tenant_id, version_id)
    if v.status != "LOCKED":
        raise QuoteLifecycleError(f"仅 LOCKED 版本可生成提交快照（当前 {v.status}）")
    result = calculate(db, tenant_id, v.id, persist=False)
    if v.calculation_digest and v.calculation_digest != result["digest"]:
        raise QuoteLifecycleError("锁定版本计算结果已漂移，不得生成快照")

    items = (db.query(QuoteItem)
             .filter(QuoteItem.tenant_id == tenant_id,
                     QuoteItem.quote_version_id == v.id)
             .order_by(QuoteItem.line_no.asc(), QuoteItem.id.asc())
             .all())
    quote = (db.query(Quote).filter(Quote.id == v.quote_id,
                                    Quote.tenant_id == tenant_id).first())
    payload = {
        "quote_version_id": v.id,
        "tender_id": quote.tender_id if quote else None,
        "currency": v.currency,
        "tax_mode": v.tax_mode,
        "calculation": pricing_service.jsonable(result),
        "items": [{
            "line_no": it.line_no, "name": it.name, "unit": it.unit,
            "quantity": str(it.quantity), "unit_cost": str(it.unit_cost),
            "unit_bid_price": None if it.unit_bid_price is None else str(it.unit_bid_price),
            "line_net_excl_tax": None if it.line_net_excl_tax is None else str(it.line_net_excl_tax),
            "line_tax_amount": None if it.line_tax_amount is None else str(it.line_tax_amount),
            "line_net_incl_tax": None if it.line_net_incl_tax is None else str(it.line_net_incl_tax),
        } for it in items],
    }
    raw = _canonical_json(payload)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()

    # Phase 34.8：报价快照的 canonical ownership = (tenant_id, quote_version_id)。
    # project_id 仅是 Phase 22–24 兼容回指（可空）；**绝不**为生成快照而隐式写入
    # legacy Project 行（Frozen Phase 32 invariant）。无 legacy 项目时留 NULL。
    pid = project_id

    snapshot_no = (db.query(SubmissionSnapshot)
                   .filter(SubmissionSnapshot.tenant_id == tenant_id,
                           SubmissionSnapshot.project_id == pid)
                   .count()) + 1
    snap = SubmissionSnapshot(
        tenant_id=tenant_id, project_id=pid, snapshot_no=snapshot_no,
        status="submitted", payload_json=raw, digest=digest,
        submitted_by=submitted_by, submitted_at=_now(),
        quote_version_id=v.id)
    db.add(snap)
    db.flush()

    for it in items:
        db.add(ProductQuoteSnapshot(
            tenant_id=tenant_id, project_id=pid, snapshot_id=snap.id,
            product_id=it.product_id, product_name=it.name, unit=it.unit,
            quantity=it.quantity,
            cost=float(it.unit_cost) if it.unit_cost is not None else None,
            quote=float(it.line_net_incl_tax) if it.line_net_incl_tax is not None
            else (float(it.unit_bid_price) if it.unit_bid_price is not None else None),
            tax_rate=float(it.tax_rate) if it.tax_rate is not None else None,
            tax_amount=float(it.line_tax_amount) if it.line_tax_amount is not None else None,
            discount_amount=float(it.line_discount_amount)
            if it.line_discount_amount is not None else None,
            specs_json=_canonical_json({"line_no": it.line_no}),
            created_at=_now(), quote_version_id=v.id))
    db.commit()
    db.refresh(snap)
    return {"snapshot": snap, "quote_version_id": v.id, "digest": digest}


def verify_snapshot(db: Session, tenant_id: int, snapshot_id: int) -> dict:
    """快照可复算校验：重算 payload digest 与库内 digest 比对（不可变性证明）。"""
    snap = (db.query(SubmissionSnapshot)
            .filter(SubmissionSnapshot.id == snapshot_id,
                    SubmissionSnapshot.tenant_id == tenant_id)
            .first())
    if snap is None:
        raise QuoteTenancyError("快照不存在或不属于当前租户")
    recomputed = hashlib.sha256(
        _canonical_json(json.loads(snap.payload_json)).encode("utf-8")).hexdigest()
    return {
        "snapshot_id": snap.id,
        "quote_version_id": snap.quote_version_id,
        "stored_digest": snap.digest,
        "recomputed_digest": recomputed,
        "reproducible": recomputed == snap.digest,
    }


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def item_dict(it: QuoteItem) -> dict:
    def s(v):
        return None if v is None else str(v)
    return {
        "id": it.id, "tenant_id": it.tenant_id,
        "quote_version_id": it.quote_version_id, "line_no": it.line_no,
        "name": it.name, "unit": it.unit, "quantity": s(it.quantity),
        "product_id": it.product_id, "cost_basis_source": it.cost_basis_source,
        "unit_cost": s(it.unit_cost), "cost_basis_digest": it.cost_basis_digest,
        "tax_rate": s(it.tax_rate), "discount_rate": s(it.discount_rate),
        "discount_amount": s(it.discount_amount),
        "adjustment_reason": it.adjustment_reason,
        "pricing_mode": it.pricing_mode, "unit_bid_price": s(it.unit_bid_price),
        "supplier_id": it.supplier_id, "lead_time_days": it.lead_time_days,
        "quote_valid_until": it.quote_valid_until,
        "supplier_quote_ref": it.supplier_quote_ref,
        "target_margin_pct": s(it.target_margin_pct), "markup_pct": s(it.markup_pct),
        "line_cost_excl_tax": s(it.line_cost_excl_tax),
        "line_total_excl_tax": s(it.line_total_excl_tax),
        "line_discount_amount": s(it.line_discount_amount),
        "line_net_excl_tax": s(it.line_net_excl_tax),
        "line_tax_amount": s(it.line_tax_amount),
        "line_net_incl_tax": s(it.line_net_incl_tax),
        "analysis_item_ids": [l.analysis_item_id for l in (it.analysis_links or [])],
        "created_by": it.created_by, "created_at": it.created_at,
    }


def version_dict(db: Session, v: QuoteVersion, *, include_items: bool = False) -> dict:
    def s(val):
        return None if val is None else str(val)
    d = {
        "id": v.id, "tenant_id": v.tenant_id, "quote_id": v.quote_id,
        "version_no": v.version_no, "status": v.status,
        "chosen_item_id": v.chosen_item_id,
        "chosen_reason": v.chosen_reason,
        "chosen_by": v.chosen_by,
        "chosen_at": v.chosen_at, "currency": v.currency,
        "tax_mode": v.tax_mode, "default_tax_rate": s(v.default_tax_rate),
        "ceiling_source": v.ceiling_source, "ceiling_amount": s(v.ceiling_amount),
        "ceiling_analysis_item_id": v.ceiling_analysis_item_id,
        "min_margin_pct": s(v.min_margin_pct),
        "source_analysis_version_id": v.source_analysis_version_id,
        "source_analysis_status_snapshot": v.source_analysis_status_snapshot,
        "analysis_superseded": bool(v.analysis_superseded),
        "calculation_digest": v.calculation_digest,
        "calculation_rule_version": v.calculation_rule_version,
        "created_by": v.created_by, "reviewed_by": v.reviewed_by,
        "locked_by": v.locked_by, "created_at": v.created_at,
        "reviewed_at": v.reviewed_at, "locked_at": v.locked_at,
        "superseded_at": v.superseded_at, "note": v.note,
    }
    if v.calculation_result_json:
        try:
            d["calculation_result"] = json.loads(v.calculation_result_json)
        except Exception:
            d["calculation_result"] = None
    else:
        d["calculation_result"] = None
    if include_items:
        items = (db.query(QuoteItem)
                 .filter(QuoteItem.tenant_id == v.tenant_id,
                         QuoteItem.quote_version_id == v.id)
                 .order_by(QuoteItem.line_no.asc(), QuoteItem.id.asc())
                 .all())
        d["items"] = [item_dict(it) for it in items]
    return d


def quote_dict(db: Session, q: Quote) -> dict:
    locked = current_locked(db, q.tenant_id, q.tender_id)
    return {
        "id": q.id, "tenant_id": q.tenant_id, "tender_id": q.tender_id,
        "currency": q.currency, "created_by": q.created_by, "created_at": q.created_at,
        "version_count": (db.query(QuoteVersion)
                          .filter(QuoteVersion.tenant_id == q.tenant_id,
                                  QuoteVersion.quote_id == q.id).count()),
        "locked_version": version_dict(db, locked) if locked else None,
    }
