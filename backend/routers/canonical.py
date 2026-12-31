"""Phase 32 — canonical 收敛 HTTP 面：桥 / 读收敛 / 写切换 / 轻量 canonical 域。

端点一览（全部要求登录；租户一律由服务端会话解析，请求体 tenant_id 仅作选择项）：

GET  /api/canonical/convergence              映射现状盘点（含 UNRESOLVED 规模）
GET  /api/canonical/projects                 项目壳 canonical 读视图（已桥才投影）
GET  /api/canonical/tenders                  招标 canonical 读视图
GET  /api/canonical/results                  结果 canonical 读视图
GET  /api/canonical/links                    本租户桥列表
POST /api/canonical/links                    建桥（bridge.manage + 已绑定 principal）
POST /api/canonical/links/{link_id}/void     撤销桥（软失效，保留历史）
GET  /api/canonical/cutover                  各域写切换开关
PUT  /api/canonical/cutover/{domain}         设置开关（bridge.manage + principal）
GET  /api/canonical/navigation               各域 legacy 导航是否对普通用户隐藏
GET  /api/canonical/products                 canonical 产品主数据（C2）
POST /api/canonical/products                 建 canonical 产品（product.write）
POST /api/canonical/products/{id}/specs      建产品规格（product.write）
GET  /api/canonical/tasks                    canonical 投标任务（C3）
POST /api/canonical/tasks                    建任务（task.write）
GET  /api/canonical/inquiries                canonical 问询（C3）
POST /api/canonical/inquiries                建问询（inquiry.write）

安全约束
--------
- 操作者身份取自服务端会话 ``require_password_current``，``created_by`` 不取请求体；
- ``X-Tenant-ID`` / 请求体 tenant_id 仅为**选择项**（必须是该用户实际所属租户）；
- 写操作一律先解析 principal（身份桥），再判 RBAC 权限点，最后才落到业务校验；
- 桥是唯一映射通道：不按 ID 相等推断、不接受 'guessed' 来源、跨租户一律 404。
"""
from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import canonical_bridge as bridge
import canonical_cutover as cutover
import canonical_view as view
import rbac as rbac_service
from auth import require_password_current
from database import get_db, serialize
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import (
    CanonicalBidTask, CanonicalEntityLink, CanonicalInquiry, CanonicalProduct,
    CanonicalProductSpec, User,
)

router = APIRouter(prefix="/api/canonical", tags=["canonical-convergence"])

MAX_LIMIT = 500


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _actor(db: Session, user, requested, permission: str):
    """解析「会话租户 + 服务端身份主体 + 权限」三元组（fail closed）。"""
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    return tenant_id, principal, allowed


def _operator(db: Session, user) -> str:
    """服务端身份标签（外侧身份），不取请求体中的任何姓名字段。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, bridge.UnsupportedRelationError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, bridge.UnsupportedLinkSourceError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, bridge.DerivedEvidenceError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, bridge.LinkConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, bridge.LinkTenancyError):
        # 不泄露跨租户存在性（与 require_legacy_tenant 保持一致口径）
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, bridge.LinkNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, bridge.CanonicalBridgeError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="canonical 请求未通过服务端校验")


# ----------------------------------------------------------------------
# 读收敛（32.3）
# ----------------------------------------------------------------------

@router.get("/convergence")
def convergence(session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    return view.convergence_summary(db, session_tenant)


@router.get("/projects")
def projects(session_tenant: int = Depends(require_legacy_tenant),
             user=Depends(require_password_current),
             db: Session = Depends(get_db)):
    rows = view.project_view(db, session_tenant)
    return {"tenant_id": session_tenant, "count": len(rows), "items": rows}


@router.get("/tenders")
def tenders(session_tenant: int = Depends(require_legacy_tenant),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    rows = view.tender_view(db, session_tenant)
    return {"tenant_id": session_tenant, "count": len(rows), "items": rows}


@router.get("/results")
def results(session_tenant: int = Depends(require_legacy_tenant),
            user=Depends(require_password_current),
            db: Session = Depends(get_db)):
    rows = view.result_view(db, session_tenant)
    return {"tenant_id": session_tenant, "count": len(rows), "items": rows}


# ----------------------------------------------------------------------
# 显式桥（32.2）
# ----------------------------------------------------------------------

@router.get("/links")
def list_links(legacy_type: str | None = Query(default=None),
               legacy_id: int | None = Query(default=None),
               canonical_type: str | None = Query(default=None),
               canonical_id: int | None = Query(default=None),
               include_voided: bool = Query(default=False),
               session_tenant: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    rows = bridge.list_links(db, session_tenant, legacy_type=legacy_type,
                             legacy_id=legacy_id, canonical_type=canonical_type,
                             canonical_id=canonical_id,
                             include_voided=include_voided)
    return {"tenant_id": session_tenant, "count": len(rows),
            "items": [bridge._link_dict(r) for r in rows]}


@router.post("/links")
def create_link(payload: Any = Body(default=None),
                session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "bridge.manage")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 bridge.manage 权限或未绑定身份主体")
    try:
        link = bridge.create_link(
            db, tenant_id,
            legacy_type=body.get("legacy_type"), legacy_id=body.get("legacy_id"),
            canonical_type=body.get("canonical_type"),
            canonical_id=body.get("canonical_id"),
            link_source=body.get("link_source"),
            link_source_ref=body.get("link_source_ref"),
            evidence=body.get("evidence"),
            created_by=_operator(db, user),
            principal=principal, has_permission=True,
        )
        _audit(db, tenant_id, user_link_id=link.id, action="link",
               principal=principal,
               detail=f"{link.legacy_type}#{link.legacy_id} → "
                      f"{link.canonical_type}#{link.canonical_id} "
                      f"via {link.link_source}")
        db.commit()
    except bridge.CanonicalBridgeError as exc:
        raise _map_error(exc) from exc
    return bridge._link_dict(link)


@router.post("/links/{link_id}/void")
def void_link(link_id: int, payload: Any = Body(default=None),
              session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "bridge.manage")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 bridge.manage 权限或未绑定身份主体")
    try:
        link = bridge.void_link(db, tenant_id, link_id,
                                voided_by=_operator(db, user),
                                principal=principal, has_permission=True)
        _audit(db, tenant_id, user_link_id=link.id, action="unlink", principal=principal,
               detail=f"{link.legacy_type}#{link.legacy_id} → "
                      f"{link.canonical_type}#{link.canonical_id}")
        db.commit()
    except bridge.CanonicalBridgeError as exc:
        raise _map_error(exc) from exc
    return bridge._link_dict(link)


# ----------------------------------------------------------------------
# 写切换（32.4，可逆 409）
# ----------------------------------------------------------------------

@router.get("/cutover")
def cutover_state(session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    return {"tenant_id": session_tenant, "flags": cutover.flags_for_tenant(db, session_tenant)}


@router.put("/cutover/{domain}")
def set_cutover(domain: str, payload: Any = Body(default=None),
                session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "bridge.manage")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 bridge.manage 权限或未绑定身份主体")
    if domain not in cutover.DOMAINS:
        raise HTTPException(status_code=404, detail=f"未登记的 cutover 域: {domain}")
    enabled = bool(body.get("enabled"))
    before = cutover.is_enabled(db, tenant_id, domain)
    state = cutover.set_enabled(db, tenant_id, domain, enabled,
                                updated_by=_operator(db, user))
    _audit(db, tenant_id, action="cutover", principal=principal, entity_id=None,
           detail=f"domain={domain} {before} → {state}")
    db.commit()
    return {"tenant_id": tenant_id, "domain": domain, "enabled": state,
            "error_code": cutover.LEGACY_WRITE_DISABLED}


@router.get("/navigation")
def navigation(session_tenant: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    """各域 legacy 导航是否应对普通用户隐藏（AM-4：页面/路由/表均不删除）。"""
    flags = cutover.flags_for_tenant(db, session_tenant)
    return {
        "tenant_id": session_tenant,
        # 已切到 canonical 写权威的域 → legacy 入口对普通用户隐藏；
        # 管理员仍可通过 `include_admin=true` 保留对照入口。
        "hidden_domains": sorted([d for d, on in flags.items() if on]),
        "flags": flags,
    }


# ----------------------------------------------------------------------
# 轻量 canonical 域（32.5，C2 / C3）
# ----------------------------------------------------------------------

@router.get("/products")
def list_products(session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    rows = (db.query(CanonicalProduct)
            .filter(CanonicalProduct.tenant_id == session_tenant)
            .order_by(CanonicalProduct.id).all())
    return {"tenant_id": session_tenant, "count": len(rows),
            "items": [serialize(r) for r in rows]}


@router.post("/products")
def create_product(payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "product.write")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 product.write 权限或未绑定身份主体")
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name 必填")
    row = CanonicalProduct(
        tenant_id=tenant_id, name=name, category=body.get("category"),
        brand=body.get("brand"), model=body.get("model"),
        manufacturer=body.get("manufacturer"), status="active",
        created_by=_operator(db, user), created_at=_now())
    db.add(row)
    db.flush()
    _audit(db, tenant_id, action="create", principal=principal, entity_id=row.id,
           entity_type="canonical_product", detail=name)
    db.commit()
    db.refresh(row)
    return serialize(row)


@router.post("/products/{product_id}/specs")
def create_product_spec(product_id: int, payload: Any = Body(default=None),
                        session_tenant: int = Depends(require_legacy_tenant),
                        user=Depends(require_password_current),
                        db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "product.write")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 product.write 权限或未绑定身份主体")
    parent = (db.query(CanonicalProduct)
              .filter(CanonicalProduct.id == product_id,
                      CanonicalProduct.tenant_id == tenant_id).first())
    if parent is None:
        raise HTTPException(status_code=404, detail="产品不存在或不属于当前租户")
    row = CanonicalProductSpec(
        tenant_id=tenant_id, product_id=product_id,
        requirement_id=body.get("requirement_id"), spec_type=body.get("spec_type"),
        spec_name=body.get("spec_name"),
        requirement_value=body.get("requirement_value"),
        our_value=body.get("our_value"),
        match_status=body.get("match_status") or "未评估")
    db.add(row)
    db.flush()
    # Phase 47：产品规格写入 → 审计（复用本模块既有 _audit，principal 关键字）
    _audit(db, tenant_id, action="create", principal=principal,
           entity_type="canonical_product_spec",
           entity_id=getattr(row, "id", None), detail=f"product={product_id}")
    db.commit()
    db.refresh(row)
    return serialize(row)


@router.get("/tasks")
def list_tasks(session_tenant: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    rows = (db.query(CanonicalBidTask)
            .filter(CanonicalBidTask.tenant_id == session_tenant)
            .order_by(CanonicalBidTask.id).all())
    return {"tenant_id": session_tenant, "count": len(rows),
            "items": [serialize(r) for r in rows]}


@router.post("/tasks")
def create_task(payload: Any = Body(default=None),
                session_tenant: int = Depends(require_legacy_tenant),
                user=Depends(require_password_current),
                db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "task.write")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 task.write 权限或未绑定身份主体")
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name 必填")
    row = CanonicalBidTask(
        tenant_id=tenant_id, biz_project_id=body.get("biz_project_id"),
        tender_id=body.get("tender_id"), name=name, assignee=body.get("assignee"),
        deadline=body.get("deadline"), status=body.get("status") or "未开始",
        created_by=_operator(db, user), created_at=_now())
    db.add(row)
    db.flush()
    _audit(db, tenant_id, action="create", principal=principal, entity_id=row.id,
           entity_type="canonical_bid_task", detail=name)
    db.commit()
    db.refresh(row)
    return serialize(row)


@router.get("/inquiries")
def list_inquiries(session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    rows = (db.query(CanonicalInquiry)
            .filter(CanonicalInquiry.tenant_id == session_tenant)
            .order_by(CanonicalInquiry.id).all())
    return {"tenant_id": session_tenant, "count": len(rows),
            "items": [serialize(r) for r in rows]}


@router.post("/inquiries")
def create_inquiry(payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "inquiry.write")
    if not allowed:
        raise HTTPException(status_code=403, detail="缺少 inquiry.write 权限或未绑定身份主体")
    question = (body.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 必填")
    row = CanonicalInquiry(
        tenant_id=tenant_id, tender_id=body.get("tender_id"),
        source=body.get("source"), question=question,
        understanding=body.get("understanding"), suggested=body.get("suggested"),
        status=body.get("status") or "待发函",
        created_by=_operator(db, user), created_at=_now())
    db.add(row)
    db.flush()
    _audit(db, tenant_id, action="create", principal=principal, entity_id=row.id,
           entity_type="canonical_inquiry", detail=question[:120])
    db.commit()
    db.refresh(row)
    return serialize(row)


# ----------------------------------------------------------------------
# 审计
# ----------------------------------------------------------------------

def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "canonical_entity_link",
           detail: str = "", user_link_id: int | None = None):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type,
        entity_id=entity_id if entity_id is not None else user_link_id,
        action=action, detail=detail)
