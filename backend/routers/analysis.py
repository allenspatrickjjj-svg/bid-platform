"""Phase 33.2/33.3 — Structured Tender Analysis HTTP 面（证据/溯源 + 生命周期/确认）。

安全约束（与 SPEC §3/§6/§9 一致）：
- 操作者身份取自服务端会话 ``require_password_current``；
  ``created_by``/``confirmed_by`` 由 ``_operator`` 派生，**绝不取请求体**；
- 身份解析链：authenticated User → Identity Bridge → TenantUser → RBAC → 事务；
- 跨租户 ID 一律 404（不泄露存在性）；``platform_admin`` 为系统级、
  不自动获得租户 ``analysis.confirm``；
- AI/parser 提取产物只落 DRAFT/PENDING_REVIEW（AI_CONFIRMED_FACT=0）；
  AI 直确（把版本直接置 CONFIRMED）在路由层被拒绝；
- CONFIRMED 版本只读；确认事务原子 supersede 之前 CONFIRMED 版本。
"""
from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import analysis_service as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from models import User

router = APIRouter(tags=["structured-tender-analysis"])

MAX_LIMIT = 500


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _body(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return payload


def _operator(db: Session, user) -> str:
    """服务端身份标签（外侧身份），不取请求体中的任何姓名字段。"""
    row = db.query(User).filter(User.id == user.id).first()
    if row is not None and row.username:
        return row.username
    return f"user:{user.id}"


def _actor(db: Session, user, requested, permission: str):
    """解析「会话租户 + 服务端身份主体 + 权限」三元组（fail closed）。"""
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    allowed = bool(principal is not None
                   and rbac_service.has_permission(
                       db, tenant_id, principal.id, permission))
    return tenant_id, principal, allowed


def _require(tenant_id, principal, allowed, permission: str):
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"缺少 {permission} 权限或未绑定身份主体")
    return tenant_id, principal


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.AnalysisTenancyError):
        # 不泄露跨租户存在性
        return HTTPException(status_code=404, detail="资源不存在或不属于当前租户")
    if isinstance(exc, svc.AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (svc.AnalysisLifecycleError, svc.AnalysisConfirmError)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, svc.AnalysisValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail="analysis 请求未通过服务端校验")


def _audit(db: Session, tenant_id: int, *, action: str, principal,
           entity_id: int | None = None, entity_type: str = "tender_analysis",
           detail: str = ""):
    from observability import record_audit
    return record_audit(
        db, tenant_id,
        user_id=getattr(principal, "id", None),
        entity_type=entity_type, entity_id=entity_id,
        action=action, detail=detail)


# ----------------------------------------------------------------------
# 分析聚合 / 版本历史 / 详情
# ----------------------------------------------------------------------

@router.post("/api/tenders/{tender_id}/analysis/versions")
def create_version(tender_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    """从文档/parser 输出创建 draft/pending-review 版本（AI 提取 → draft）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.edit")
    _require(tenant_id, principal, allowed, "analysis.edit")
    # AI 直确防御：请求体不得携带把版本/条目直接置为 CONFIRMED 的意图。
    if (body.get("status") or "").strip().upper() == "CONFIRMED":
        raise HTTPException(status_code=400,
                            detail="版本不得由写入侧直接置为 CONFIRMED（须经人工确认）")
    initial_status = (body.get("status") or "DRAFT").strip().upper()
    try:
        version = svc.create_draft_version(
            db, tenant_id, tender_id, created_by=_operator(db, user),
            items=body.get("items") or (),
            source_document_digest=body.get("source_document_digest"),
            source_document_version=body.get("source_document_version"),
            initial_status=initial_status)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="extract", principal=principal,
           entity_id=version.id, entity_type="tender_analysis_version",
           detail=f"tender#{tender_id} v{version.version_no} {initial_status}")
    return svc.version_dict(db, version, include_items=True)


@router.get("/api/tenders/{tender_id}/analysis")
def get_analysis_summary(tender_id: int,
                         session_tenant: int = Depends(require_legacy_tenant),
                         user=Depends(require_password_current),
                         db: Session = Depends(get_db)):
    """当前摘要 + 已确认版本。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "analysis.read")
    _require(tenant_id, principal, allowed, "analysis.read")
    try:
        svc.get_tender(db, tenant_id, tender_id)  # tenant 守卫：跨租户 tender → 404
        analysis = svc.get_analysis(db, tenant_id, tender_id)
        versions = svc.list_versions(db, tenant_id, tender_id)
        confirmed = svc.current_confirmed(db, tenant_id, tender_id)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    return {
        "tenant_id": tenant_id, "tender_id": tender_id,
        "analysis_id": analysis.id if analysis else None,
        "version_count": len(versions),
        "confirmed_version": svc.version_dict(db, confirmed) if confirmed else None,
    }


@router.get("/api/tenders/{tender_id}/analysis/versions")
def list_versions(tender_id: int,
                  session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """append-only 版本历史。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "analysis.read")
    _require(tenant_id, principal, allowed, "analysis.read")
    try:
        svc.get_tender(db, tenant_id, tender_id)  # tenant 守卫
        rows = svc.list_versions(db, tenant_id, tender_id)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    return {"tenant_id": tenant_id, "tender_id": tender_id, "count": len(rows),
            "items": [svc.version_dict(db, v) for v in rows]}


@router.get("/api/tenders/{tender_id}/analysis/versions/{version_id}")
def get_version_detail(tender_id: int, version_id: int,
                       session_tenant: int = Depends(require_legacy_tenant),
                       user=Depends(require_password_current),
                       db: Session = Depends(get_db)):
    """版本详情（items/evidence/links）。"""
    tenant_id, principal, allowed = _actor(
        db, user, session_tenant, "analysis.read")
    _require(tenant_id, principal, allowed, "analysis.read")
    try:
        svc.get_tender(db, tenant_id, tender_id)  # tenant 守卫
        version = svc.get_version(db, tenant_id, version_id)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    return svc.version_dict(db, version, include_items=True)


# ----------------------------------------------------------------------
# 条目编辑 / 状态
# ----------------------------------------------------------------------

@router.patch("/api/analysis-items/{item_id}")
def edit_item(item_id: int, payload: Any = Body(default=None),
              session_tenant: int = Depends(require_legacy_tenant),
              user=Depends(require_password_current),
              db: Session = Depends(get_db)):
    """编辑草稿/待评审条目（CONFIRMED/SUPERSEDED 版本只读 → 409）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.edit")
    _require(tenant_id, principal, allowed, "analysis.edit")
    try:
        item = svc.edit_item(db, tenant_id, item_id, body)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="edit", principal=principal,
           entity_id=item.id, entity_type="analysis_item",
           detail=f"status={item.status}")
    return svc.item_dict(db, item)


# ----------------------------------------------------------------------
# 确认 / 提交评审 / 拒绝 / 取代
# ----------------------------------------------------------------------

@router.post("/api/analysis-versions/{version_id}/confirm")
def confirm_version(version_id: int, payload: Any = Body(default=None),
                    session_tenant: int = Depends(require_legacy_tenant),
                    user=Depends(require_password_current),
                    db: Session = Depends(get_db)):
    """人工确认（actor 服务端派生；AI 直确被拒；原子 supersede 之前 CONFIRMED）。"""
    body = _body(payload)
    # 绝不信任请求体 confirmed_by/actor/tenant 权威（CLIENT_TRUSTED_ACTOR=0）。
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.confirm")
    if not allowed:
        raise HTTPException(status_code=403,
                            detail="缺少 analysis.confirm 权限或未绑定身份主体")
    try:
        version = svc.confirm_version(db, tenant_id, version_id,
                                      confirmed_by=_operator(db, user))
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="confirm", principal=principal,
           entity_id=version.id, entity_type="tender_analysis_version",
           detail=f"v{version.version_no} CONFIRMED by {version.confirmed_by}")
    return svc.version_dict(db, version)


@router.post("/api/analysis-versions/{version_id}/submit")
def submit_version(version_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.edit")
    _require(tenant_id, principal, allowed, "analysis.edit")
    try:
        version = svc.submit_for_review(db, tenant_id, version_id)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="submit", principal=principal,
           entity_id=version.id, entity_type="tender_analysis_version",
           detail=f"v{version.version_no} PENDING_REVIEW")
    return svc.version_dict(db, version)


@router.post("/api/analysis-versions/{version_id}/reject")
def reject_version(version_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.edit")
    _require(tenant_id, principal, allowed, "analysis.edit")
    try:
        version = svc.reject_version(db, tenant_id, version_id)
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="reject", principal=principal,
           entity_id=version.id, entity_type="tender_analysis_version",
           detail=f"v{version.version_no} REJECTED")
    return svc.version_dict(db, version)


@router.post("/api/analysis-versions/{version_id}/supersede")
def supersede_version(version_id: int, payload: Any = Body(default=None),
                      session_tenant: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    """创建后继 draft（绝不原地修改 confirmed 内容）。"""
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.edit")
    _require(tenant_id, principal, allowed, "analysis.edit")
    try:
        version = svc.supersede_version(db, tenant_id, version_id,
                                        created_by=_operator(db, user))
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="supersede", principal=principal,
           entity_id=version.id, entity_type="tender_analysis_version",
           detail=f"from v{version_id} → new v{version.version_no} DRAFT")
    return svc.version_dict(db, version, include_items=True)


# ----------------------------------------------------------------------
# 显式链接（33.4）
# ----------------------------------------------------------------------

@router.post("/api/analysis-items/{item_id}/score-links")
def add_score_link(item_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.link_score")
    _require(tenant_id, principal, allowed, "analysis.link_score")
    score_item_id = body.get("score_item_id")
    if score_item_id is None:
        raise HTTPException(status_code=400, detail="score_item_id 必填")
    try:
        link = svc.link_score_item(db, tenant_id, item_id, int(score_item_id),
                                   relation_type=body.get("relation_type") or "supports")
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="link", principal=principal,
           entity_id=item_id, entity_type="analysis_item",
           detail=f"score_item#{score_item_id}")
    return {"id": link.id, "analysis_item_id": link.analysis_item_id,
            "score_item_id": link.score_item_id, "relation_type": link.relation_type}


@router.delete("/api/analysis-items/{item_id}/score-links")
def del_score_link(item_id: int, payload: Any = Body(default=None),
                   session_tenant: int = Depends(require_legacy_tenant),
                   user=Depends(require_password_current),
                   db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.link_score")
    _require(tenant_id, principal, allowed, "analysis.link_score")
    score_item_id = body.get("score_item_id")
    if score_item_id is None:
        raise HTTPException(status_code=400, detail="score_item_id 必填")
    try:
        ok = svc.unlink_score_item(db, tenant_id, item_id, int(score_item_id))
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="unlink", principal=principal,
           entity_id=item_id, entity_type="analysis_item",
           detail=f"score_item#{score_item_id} removed={ok}")
    return {"removed": ok}


@router.post("/api/analysis-items/{item_id}/strategy-links")
def add_strategy_link(item_id: int, payload: Any = Body(default=None),
                      session_tenant: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.link_strategy")
    _require(tenant_id, principal, allowed, "analysis.link_strategy")
    strategy_id = body.get("strategy_id")
    if strategy_id is None:
        raise HTTPException(status_code=400, detail="strategy_id 必填")
    try:
        link = svc.link_strategy(db, tenant_id, item_id, int(strategy_id),
                                 relation_type=body.get("relation_type") or "supports")
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="link", principal=principal,
           entity_id=item_id, entity_type="analysis_item",
           detail=f"strategy#{strategy_id}")
    return {"id": link.id, "analysis_item_id": link.analysis_item_id,
            "strategy_id": link.strategy_id, "relation_type": link.relation_type}


@router.delete("/api/analysis-items/{item_id}/strategy-links")
def del_strategy_link(item_id: int, payload: Any = Body(default=None),
                      session_tenant: int = Depends(require_legacy_tenant),
                      user=Depends(require_password_current),
                      db: Session = Depends(get_db)):
    body = _body(payload)
    tenant_id, principal, allowed = _actor(
        db, user, body.get("tenant_id", session_tenant), "analysis.link_strategy")
    _require(tenant_id, principal, allowed, "analysis.link_strategy")
    strategy_id = body.get("strategy_id")
    if strategy_id is None:
        raise HTTPException(status_code=400, detail="strategy_id 必填")
    try:
        ok = svc.unlink_strategy(db, tenant_id, item_id, int(strategy_id))
    except svc.AnalysisError as exc:
        raise _map_error(exc) from exc
    _audit(db, tenant_id, action="unlink", principal=principal,
           entity_id=item_id, entity_type="analysis_item",
           detail=f"strategy#{strategy_id} removed={ok}")
    return {"removed": ok}
