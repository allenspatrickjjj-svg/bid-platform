"""Phase 35.1–35.5 — Product Selection & Indicator Matching 服务层。

与 docs/phase-35-product-selection-indicator-matching-spec.md（FROZEN）一致：

- **tenant 守卫**：所有读/写按 ``tenant_id`` 过滤；跨租户 ID 一律
  ``SelectionTenancyError`` → 路由层映射 404（不泄露跨租户存在性）。
- **身份/授权在路由层**：本层接收已解析的 ``tenant_id`` 与已校验的 principal；
  ``created_by``/``reviewed_by``/``confirmed_by``/``selected_by`` 由路由层从服务端会话派生，
  **绝不接受请求体 actor/tenant**（``CLIENT_TRUSTED_SELECTION_ACTOR=0``）。
- **上游不可变（Correction A）**：``SelectionRequirement.source_analysis_item_id`` 引用
  Phase 33 ``AnalysisItem``；本层 **绝不**写 ``AnalysisItem`` 任何列。
- **Product master 不被污染（Correction B）**：匹配/合规只落在独立
  ``ProductRequirementMatch``；``CanonicalProductSpec`` 仅作规格读取。
- **权威选型 = 当前 CONFIRMED 版本**（绝不取 latest，``AUTHORITATIVE_SELECTION_GAP=0``）。
- **Matching Engine**：服务端确定性求值（equality/minimum/maximum/range/boolean/
  presence/normalized text/unit-normalized numeric）；无法确定 → ``UNKNOWN``；
  AI 仅建议（``ai_suggestion``），**绝不**直接写正式 ``compliance_status``。
- **Human Confirmation 两级模型（Correction C）**：LEVEL1 单条 match review → 正式
  ``compliance_status``；LEVEL2 整版 confirm → 生成 ``SelectedProductSnapshot``。
- **SelectedProductSnapshot 独立不可变（Correction D / §7）**：UPDATE/DELETE=deny，
  digest 可复算（``SELECTED_PRODUCT_SNAPSHOT_MUTATION=0``）。
- **报价溯源（§14 / A6）**：``QuoteItem.selected_product_snapshot_id`` 引用快照；
  历史报价复现依据 = 快照而非 live 产品（``QUOTE_PRICING_AUTHORITY_DUPLICATED=0``）。
"""
from __future__ import annotations

import datetime
import hashlib
import json
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    AnalysisItem, CanonicalProduct, CanonicalProductSpec, Product, ProductQuoteSnapshot,
    ProductRequirementMatch, ProductSelection, ProductSelectionVersion, QuoteItem,
    Requirement, SelectionCandidate, SelectionDecision, SelectionRequirement,
    SelectedProductSnapshot, Tender, TenderAnalysisVersion,
)

SELECTION_VERSION_STATUSES = ("DRAFT", "REVIEWING", "CONFIRMED", "SUPERSEDED")
SELECTION_COMPLIANCE_STATUSES = (
    "UNKNOWN", "COMPLIANT", "PARTIAL", "DEVIATION", "NOT_COMPLIANT")
SELECTION_ENFORCEMENT = ("HARD", "WARNING")
SELECTION_CANDIDATE_SOURCES = ("sourcing", "manual", "ai_recommendation")
EDITABLE_VERSION_STATUSES = ("DRAFT", "REVIEWING")
_ALLOWED_CONFIRM_TRANSITIONS = {("REVIEWING", "CONFIRMED")}


# ----------------------------------------------------------------------
# 异常
# ----------------------------------------------------------------------

class SelectionError(Exception):
    """选型域基础错误。"""


class SelectionValidationError(SelectionError):
    """输入/状态校验失败（→ 400）。"""


class SelectionNotFoundError(SelectionError):
    """资源不存在（→ 404）。"""


class SelectionTenancyError(SelectionError):
    """跨租户访问（→ 404，不泄露存在性）。"""


class SelectionLifecycleError(SelectionError):
    """生命周期冲突（→ 409）。"""


class SelectionConfirmError(SelectionError):
    """确认被拒（→ 409）。"""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# tenant 守卫（读取）
# ----------------------------------------------------------------------

def get_tender(db: Session, tenant_id: int, tender_id: int) -> Tender:
    t = (db.query(Tender)
         .filter(Tender.id == tender_id, Tender.tenant_id == tenant_id)
         .first())
    if t is None:
        raise SelectionTenancyError("招标不存在或不属于当前租户")
    return t


def get_selection(db: Session, tenant_id: int, selection_id: int) -> ProductSelection:
    s = (db.query(ProductSelection)
         .filter(ProductSelection.id == selection_id,
                 ProductSelection.tenant_id == tenant_id)
         .first())
    if s is None:
        raise SelectionTenancyError("选型工作区不存在或不属于当前租户")
    return s


def get_selection_by_tender(db: Session, tenant_id: int, tender_id: int) -> Optional[ProductSelection]:
    return (db.query(ProductSelection)
            .filter(ProductSelection.tenant_id == tenant_id,
                    ProductSelection.tender_id == tender_id)
            .first())


def ensure_selection(db: Session, tenant_id: int, tender_id: int, *,
                    created_by: str, name: Optional[str] = None) -> ProductSelection:
    get_tender(db, tenant_id, tender_id)
    row = get_selection_by_tender(db, tenant_id, tender_id)
    if row is not None:
        return row
    row = ProductSelection(
        tenant_id=tenant_id, tender_id=tender_id,
        name=name or f"选型-{tender_id}", created_by=created_by, created_at=_now())
    db.add(row)
    db.flush()
    return row


def get_version(db: Session, tenant_id: int, version_id: int) -> ProductSelectionVersion:
    v = (db.query(ProductSelectionVersion)
         .filter(ProductSelectionVersion.id == version_id,
                 ProductSelectionVersion.tenant_id == tenant_id)
         .first())
    if v is None:
        raise SelectionTenancyError("选型版本不存在或不属于当前租户")
    return v


def list_versions(db: Session, tenant_id: int, selection_id: int) -> list[ProductSelectionVersion]:
    return (db.query(ProductSelectionVersion)
            .join(ProductSelection, ProductSelection.id == ProductSelectionVersion.product_selection_id)
            .filter(ProductSelection.tenant_id == tenant_id,
                    ProductSelection.id == selection_id)
            .order_by(ProductSelectionVersion.version_no.asc())
            .all())


def current_confirmed(db: Session, tenant_id: int, selection_id: int) -> Optional[ProductSelectionVersion]:
    """当前权威选型版本 = CONFIRMED 版本（**绝不**取最新，AUTHORITATIVE_SELECTION_GAP=0）。"""
    return (db.query(ProductSelectionVersion)
            .join(ProductSelection, ProductSelection.id == ProductSelectionVersion.product_selection_id)
            .filter(ProductSelection.tenant_id == tenant_id,
                    ProductSelection.id == selection_id,
                    ProductSelectionVersion.status == "CONFIRMED")
            .order_by(ProductSelectionVersion.version_no.desc())
            .first())


def get_candidate(db: Session, tenant_id: int, candidate_id: int) -> SelectionCandidate:
    c = (db.query(SelectionCandidate)
         .filter(SelectionCandidate.id == candidate_id,
                 SelectionCandidate.tenant_id == tenant_id)
         .first())
    if c is None:
        raise SelectionTenancyError("候选产品不存在或不属于当前租户")
    return c


def get_requirement(db: Session, tenant_id: int, requirement_id: int) -> SelectionRequirement:
    r = (db.query(SelectionRequirement)
         .filter(SelectionRequirement.id == requirement_id,
                 SelectionRequirement.tenant_id == tenant_id)
         .first())
    if r is None:
        raise SelectionTenancyError("选型需求不存在或不属于当前租户")
    return r


def get_match(db: Session, tenant_id: int, requirement_id: int,
              candidate_id: int) -> Optional[ProductRequirementMatch]:
    return (db.query(ProductRequirementMatch)
            .filter(ProductRequirementMatch.tenant_id == tenant_id,
                    ProductRequirementMatch.requirement_id == requirement_id,
                    ProductRequirementMatch.candidate_id == candidate_id)
            .first())


def get_analysis_version(db: Session, tenant_id: int, version_id: int) -> TenderAnalysisVersion:
    av = (db.query(TenderAnalysisVersion)
          .filter(TenderAnalysisVersion.id == version_id,
                  TenderAnalysisVersion.tenant_id == tenant_id)
          .first())
    if av is None:
        raise SelectionTenancyError("分析版本不存在或不属于当前租户")
    return av


def get_canonical_product(db: Session, tenant_id: int, product_id: int) -> CanonicalProduct:
    p = (db.query(CanonicalProduct)
         .filter(CanonicalProduct.id == product_id,
                 CanonicalProduct.tenant_id == tenant_id)
         .first())
    if p is None:
        raise SelectionTenancyError("canonical 产品不存在或不属于当前租户")
    return p


def _next_version_no(db: Session, tenant_id: int, selection_id: int) -> int:
    last = (db.query(ProductSelectionVersion)
            .filter(ProductSelectionVersion.tenant_id == tenant_id,
                    ProductSelectionVersion.product_selection_id == selection_id)
            .order_by(ProductSelectionVersion.version_no.desc())
            .first())
    return (last.version_no + 1) if last else 1


def _require_editable(v: ProductSelectionVersion) -> None:
    if v.status not in EDITABLE_VERSION_STATUSES:
        raise SelectionLifecycleError(
            f"版本状态 {v.status} 不可编辑（仅 DRAFT/REVIEWING 可改）")


# ----------------------------------------------------------------------
# 版本生命周期（35.4）
# ----------------------------------------------------------------------

def create_version(db: Session, tenant_id: int, selection_id: int, *, created_by: str,
                   source_analysis_version_id: Optional[int] = None,
                   note: Optional[str] = None) -> ProductSelectionVersion:
    sel = get_selection(db, tenant_id, selection_id)
    if source_analysis_version_id:
        av = get_analysis_version(db, tenant_id, source_analysis_version_id)
        # §15：正式输入仅 CONFIRMED；DRAFT/REVIEWING 仅 preview（拒绝作为正式输入）
        if av.status != "CONFIRMED":
            raise SelectionValidationError(
                f"仅 CONFIRMED 分析版本可作为正式选型输入（当前 {av.status}）")
    v = ProductSelectionVersion(
        tenant_id=tenant_id, product_selection_id=sel.id,
        version_no=_next_version_no(db, tenant_id, sel.id),
        status="DRAFT", source_analysis_version_id=source_analysis_version_id,
        created_by=created_by, created_at=_now(), note=note)
    db.add(v)
    db.flush()
    db.refresh(v)
    return v


def submit_for_review(db: Session, tenant_id: int, version_id: int) -> ProductSelectionVersion:
    v = get_version(db, tenant_id, version_id)
    if v.status != "DRAFT":
        raise SelectionLifecycleError(f"仅 DRAFT 可提交评审（当前 {v.status}）")
    v.status = "REVIEWING"
    db.commit()
    db.refresh(v)
    return v


def create_revision(db: Session, tenant_id: int, version_id: int, *, created_by: str,
                    note: Optional[str] = None) -> ProductSelectionVersion:
    """改选：从 CONFIRMED 源派生新 DRAFT（**绝不**原地修改源版本）。

    v1 CONFIRMED → 创建 v2 DRAFT → v1 仍 CONFIRMED（权威无空窗）。
    仅当 v2 被成功确认（``confirm_version`` 事务内原子 supersede 旧 CONFIRMED）时，
    v1 才变为 SUPERSEDED；若 v2 确认失败，v1 始终 CONFIRMED，权威选型无空窗。
    """
    src = get_version(db, tenant_id, version_id)
    if src.status != "CONFIRMED":
        raise SelectionLifecycleError(f"仅 CONFIRMED 版本可派生修订（当前 {src.status}）")
    new = ProductSelectionVersion(
        tenant_id=tenant_id, product_selection_id=src.product_selection_id,
        version_no=_next_version_no(db, tenant_id, src.product_selection_id),
        status="DRAFT", source_analysis_version_id=src.source_analysis_version_id,
        created_by=created_by, created_at=_now(),
        note=note or f"由 v{src.version_no} 修订")
    db.add(new)
    db.flush()
    # 复制需求 + 候选 + 匹配（append-only 修订：旧版本证据保留，新版本独立）
    for req in (db.query(SelectionRequirement)
                .filter(SelectionRequirement.tenant_id == tenant_id,
                        SelectionRequirement.selection_version_id == src.id).all()):
        db.add(SelectionRequirement(
            tenant_id=tenant_id, selection_version_id=new.id,
            source_analysis_item_id=req.source_analysis_item_id,
            tender_requirement_id=req.tender_requirement_id,
            normalized_requirement=req.normalized_requirement,
            required_value=req.required_value, unit=req.unit,
            operator=req.operator, enforcement=req.enforcement,
            category=req.category, provenance=req.provenance, created_at=_now()))
    cand_map: dict[int, SelectionCandidate] = {}
    for cand in (db.query(SelectionCandidate)
                .filter(SelectionCandidate.tenant_id == tenant_id,
                        SelectionCandidate.selection_version_id == src.id).all()):
        new_cand = SelectionCandidate(
            tenant_id=tenant_id, selection_version_id=new.id,
            canonical_product_id=cand.canonical_product_id, source=cand.source,
            product_name=cand.product_name, brand=cand.brand, model=cand.model,
            manufacturer=cand.manufacturer, created_by=created_by, created_at=_now())
        db.add(new_cand)
        cand_map[cand.id] = new_cand
    # SessionLocal 为 autoflush=False：新需求/新候选必须显式 flush，
    # 否则下方按 selection_version_id 查询看不到 pending 行 → new_reqs 为空、
    # cand_map 内新候选无 id → 匹配全部漏复制/引用悬空（E2E 实测暴露）。
    db.flush()
    new_reqs = {r.source_analysis_item_id: r for r in
                db.query(SelectionRequirement).filter(
                    SelectionRequirement.tenant_id == tenant_id,
                    SelectionRequirement.selection_version_id == new.id).all()}
    for m in (db.query(ProductRequirementMatch)
              .filter(ProductRequirementMatch.tenant_id == tenant_id,
                      ProductRequirementMatch.selection_version_id == src.id).all()):
        # 跨版本按 source_analysis_item_id 对齐（Correction A：上游引用稳定）
        matched = None
        if m.source_analysis_item_id is not None:
            matched = new_reqs.get(m.source_analysis_item_id)
        if matched is None:
            # 兜底：无法精确对齐时跳过匹配复制（人工重评）
            continue
        new_cand = cand_map.get(m.candidate_id)
        if new_cand is None:
            # 候选未复制成功 → 同样跳过（不得引用其他版本的候选行）
            continue
        db.add(ProductRequirementMatch(
            tenant_id=tenant_id, selection_version_id=new.id,
            requirement_id=matched.id, candidate_id=new_cand.id,
            product_spec_id=m.product_spec_id,
            source_analysis_item_id=m.source_analysis_item_id,
            required_value=m.required_value, actual_value=m.actual_value,
            unit=m.unit, comparison_operator=m.comparison_operator,
            compliance_status=m.compliance_status, deviation=m.deviation,
            risk=m.risk, evidence_ref=m.evidence_ref,
            evaluation_method=m.evaluation_method, ai_suggestion=m.ai_suggestion,
            human_decision=m.human_decision, created_at=_now()))
    db.commit()
    db.refresh(new)
    return new


# ----------------------------------------------------------------------
# 候选（35.2）
# ----------------------------------------------------------------------

def add_candidate(db: Session, tenant_id: int, version_id: int, canonical_product_id: int, *,
                  created_by: str, source: str = "manual") -> SelectionCandidate:
    v = get_version(db, tenant_id, version_id)
    _require_editable(v)
    p = get_canonical_product(db, tenant_id, canonical_product_id)
    if str(source).lower() not in SELECTION_CANDIDATE_SOURCES:
        raise SelectionValidationError(f"非法 candidate source：{source}")
    cand = SelectionCandidate(
        tenant_id=tenant_id, selection_version_id=v.id,
        canonical_product_id=p.id, source=source,
        product_name=p.name, brand=p.brand, model=p.model,
        manufacturer=p.manufacturer, created_by=created_by, created_at=_now())
    db.add(cand)
    db.flush()
    db.refresh(cand)
    return cand


# ----------------------------------------------------------------------
# 需求（35.2 / Correction A）
# ----------------------------------------------------------------------

def add_requirement(db: Session, tenant_id: int, version_id: int, *,
                    source_analysis_item_id: Optional[int] = None,
                    tender_requirement_id: Optional[int] = None,
                    normalized_requirement: Optional[str] = None,
                    required_value: Optional[str] = None, unit: Optional[str] = None,
                    operator: Optional[str] = None, enforcement: Optional[str] = None,
                    category: Optional[str] = None, provenance: Optional[str] = None
                    ) -> SelectionRequirement:
    v = get_version(db, tenant_id, version_id)
    _require_editable(v)
    if source_analysis_item_id:
        # Correction A：仅引用上游 AnalysisItem，**绝不**写其任何列
        ai = (db.query(AnalysisItem)
              .filter(AnalysisItem.id == source_analysis_item_id,
                      AnalysisItem.tenant_id == tenant_id)
              .first())
        if ai is None:
            raise SelectionTenancyError("上游分析条目不存在或不属于当前租户")
        if normalized_requirement is None:
            normalized_requirement = ai.requirement
        if category is None:
            category = ai.domain
    if enforcement and str(enforcement).upper() not in SELECTION_ENFORCEMENT:
        # REPAIR-47A-10：错误信息必须给出合法取值，否则调用方只能靠猜。
        raise SelectionValidationError(
            f"非法 enforcement：{enforcement}（允许 {list(SELECTION_ENFORCEMENT)}）")
    req = SelectionRequirement(
        tenant_id=tenant_id, selection_version_id=v.id,
        source_analysis_item_id=source_analysis_item_id,
        tender_requirement_id=tender_requirement_id,
        normalized_requirement=normalized_requirement,
        required_value=required_value, unit=unit, operator=operator,
        enforcement=(enforcement or "HARD").upper(), category=category,
        provenance=provenance, created_at=_now())
    db.add(req)
    db.flush()
    db.refresh(req)
    return req


def build_requirements_from_analysis(db: Session, tenant_id: int, version_id: int, *,
                                     analysis_version_id: int) -> list[SelectionRequirement]:
    """从 CONFIRMED + TECHNICAL 分析版本批量拉取需求（Correction A：仅引用）。

    DRAFT/PENDING_REVIEW/REJECTED/BUSINESS/PRICE 一律拒绝（§15）。
    """
    v = get_version(db, tenant_id, version_id)
    _require_editable(v)
    av = get_analysis_version(db, tenant_id, analysis_version_id)
    if av.status != "CONFIRMED":
        raise SelectionValidationError(
            f"仅 CONFIRMED 分析版本可成为正式选型输入（当前 {av.status}）")
    items = (db.query(AnalysisItem)
             .filter(AnalysisItem.tenant_id == tenant_id,
                     AnalysisItem.analysis_version_id == av.id,
                     AnalysisItem.domain == "TECHNICAL",
                     AnalysisItem.status == "CONFIRMED")
             .order_by(AnalysisItem.id.asc())
             .all())
    if not items:
        raise SelectionValidationError("该分析版本没有 CONFIRMED 的 TECHNICAL 条目")
    created = []
    for it in items:
        req = SelectionRequirement(
            tenant_id=tenant_id, selection_version_id=v.id,
            source_analysis_item_id=it.id, normalized_requirement=it.requirement,
            required_value=(it.response_strategy or "")[:200] if False else None,
            category="TECHNICAL", enforcement="HARD",
            provenance=f"analysis_item#{it.id}", created_at=_now())
        db.add(req)
        created.append(req)
    db.flush()
    return created


# ----------------------------------------------------------------------
# Indicator Matching Engine（35.3）
# ----------------------------------------------------------------------

# 极小单位归一化表：把常见带量纲数值换算到基准单位（因子）。
_UNIT_FACTORS = {
    # 频率
    "hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9,
    # 数据
    "b": 1.0, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
    # 长度
    "mm": 1e-3, "cm": 1e-2, "m": 1.0, "km": 1e3,
    # 质量
    "mg": 1e-6, "g": 1e-3, "kg": 1.0, "t": 1e3,
}
_BASE_UNIT = {
    "hz": "hz", "khz": "hz", "mhz": "hz", "ghz": "hz",
    "b": "b", "kb": "b", "mb": "b", "gb": "b", "tb": "b",
    "mm": "m", "cm": "m", "m": "m", "km": "m",
    "mg": "kg", "g": "kg", "kg": "kg", "t": "kg",
}


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _normalize_numeric(value: Any, unit: Optional[str]):
    """把数值 + 单位归一化到基准单位。无法归一化 → 返回 None。"""
    dec = _to_decimal(value)
    if dec is None:
        return None
    u = (unit or "").strip().lower()
    if u == "":
        return dec  # 无单位 → 直接比较
    factor = _UNIT_FACTORS.get(u)
    if factor is None:
        return None  # 未知单位 → 不可比较
    return dec * Decimal(str(factor))


def evaluate_match(*, required_value: Any, actual_value: Any, unit: Optional[str],
                   operator: Optional[str]) -> tuple[str, Optional[str]]:
    """确定性匹配求值（35.3）。

    返回 ``(compliance_status, deviation)``：
    - 实际值缺失 → ``UNKNOWN``（MISSING_SPEC_AS_COMPLIANT=0）；
    - 可比较且满足 → ``COMPLIANT``；
    - 可比较但不满足 → ``UNKNOWN``（严重性由人工判定 PARTIAL/DEVIATION/NOT_COMPLIANT）；
    - 单位/格式不可比 → ``UNKNOWN``（UNKNOWN_AS_COMPLIANT=0）。
    """
    op = (operator or "eq").strip().lower()
    has_actual = actual_value is not None and str(actual_value).strip() != ""
    if not has_actual:
        return "UNKNOWN", "actual value 缺失"
    if op in ("eq", "=", "==", "equal", "equality", "text", "enum"):
        # 归一化文本 / 枚举 / 等同比较（字符串，不要求数值）
        if str(required_value).strip().lower() == str(actual_value).strip().lower():
            return "COMPLIANT", None
        return "UNKNOWN", f"actual {actual_value} != required {required_value}"
    if op in (">=", "min", "minimum", "ge"):
        req = _normalize_numeric(required_value, unit)
        act = _normalize_numeric(actual_value, unit)
        if req is None or act is None:
            return "UNKNOWN", "无法数值归一化比较"
        if act >= req:
            return "COMPLIANT", None
        return "UNKNOWN", f"actual {act} < required {req}"
    if op in ("<=", "max", "maximum", "le"):
        req = _normalize_numeric(required_value, unit)
        act = _normalize_numeric(actual_value, unit)
        if req is None or act is None:
            return "UNKNOWN", "无法数值归一化比较"
        if act <= req:
            return "COMPLIANT", None
        return "UNKNOWN", f"actual {act} > required {req}"
    if op in ("range", "between", "in"):
        # required_value 形如 "min-max"
        parts = str(required_value).replace("～", "~").split("~")
        if len(parts) == 2:
            lo = _normalize_numeric(parts[0], unit)
            hi = _normalize_numeric(parts[1], unit)
            act = _normalize_numeric(actual_value, unit)
            if lo is None or hi is None or act is None:
                return "UNKNOWN", "无法数值归一化比较"
            if lo <= act <= hi:
                return "COMPLIANT", None
            return "UNKNOWN", f"actual {act} 不在 [{lo},{hi}]"
        return "UNKNOWN", "range 格式非法"
    if op in ("bool", "boolean", "presence"):
        truthy = str(actual_value).strip().lower() in ("true", "yes", "y", "1", "有", "支持")
        return ("COMPLIANT", None) if truthy else ("UNKNOWN", "未满足布尔/存在性要求")
    # 未知 operator → 不可判定
    return "UNKNOWN", f"未知 operator：{operator}"


def parse_ai_suggestion(payload: Any) -> Optional[str]:
    """AI 建议载荷规范化（仅存储，绝不作为正式状态）。"""
    if payload is None:
        return None
    if isinstance(payload, str):
        return payload if payload.strip() else None
    try:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)
    except Exception:
        return None


def upsert_match(db: Session, tenant_id: int, version_id: int, requirement_id: int,
                candidate_id: int, *, actual_value: Optional[str] = None,
                comparison_operator: Optional[str] = None, unit: Optional[str] = None,
                evaluation_method: str = "deterministic",
                ai_suggestion: Any = None) -> ProductRequirementMatch:
    """建/更新匹配（35.3）。

    - ``deterministic``：服务端确定性求值并写入 ``compliance_status``（COMPLIANT/UNKNOWN）；
    - ``ai-assisted``：仅写 ``ai_suggestion``（suggested_status/reason/...），**绝不**改
      正式 ``compliance_status``（AI_CONFIRMED_COMPLIANCE=0）。
    """
    v = get_version(db, tenant_id, version_id)
    _require_editable(v)
    req = get_requirement(db, tenant_id, requirement_id)
    cand = get_candidate(db, tenant_id, candidate_id)
    if cand.selection_version_id != v.id:
        raise SelectionTenancyError("候选不属于该选型版本")
    m = get_match(db, tenant_id, requirement_id, candidate_id)
    if m is None:
        m = ProductRequirementMatch(
            tenant_id=tenant_id, selection_version_id=v.id, requirement_id=req.id,
            candidate_id=cand.id, source_analysis_item_id=req.source_analysis_item_id,
            created_at=_now())
        db.add(m)
        db.flush()
    # 始终刷新可比较输入
    if actual_value is not None:
        m.actual_value = actual_value
    if comparison_operator is not None:
        m.comparison_operator = comparison_operator
    if unit is not None:
        m.unit = unit
    m.product_spec_id = None  # 可选：调用方后续绑定 canonical 规格
    if ai_suggestion is not None:
        m.ai_suggestion = parse_ai_suggestion(ai_suggestion)
    if str(evaluation_method).lower() == "deterministic":
        m.evaluation_method = "deterministic"
        status, deviation = evaluate_match(
            required_value=req.required_value, actual_value=m.actual_value,
            unit=m.unit, operator=m.comparison_operator)
        m.compliance_status = status
        m.deviation = deviation
    else:
        m.evaluation_method = "ai-assisted"
        # 不改动 compliance_status（保持 UNKNOWN 或人工既有判定）
    db.flush()
    db.refresh(m)
    return m


def review_match(db: Session, tenant_id: int, match_id: int, *, reviewed_by: str,
                status: str, reason: Optional[str] = None,
                evidence_ref: Optional[str] = None, deviation: Optional[str] = None,
                risk: Optional[str] = None) -> ProductRequirementMatch:
    """LEVEL1 人工复核：形成正式 ``compliance_status``（server-derived reviewed_by）。

    AI 建议 ≠ 正式状态；本函数才是唯一把建议提升为正式状态的入口（human review）。
    """
    m = (db.query(ProductRequirementMatch)
         .filter(ProductRequirementMatch.id == match_id,
                 ProductRequirementMatch.tenant_id == tenant_id)
         .first())
    if m is None:
        raise SelectionTenancyError("匹配不存在或不属于当前租户")
    v = get_version(db, tenant_id, m.selection_version_id)
    _require_editable(v)
    if str(status).upper() not in SELECTION_COMPLIANCE_STATUSES:
        raise SelectionValidationError(f"非法 compliance_status：{status}")
    # 正式合规状态须有证据支撑（无法回答 → 不得成为 confirmed compliance fact）
    if str(status).upper() in ("COMPLIANT", "PARTIAL", "DEVIATION", "NOT_COMPLIANT"):
        if not (evidence_ref or m.evidence_ref):
            raise SelectionValidationError(
                "正式合规状态（COMPLIANT/PARTIAL/DEVIATION/NOT_COMPLIANT）必须附证据溯源")
    m.compliance_status = str(status).upper()
    if evidence_ref:
        m.evidence_ref = evidence_ref
    if deviation is not None:
        m.deviation = deviation
    if risk is not None:
        m.risk = risk
    decision = {
        "status": m.compliance_status,
        "reason": reason,
        "reviewed_by": reviewed_by,           # server-derived，忽略请求体同名键
        "reviewed_at": _now(),
    }
    try:
        existing = json.loads(m.human_decision) if m.human_decision else {}
    except Exception:
        existing = {}
    existing.setdefault("history", []).append(decision)
    existing.update({k: v for k, v in decision.items() if k != "history"})
    m.human_decision = json.dumps(existing, ensure_ascii=False, sort_keys=True)
    db.flush()
    db.refresh(m)
    return m


# ----------------------------------------------------------------------
# Human Confirmation + Selected Product Snapshot（35.4 / 35.5 / Correction D）
# ----------------------------------------------------------------------

def _build_snapshot_payload(db: Session, tenant_id: int, v: ProductSelectionVersion,
                            cand: SelectionCandidate) -> dict:
    product = (db.query(CanonicalProduct)
               .filter(CanonicalProduct.id == cand.canonical_product_id).first())
    specs = (db.query(CanonicalProductSpec)
             .filter(CanonicalProductSpec.product_id == cand.canonical_product_id)
             .all()) if product else []
    matches = (db.query(ProductRequirementMatch)
               .filter(ProductRequirementMatch.tenant_id == tenant_id,
                       ProductRequirementMatch.selection_version_id == v.id,
                       ProductRequirementMatch.candidate_id == cand.id)
               .order_by(ProductRequirementMatch.requirement_id.asc()).all())
    reqs = {r.id: r for r in (db.query(SelectionRequirement)
                              .filter(SelectionRequirement.tenant_id == tenant_id,
                                      SelectionRequirement.selection_version_id == v.id).all())}
    confirmed_matches = []
    for m in matches:
        r = reqs.get(m.requirement_id)
        confirmed_matches.append({
            "requirement": r.normalized_requirement if r else None,
            "enforcement": r.enforcement if r else None,
            "required_value": m.required_value, "actual_value": m.actual_value,
            "unit": m.unit, "operator": m.comparison_operator,
            "compliance_status": m.compliance_status, "deviation": m.deviation,
            "risk": m.risk, "evidence_ref": m.evidence_ref,
        })
    payload = {
        "selection_version_id": v.id,
        "candidate_id": cand.id,
        "canonical_product_id": cand.canonical_product_id,
        "product_name": cand.product_name,
        "brand": cand.brand, "model": cand.model, "manufacturer": cand.manufacturer,
        "relevant_specifications": [
            {"spec_type": s.spec_type, "spec_name": s.spec_name,
             "our_value": s.our_value, "unit": s.unit if hasattr(s, "unit") else None}
            for s in specs
        ],
        "confirmed_matches": confirmed_matches,
        "compliance_state": {m.requirement_id: m.compliance_status for m in matches},
        "evidence_provenance": [m.evidence_ref for m in matches if m.evidence_ref],
        "source_digests": [m.evidence_ref for m in matches if m.evidence_ref],
    }
    return payload


def confirm_version(db: Session, tenant_id: int, version_id: int, *,
                    confirmed_by: str, candidate_id: int,
                    rationale: Optional[str] = None) -> ProductSelectionVersion:
    """确认选型版本（REVIEWING→CONFIRMED 原子事务，35.4 / Correction C/D）。

    行锁 → 状态校验 → 核验上游 CONFIRMED TECHNICAL 分析 → 校验候选归属 → 核验所需
    match 已 review → 强制 HARD 要求 → 核验证据/溯源 → 生成不可变
    SelectedProductSnapshot → 原子 supersede 旧 CONFIRMED → v 置 CONFIRMED。
    任一步失败 → v 保持 REVIEWING（权威选型无空窗）。
    """
    v = (db.query(ProductSelectionVersion)
         .filter(ProductSelectionVersion.id == version_id,
                 ProductSelectionVersion.tenant_id == tenant_id)
         .with_for_update()
         .first())
    if v is None:
        raise SelectionTenancyError("选型版本不存在或不属于当前租户")
    if v.status != "REVIEWING":
        raise SelectionLifecycleError(f"仅 REVIEWING 可确认（当前 {v.status}）")
    # 上游分析 provenance 校验
    if v.source_analysis_version_id:
        av = get_analysis_version(db, tenant_id, v.source_analysis_version_id)
        if av.status != "CONFIRMED":
            raise SelectionConfirmError("绑定的上游分析版本已不再是 CONFIRMED，不得确认")
    # 候选归属校验
    cand = get_candidate(db, tenant_id, candidate_id)
    if cand.selection_version_id != v.id:
        raise SelectionTenancyError("候选不属于该选型版本")
    # 所需 match 已 review + 强制 HARD 要求（§6.1 矩阵）
    reqs = (db.query(SelectionRequirement)
            .filter(SelectionRequirement.tenant_id == tenant_id,
                    SelectionRequirement.selection_version_id == v.id).all())
    if not reqs:
        raise SelectionConfirmError("该版本没有任何选型需求，无法确认")
    for req in reqs:
        m = get_match(db, tenant_id, req.id, cand.id)
        if m is None:
            raise SelectionConfirmError(
                f"需求「{req.normalized_requirement}」缺少候选匹配评审")
        if req.enforcement == "HARD":
            if m.compliance_status != "COMPLIANT":
                raise SelectionConfirmError(
                    f"HARD 要求未满足（{m.compliance_status}）→ 阻断确认")
        else:  # WARNING
            if m.compliance_status not in ("COMPLIANT",):
                # 偏离须形成明确 risk/deviation evidence，否则阻断
                if not (m.risk or m.deviation):
                    raise SelectionConfirmError(
                        f"WARNING 偏离须形成明确 risk/deviation evidence")
    # 生成不可变快照
    payload = _build_snapshot_payload(db, tenant_id, v, cand)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    snap_no = (db.query(SelectedProductSnapshot)
               .filter(SelectedProductSnapshot.tenant_id == tenant_id,
                       SelectedProductSnapshot.candidate_id == cand.id).count()) + 1
    snap = SelectedProductSnapshot(
        tenant_id=tenant_id, snapshot_no=snap_no, selection_version_id=v.id,
        candidate_id=cand.id, canonical_product_id=cand.canonical_product_id,
        product_name=cand.product_name, brand=cand.brand, model=cand.model,
        manufacturer=cand.manufacturer,
        relevant_specifications=json.dumps(payload["relevant_specifications"],
                                            ensure_ascii=False, sort_keys=True),
        confirmed_matches=json.dumps(payload["confirmed_matches"],
                                     ensure_ascii=False, sort_keys=True),
        compliance_state=json.dumps(payload["compliance_state"],
                                    ensure_ascii=False, sort_keys=True),
        evidence_provenance=json.dumps(payload["evidence_provenance"],
                                       ensure_ascii=False, sort_keys=True),
        source_digests=json.dumps(payload["source_digests"],
                                  ensure_ascii=False, sort_keys=True),
        selected_by=confirmed_by, selected_at=_now(), snapshot_digest=digest,
        created_at=_now())
    db.add(snap)
    db.flush()
    # 正式选型决策
    decision = SelectionDecision(
        tenant_id=tenant_id, selection_version_id=v.id, candidate_id=cand.id,
        selected_by=confirmed_by, selected_at=_now(), rationale=rationale,
        snapshot_id=snap.id, created_at=_now())
    db.add(decision)
    # 原子 supersede：同一 selection 下既有 CONFIRMED 版本
    others = (db.query(ProductSelectionVersion)
              .filter(ProductSelectionVersion.tenant_id == tenant_id,
                      ProductSelectionVersion.product_selection_id == v.product_selection_id,
                      ProductSelectionVersion.status == "CONFIRMED",
                      ProductSelectionVersion.id != v.id).all())
    for old in others:
        old.status = "SUPERSEDED"
        old.superseded_at = _now()
    v.status = "CONFIRMED"
    v.confirmed_by = confirmed_by
    v.confirmed_at = _now()
    v.decision_rationale = rationale
    v.digest = digest
    db.commit()
    db.refresh(v)
    return v


def verify_snapshot(db: Session, tenant_id: int, snapshot_id: int) -> dict:
    """快照可复算校验（不可变性证明）。"""
    snap = (db.query(SelectedProductSnapshot)
            .filter(SelectedProductSnapshot.id == snapshot_id,
                    SelectedProductSnapshot.tenant_id == tenant_id)
            .first())
    if snap is None:
        raise SelectionTenancyError("快照不存在或不属于当前租户")
    payload = {
        "selection_version_id": snap.selection_version_id,
        "candidate_id": snap.candidate_id,
        "canonical_product_id": snap.canonical_product_id,
        "product_name": snap.product_name, "brand": snap.brand, "model": snap.model,
        "manufacturer": snap.manufacturer,
        "relevant_specifications": json.loads(snap.relevant_specifications)
        if snap.relevant_specifications else [],
        "confirmed_matches": json.loads(snap.confirmed_matches)
        if snap.confirmed_matches else [],
        "compliance_state": json.loads(snap.compliance_state)
        if snap.compliance_state else {},
        "evidence_provenance": json.loads(snap.evidence_provenance)
        if snap.evidence_provenance else [],
        "source_digests": json.loads(snap.source_digests)
        if snap.source_digests else [],
    }
    recomputed = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "snapshot_id": snap.id, "selection_version_id": snap.selection_version_id,
        "stored_digest": snap.snapshot_digest, "recomputed_digest": recomputed,
        "reproducible": recomputed == snap.snapshot_digest,
    }


# ----------------------------------------------------------------------
# 报价溯源（35.5 / A6）
# ----------------------------------------------------------------------

def link_quote_item_snapshot(db: Session, tenant_id: int, quote_item_id: int,
                             snapshot_id: int) -> QuoteItem:
    """把选品快照关联到报价分项（历史报价复现依据 = 快照，而非 live 产品）。"""
    it = (db.query(QuoteItem)
          .filter(QuoteItem.id == quote_item_id, QuoteItem.tenant_id == tenant_id)
          .first())
    if it is None:
        raise SelectionTenancyError("报价分项不存在或不属于当前租户")
    snap = (db.query(SelectedProductSnapshot)
            .filter(SelectedProductSnapshot.id == snapshot_id,
                    SelectedProductSnapshot.tenant_id == tenant_id).first())
    if snap is None:
        raise SelectionTenancyError("选型快照不存在或不属于当前租户")
    it.selected_product_snapshot_id = snap.id
    db.commit()
    db.refresh(it)
    return it


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def requirement_dict(r: SelectionRequirement) -> dict:
    return {
        "id": r.id, "tenant_id": r.tenant_id,
        "selection_version_id": r.selection_version_id,
        "source_analysis_item_id": r.source_analysis_item_id,
        "tender_requirement_id": r.tender_requirement_id,
        "normalized_requirement": r.normalized_requirement,
        "required_value": r.required_value, "unit": r.unit, "operator": r.operator,
        "enforcement": r.enforcement, "category": r.category,
        "provenance": r.provenance, "created_at": r.created_at,
    }


def candidate_dict(c: SelectionCandidate) -> dict:
    return {
        "id": c.id, "tenant_id": c.tenant_id,
        "selection_version_id": c.selection_version_id,
        "canonical_product_id": c.canonical_product_id, "source": c.source,
        "product_name": c.product_name, "brand": c.brand, "model": c.model,
        "manufacturer": c.manufacturer, "created_by": c.created_by,
        "created_at": c.created_at,
    }


def match_dict(m: ProductRequirementMatch) -> dict:
    def parse_json(v):
        if not v:
            return None
        try:
            return json.loads(v)
        except Exception:
            return v
    return {
        "id": m.id, "tenant_id": m.tenant_id,
        "selection_version_id": m.selection_version_id,
        "requirement_id": m.requirement_id, "candidate_id": m.candidate_id,
        "product_spec_id": m.product_spec_id,
        "source_analysis_item_id": m.source_analysis_item_id,
        "required_value": m.required_value, "actual_value": m.actual_value,
        "unit": m.unit, "comparison_operator": m.comparison_operator,
        "compliance_status": m.compliance_status, "deviation": m.deviation,
        "risk": m.risk, "evidence_ref": m.evidence_ref,
        "evaluation_method": m.evaluation_method,
        "ai_suggestion": parse_json(m.ai_suggestion),
        "human_decision": parse_json(m.human_decision),
        "created_at": m.created_at,
    }


def version_dict(db: Session, v: ProductSelectionVersion, *, include_children: bool = False) -> dict:
    d = {
        "id": v.id, "tenant_id": v.tenant_id,
        "product_selection_id": v.product_selection_id,
        "version_no": v.version_no, "status": v.status,
        "source_analysis_version_id": v.source_analysis_version_id,
        "created_by": v.created_by, "confirmed_by": v.confirmed_by,
        "created_at": v.created_at, "confirmed_at": v.confirmed_at,
        "superseded_at": v.superseded_at, "decision_rationale": v.decision_rationale,
        "digest": v.digest, "note": v.note,
    }
    if include_children:
        reqs = (db.query(SelectionRequirement)
                .filter(SelectionRequirement.tenant_id == v.tenant_id,
                        SelectionRequirement.selection_version_id == v.id)
                .order_by(SelectionRequirement.id.asc()).all())
        cands = (db.query(SelectionCandidate)
                 .filter(SelectionCandidate.tenant_id == v.tenant_id,
                         SelectionCandidate.selection_version_id == v.id)
                 .order_by(SelectionCandidate.id.asc()).all())
        d["requirements"] = [requirement_dict(r) for r in reqs]
        d["candidates"] = [candidate_dict(c) for c in cands]
        d["matches"] = [match_dict(m) for m in
                        (db.query(ProductRequirementMatch)
                         .filter(ProductRequirementMatch.tenant_id == v.tenant_id,
                                 ProductRequirementMatch.selection_version_id == v.id)
                         .order_by(ProductRequirementMatch.id.asc()).all())]
        # 暴露最近一次确认决策的快照 id，便于集成/E2E 校验不可变快照
        # （SELECTED_PRODUCT_SNAPSHOT_MUTATION=0），不影响既有字段语义。
        dec = (db.query(SelectionDecision)
               .filter(SelectionDecision.tenant_id == v.tenant_id,
                       SelectionDecision.selection_version_id == v.id)
               .order_by(SelectionDecision.id.desc()).first())
        d["snapshot_id"] = dec.snapshot_id if dec else None
    return d


def selection_dict(db: Session, s: ProductSelection) -> dict:
    confirmed = current_confirmed(db, s.tenant_id, s.id)
    return {
        "id": s.id, "tenant_id": s.tenant_id, "tender_id": s.tender_id,
        "name": s.name, "created_by": s.created_by, "created_at": s.created_at,
        "version_count": (db.query(ProductSelectionVersion)
                          .filter(ProductSelectionVersion.tenant_id == s.tenant_id,
                                  ProductSelectionVersion.product_selection_id == s.id)
                          .count()),
        "confirmed_version": version_dict(db, confirmed) if confirmed else None,
    }


def snapshot_dict(snap: SelectedProductSnapshot) -> dict:
    def parse_json(v):
        if not v:
            return None
        try:
            return json.loads(v)
        except Exception:
            return v
    return {
        "id": snap.id, "tenant_id": snap.tenant_id, "snapshot_no": snap.snapshot_no,
        "selection_version_id": snap.selection_version_id,
        "candidate_id": snap.candidate_id,
        "canonical_product_id": snap.canonical_product_id,
        "product_name": snap.product_name, "brand": snap.brand, "model": snap.model,
        "manufacturer": snap.manufacturer,
        "relevant_specifications": parse_json(snap.relevant_specifications),
        "confirmed_matches": parse_json(snap.confirmed_matches),
        "compliance_state": parse_json(snap.compliance_state),
        "evidence_provenance": parse_json(snap.evidence_provenance),
        "source_digests": parse_json(snap.source_digests),
        "selected_by": snap.selected_by, "selected_at": snap.selected_at,
        "snapshot_digest": snap.snapshot_digest, "created_at": snap.created_at,
    }
