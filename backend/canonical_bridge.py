"""Phase 32 — canonical_entity_links 桥服务层（唯一显式映射通道）。

架构冻结红线（见 docs/phase-32-canonical-domain-convergence-spec.md）：
- **NO guessed mapping**：``link_source`` 只允许 ``proven`` / ``derived`` / ``manual``；
  ``guessed`` 及其余取值一律拒绝；
- **NO ID-equality inference**：解析只查桥表行，**绝不**用主键相等推断映射；
  本模块不提供任何「按 ID 相等自动解析」的函数；
- **NO dual-write**：桥只做读投影映射，不复制数据、不写业务行；
- **AM-1**：``tenant_id`` 参与唯一约束，跨租户桥在建桥时即拒绝；
- **AM-2**：``derived`` 必须由**服务端注册**的确定性规则产生，并留证据。

失败一律 fail closed：任一侧不存在、租户不一致、关系未登记、证据缺失 → 拒绝。
"""
from __future__ import annotations

import datetime

from sqlalchemy.orm import Session

from models import (
    BizProject, BidDocument, BidResult, BidTask, CanonicalBidTask,
    CanonicalEntityLink, CanonicalInquiry, CanonicalProduct, Inquiry,
    Product, Project, SchemeModule, ScoreCard, ScoreItem, Solution,
    SubmissionEvidence, Tender,
)


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class CanonicalBridgeError(Exception):
    """桥服务基础错误。"""


class UnsupportedRelationError(CanonicalBridgeError):
    """legacy_type → canonical_type 关系未登记（防猜测映射）。"""


class UnsupportedLinkSourceError(CanonicalBridgeError):
    """link_source 不在白名单（含 'guessed'）。"""


class DerivedEvidenceError(CanonicalBridgeError):
    """derived 缺少注册规则 ID 或可复算证据（AM-2）。"""


class LinkTenancyError(CanonicalBridgeError):
    """两侧不属于同一租户 / 实体不存在（cross-tenant DENY）。"""


class LinkConflictError(CanonicalBridgeError):
    """同一租户下已存在同类权威链（duplicate conflicting link DENY）。"""


class IdentityRequiredError(CanonicalBridgeError):
    """缺少服务端 principal（unauthorized bridge.manage DENY）。"""


class LinkNotFoundError(CanonicalBridgeError):
    """桥行不存在。"""


# ----------------------------------------------------------------------
# 实体注册表（白名单：只有登记过的类型才可能建立桥）
# ----------------------------------------------------------------------

LEGACY_ENTITIES = {
    "project": Project,
    "bid_document": BidDocument,
    "score_item": ScoreItem,
    "product": Product,
    "bid_task": BidTask,
    "inquiry": Inquiry,
    "scheme_module": SchemeModule,
    "bid_result": BidResult,
}

CANONICAL_ENTITIES = {
    "biz_project": BizProject,
    "tender": Tender,
    "score_card": ScoreCard,
    "solution": Solution,
    "submission_evidence": SubmissionEvidence,
    "product": CanonicalProduct,
    "bid_task": CanonicalBidTask,
    "inquiry": CanonicalInquiry,
}

# 允许的 (legacy_type, canonical_type) 关系。未登记的组合 = 不允许的猜测通路。
ALLOWED_RELATIONS = frozenset({
    ("project", "biz_project"),
    ("project", "tender"),
    ("bid_document", "tender"),
    ("bid_result", "submission_evidence"),
    ("scheme_module", "solution"),
    ("product", "product"),
    ("bid_task", "bid_task"),
    ("inquiry", "inquiry"),
})

LINK_SOURCES = ("proven", "derived", "manual")

# AM-2：服务端拥有的确定性派生规则注册表。客户端不可传规则、不可自定义。
# 每条规则 = (描述, 取值范围约束)；值为 None 表示不额外限制取值。
DERIVED_RULES: dict[str, str] = {}


def _positive_int(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _tenant_of(db: Session, side: str, entity_type: str, entity_id,
               tenant_id: int | None = None) -> int | None:
    """返回实体的租户；不存在 / 类型未登记 / 不属于该租户 一律返回 None（fail closed）。

    显式按 (主键, tenant_id) 查询 + 比对，**不依赖**会话级 loader criteria，
    也杜绝「同主键跨租户」被误判为属于当前租户。
    """
    registry = LEGACY_ENTITIES if side == "legacy" else CANONICAL_ENTITIES
    model = registry.get(entity_type)
    if model is None:
        return None
    q = db.query(model).filter(model.id == entity_id)
    if tenant_id is not None:
        q = q.filter(model.tenant_id == tenant_id)
    row = q.first()
    return getattr(row, "tenant_id", None) if row is not None else None


def register_derived_rule(rule_id: str, description: str) -> None:
    """登记一条服务端拥有的确定性派生规则（AM-2）。

    规则本体由调用方以确定性函数实现；此处只登记「规则 ID → 语义」，
    使每次 derived 建桥都能绑定到可审计的规则标识。重复登记相同语义安全。
    """
    if not rule_id:
        raise DerivedEvidenceError("derived 规则 ID 不能为空")
    DERIVED_RULES[rule_id] = description


# ----------------------------------------------------------------------
# 授权辅助（RBAC 由调用方传入 principal；本模块不做隐式提权）
# ----------------------------------------------------------------------

def assert_principal(principal) -> int:
    """principal 必须是已解析的 TenantUser；缺失即 fail closed。"""
    if principal is None or getattr(principal, "id", None) is None:
        raise IdentityRequiredError("缺少有效的服务端身份主体")
    return principal.id


# ----------------------------------------------------------------------
# 建桥 / 撤销 / 查询
# ----------------------------------------------------------------------

def _validate_source(link_source: str, link_source_ref, evidence) -> str:
    source = (link_source or "").strip()
    if source not in LINK_SOURCES:
        # 'guessed' 与其它任何取值在此统一被拒绝（NO guessed mapping）。
        raise UnsupportedLinkSourceError(f"不支持的 link_source: {link_source}")
    if source == "derived":
        if not link_source_ref or link_source_ref not in DERIVED_RULES:
            raise DerivedEvidenceError(
                "derived 必须引用服务端已注册的确定性派生规则")
        if not (evidence or "").strip():
            raise DerivedEvidenceError("derived 必须携带可复算的建立依据")
    return source


def create_link(db: Session, tenant_id: int, *, legacy_type: str, legacy_id,
                canonical_type: str, canonical_id, link_source: str,
                created_by: str, link_source_ref=None, evidence=None,
                principal=None, has_permission: bool = True) -> CanonicalEntityLink:
    """建立一条显式映射（唯一的桥写入通道）。

    校验顺序（全部 fail closed）：
    1. ``has_permission`` 为假 → IdentityRequiredError（unauthorized DENY）；
    2. 关系必须已登记（防猜测通路）；
    3. ``link_source`` 白名单 + derived 证据要求；
    4. ID 合法性；
    5. **两侧租户必须都存在且等于会话租户**（cross-tenant / forged tenant DENY）；
    6. 同租户同类已有**有效**链 → LinkConflictError（duplicate DENY）。
    """
    if not has_permission:
        raise IdentityRequiredError("缺少 bridge.manage 权限")
    assert_principal(principal)

    legacy_type = (legacy_type or "").strip()
    canonical_type = (canonical_type or "").strip()
    if (legacy_type, canonical_type) not in ALLOWED_RELATIONS:
        raise UnsupportedRelationError(
            f"未登记的关系: {legacy_type} → {canonical_type}")

    source = _validate_source(link_source, link_source_ref, evidence)

    legacy_key = _positive_int(legacy_id)
    canonical_key = _positive_int(canonical_id)
    if legacy_key is None or canonical_key is None:
        raise CanonicalBridgeError("legacy_id / canonical_id 必须为正整数")

    legacy_tenant = _tenant_of(db, "legacy", legacy_type, legacy_key, tenant_id)
    canonical_tenant = _tenant_of(db, "canonical", canonical_type, canonical_key,
                                  tenant_id)
    if legacy_tenant is None or canonical_tenant is None:
        raise LinkTenancyError("两侧实体必须存在且属于当前租户")
    if legacy_tenant != tenant_id or canonical_tenant != tenant_id:
        raise LinkTenancyError("跨租户映射被拒绝")

    existing = (db.query(CanonicalEntityLink)
                .filter(CanonicalEntityLink.tenant_id == tenant_id,
                        CanonicalEntityLink.legacy_type == legacy_type,
                        CanonicalEntityLink.legacy_id == legacy_key,
                        CanonicalEntityLink.canonical_type == canonical_type)
                .first())
    if existing is not None and existing.voided_at is None:
        raise LinkConflictError("该 legacy 行已存在同类权威映射")
    if existing is not None:
        # 已撤销的历史行让位：历史留痕在 AuditLog，桥表不保留失效行占位。
        db.delete(existing)
        db.flush()

    link = CanonicalEntityLink(
        tenant_id=tenant_id, legacy_type=legacy_type, legacy_id=legacy_key,
        canonical_type=canonical_type, canonical_id=canonical_key,
        link_source=source, link_source_ref=link_source_ref,
        evidence=evidence, created_by=created_by, created_at=_now(),
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def list_links(db: Session, tenant_id: int, *, legacy_type=None, legacy_id=None,
               canonical_type=None, canonical_id=None,
               include_voided: bool = False) -> list[CanonicalEntityLink]:
    q = db.query(CanonicalEntityLink).filter(
        CanonicalEntityLink.tenant_id == tenant_id)
    if legacy_type:
        q = q.filter(CanonicalEntityLink.legacy_type == legacy_type)
    if legacy_id is not None:
        q = q.filter(CanonicalEntityLink.legacy_id == int(legacy_id))
    if canonical_type:
        q = q.filter(CanonicalEntityLink.canonical_type == canonical_type)
    if canonical_id is not None:
        q = q.filter(CanonicalEntityLink.canonical_id == int(canonical_id))
    if not include_voided:
        q = q.filter(CanonicalEntityLink.voided_at.is_(None))
    return q.order_by(CanonicalEntityLink.id).all()


def void_link(db: Session, tenant_id: int, link_id: int, *, voided_by: str,
              principal=None, has_permission: bool = True) -> CanonicalEntityLink:
    """撤销映射（软失效 + 保留历史），本体数据不动。"""
    if not has_permission:
        raise IdentityRequiredError("缺少 bridge.manage 权限")
    assert_principal(principal)
    link = (db.query(CanonicalEntityLink)
            .filter(CanonicalEntityLink.id == link_id,
                    CanonicalEntityLink.tenant_id == tenant_id)
            .first())
    if link is None:
        raise LinkNotFoundError(f"桥行不存在: {link_id}")
    if link.voided_at is not None:
        raise LinkConflictError("该映射已撤销")
    link.voided_at = _now()
    link.voided_by = voided_by
    db.commit()
    db.refresh(link)
    return link


def resolve_canonical(db: Session, tenant_id: int, legacy_type: str, legacy_id):
    """读取 legacy 行已建立的全部 canonical 映射（**只查桥表**，无 ID 推断）。

    返回 {canonical_type: canonical_id}；未建立映射返回空 dict（UNRESOLVED）。
    """
    links = list_links(db, tenant_id, legacy_type=legacy_type, legacy_id=legacy_id)
    return {lk.canonical_type: lk.canonical_id for lk in links}


def resolve_legacy(db: Session, tenant_id: int, canonical_type: str, canonical_id,
                   legacy_type: str | None = None):
    """反向读取：canonical 行对应的全部 legacy 映射（只查桥表）。"""
    links = list_links(db, tenant_id, canonical_type=canonical_type,
                       canonical_id=canonical_id)
    if legacy_type:
        links = [lk for lk in links if lk.legacy_type == legacy_type]
    return {lk.legacy_type: lk.legacy_id for lk in links}


def _link_dict(link: CanonicalEntityLink) -> dict:
    return {
        "id": link.id, "tenant_id": link.tenant_id,
        "legacy_type": link.legacy_type, "legacy_id": link.legacy_id,
        "canonical_type": link.canonical_type, "canonical_id": link.canonical_id,
        "link_source": link.link_source,
        "link_source_ref": link.link_source_ref,
        "evidence": link.evidence,
        "created_by": link.created_by, "created_at": link.created_at,
        "voided_at": link.voided_at, "voided_by": link.voided_by,
    }
