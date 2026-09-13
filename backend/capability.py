"""Phase 12.4 — Capability Matching（企业能力 → 策略）。

链路（docs/phase-12-strategy-discovery.md 12.4）：
    EnterpriseCapability（企业能力）
    → 策略 SWOT（Strength：能力优势）
    → provenance 标注 source_type=capability

**红线：AI 推断 ≠ 企业事实**
- ``evidence_type=human_fact``：企业事实能力（必须有核实人 ``verified_by``），
  可被策略消费。
- ``evidence_type=ai_inference``：AI 推断，**永不作为企业事实进入策略**
  （生成时一律跳过并计数，不静默当作事实）。

边界：
- 只做「能力 → 策略（Strength）」的确定性消费，不做 AI 生成（12.5+）；
- 不做 approval / versioning（12.5）；不碰 Agent / 确认机制。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import serialize
from enterprise import CrossTenantError, get_enterprise
from models import EnterpriseCapability, Strength
from strategy import StrategyError, get_strategy


# ----------------------------------------------------------------------
# 领域错误 / 枚举
# ----------------------------------------------------------------------

class CapabilityError(StrategyError):
    """企业能力域错误（继承 StrategyError，路由统一映射 400）。"""


CAPABILITY_CATEGORIES = {
    "qualification", "performance", "technical",
    "service", "manpower", "financial",
}
EVIDENCE_TYPES = {"human_fact", "ai_inference"}

CAPABILITY_REF_PREFIX = "能力#"


# ----------------------------------------------------------------------
# 企业能力 CRUD
# ----------------------------------------------------------------------

def create_capability(db: Session, tenant_id: int, enterprise_id: int, name: str,
                      category: str = "qualification", level: str = "",
                      valid_until: str = "", evidence_ref: str = "",
                      evidence_type: str = "human_fact",
                      verified_by: str = "") -> EnterpriseCapability:
    """登记一条企业能力。

    - ``human_fact`` 必须携带核实人（``verified_by``），否则拒绝——
      防止「未核实的能力」被当作企业事实。
    - ``ai_inference`` 允许创建（记录推断本身），但**禁止进入策略**。
    """
    name = (name or "").strip()
    if not name:
        raise CapabilityError("能力名称不能为空")
    if category not in CAPABILITY_CATEGORIES:
        raise CapabilityError(f"非法能力类别: {category}")
    if evidence_type not in EVIDENCE_TYPES:
        raise CapabilityError(f"非法证据类型: {evidence_type}（可选 human_fact / ai_inference）")
    verified_by = (verified_by or "").strip()
    if evidence_type == "human_fact" and not verified_by:
        raise CapabilityError("事实能力（human_fact）必须指定核实人 verified_by")

    ent = get_enterprise(db, enterprise_id)
    if ent.tenant_id != tenant_id:
        raise CrossTenantError("企业不属于指定租户，拒绝跨租户登记能力")

    cap = EnterpriseCapability(
        tenant_id=tenant_id, enterprise_id=enterprise_id, name=name,
        category=category, level=level or "", valid_until=valid_until or "",
        evidence_ref=evidence_ref or "", evidence_type=evidence_type,
        verified_by=verified_by or "",
        verified_at=_now() if (evidence_type == "human_fact" and verified_by) else "",
    )
    db.add(cap)
    db.commit()
    db.refresh(cap)
    return cap


def list_capabilities(db: Session, tenant_id: int,
                      enterprise_id: int | None = None,
                      evidence_type: str | None = None) -> list[EnterpriseCapability]:
    q = db.query(EnterpriseCapability).filter(EnterpriseCapability.tenant_id == tenant_id)
    if enterprise_id is not None:
        q = q.filter(EnterpriseCapability.enterprise_id == enterprise_id)
    if evidence_type is not None:
        q = q.filter(EnterpriseCapability.evidence_type == evidence_type)
    return q.order_by(EnterpriseCapability.id).all()


# ----------------------------------------------------------------------
# 能力 → 策略（确定性消费，仅事实能力）
# ----------------------------------------------------------------------

def generate_strengths_from_capabilities(db: Session, tenant_id: int, strategy_id: int,
                                         enterprise_id: int | None = None,
                                         created_by: str = "") -> dict:
    """把**已核实的事实能力**作为「优势」写入策略 SWOT。

    - `evidence_type=ai_inference` 一律跳过（``skipped_inference`` 计数），
      绝不作为企业事实进入策略。
    - 已由能力生成过的条目不重复（按 ``source_ref="能力#{id} {name}"`` 判定）。
    """
    _assert_strategy_tenant(db, tenant_id, strategy_id)
    if enterprise_id is not None:
        _assert_capability_enterprise_tenant(db, tenant_id, enterprise_id)
    caps = list_capabilities(db, tenant_id, enterprise_id=enterprise_id)
    existing_refs = {row.source_ref or "" for row in
                     db.query(Strength).filter(Strength.strategy_id == strategy_id).all()}
    linked_ids = {_ref_id(ref) for ref in existing_refs}

    created: list[int] = []
    skipped_inference = 0
    skipped_existing = 0
    for cap in caps:
        if cap.evidence_type != "human_fact" or not (cap.verified_by or "").strip():
            skipped_inference += 1
            continue
        if cap.id in linked_ids:
            skipped_existing += 1
            continue
        detail = f"{cap.name}"
        if cap.level:
            detail += f"（{cap.level}）"
        if cap.valid_until:
            detail += f"，有效期至 {cap.valid_until}"
        if cap.evidence_ref:
            detail += f"，证据：{cap.evidence_ref}"
        s = Strength(tenant_id=tenant_id, strategy_id=strategy_id,
                     content=f"企业能力优势：{detail}",
                     source_type="capability",
                     source_ref=f"{CAPABILITY_REF_PREFIX}{cap.id} {cap.name}",
                     created_by=(created_by or "").strip())
        db.add(s)
        db.commit()
        db.refresh(s)
        created.append(s.id)

    return {
        "strategy_id": strategy_id,
        "enterprise_id": enterprise_id,
        "source_type": "capability",
        "total_capabilities": len(caps),
        "created": created,
        "created_count": len(created),
        "skipped_inference": skipped_inference,
        "skipped_existing": skipped_existing,
    }


# ----------------------------------------------------------------------
# helpers / 序列化
# ----------------------------------------------------------------------

def _assert_strategy_tenant(db, tenant_id: int, strategy_id: int):
    s = get_strategy(db, strategy_id)
    if s.tenant_id != tenant_id:
        raise CrossTenantError("策略不属于指定租户，拒绝跨租户能力匹配")
    return s


def _assert_capability_enterprise_tenant(db, tenant_id: int, enterprise_id: int) -> None:
    ent = get_enterprise(db, enterprise_id)
    if ent.tenant_id != tenant_id:
        raise CrossTenantError("企业不属于指定租户，拒绝跨租户能力匹配")


def _ref_id(ref: str) -> int | None:
    """从 `能力#{id} {name}` 形式的 source_ref 中解析能力 id（解析失败返回 None）。"""
    if not ref.startswith(CAPABILITY_REF_PREFIX):
        return None
    tail = ref[len(CAPABILITY_REF_PREFIX):]
    digits = ""
    for ch in tail:
        if ch.isdigit():
            digits += ch
        else:
            break
    return int(digits) if digits else None


def _now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _capability_dict(c: EnterpriseCapability) -> dict:
    return serialize(c)
