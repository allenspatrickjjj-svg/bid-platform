"""MAPPING-03 — canonical ↔ legacy 项目映射的业务管理入口。

复用既有 `canonical_entity_links` / `canonical_bridge`，不引入第二套映射体系。
写操作要求 `bridge.manage` 权限，身份一律取自认证上下文。
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import BizProject, Project, ScoreItem, CanonicalEntityLink
from auth import require_password_current
from legacy_tenant_http import require_legacy_tenant
import rbac as rbac_service
from rbac import has_permission
from identity_bridge import require_principal
from canonical_bridge import (create_link, list_links, void_link, _link_dict,
                              IdentityRequiredError, LinkConflictError,
                              UnsupportedLinkSourceError, UnsupportedRelationError)

router = APIRouter(prefix="/api/project-mapping", tags=["project-mapping"])

LINK_SOURCES = ("proven", "derived", "manual")


def _require_bridge(db: Session, tenant_id: int, user) -> object:
    principal = require_principal(db, user.id, tenant_id)
    if not has_permission(db, tenant_id, principal.id, "bridge.manage"):
        raise HTTPException(status_code=403, detail="缺少 bridge.manage 权限")
    return principal


@router.get("/candidates")
def candidates(tenant_id: int = Depends(require_legacy_tenant),
               user=Depends(require_password_current),
               db: Session = Depends(get_db)):
    """当前租户下可关联的 canonical / legacy 项目及其关联状态。"""
    _require_bridge(db, tenant_id, user)
    links = [l for l in db.query(CanonicalEntityLink).filter(
        CanonicalEntityLink.tenant_id == tenant_id,
        CanonicalEntityLink.legacy_type == "project",
        CanonicalEntityLink.canonical_type == "biz_project",
        CanonicalEntityLink.voided_at.is_(None)).all()]
    by_canonical = {}
    by_legacy = {}
    for l in links:
        by_canonical[l.canonical_id] = l.legacy_id
        by_legacy[l.legacy_id] = l.canonical_id

    canon = db.query(BizProject).filter(BizProject.tenant_id == tenant_id).order_by(BizProject.id).all()
    legacy = db.query(Project).filter(Project.tenant_id == tenant_id).order_by(Project.id).all()
    score_counts = {}
    for pid, in db.query(ScoreItem.project_id).filter(ScoreItem.tenant_id == tenant_id).all():
        score_counts[pid] = score_counts.get(pid, 0) + 1

    return {
        "canonical": [{"id": p.id, "code": p.code, "name": p.name,
                       "status": p.status, "linked_legacy_id": by_canonical.get(p.id)}
                      for p in canon],
        "legacy": [{"id": p.id, "name": p.name, "tenderer": p.tenderer,
                    "project_code": p.project_code, "budget": p.budget,
                    "score_items": score_counts.get(p.id, 0),
                    "linked_canonical_id": by_legacy.get(p.id)}
                   for p in legacy],
    }


@router.get("/links")
def links(tenant_id: int = Depends(require_legacy_tenant),
          user=Depends(require_password_current),
          db: Session = Depends(get_db)):
    _require_bridge(db, tenant_id, user)
    rows = list_links(db, tenant_id, legacy_type="project", canonical_type="biz_project")
    return {"links": [_link_dict(r) for r in rows]}


@router.post("/links")
def create(payload: dict = Body(...),
           tenant_id: int = Depends(require_legacy_tenant),
           user=Depends(require_password_current),
           db: Session = Depends(get_db)):
    """人工选择两个项目建立关联；证据必填，身份取自认证上下文。"""
    principal = _require_bridge(db, tenant_id, user)
    canonical_id = payload.get("canonical_id")
    legacy_id = payload.get("legacy_id")
    evidence = (payload.get("evidence") or "").strip()
    source = payload.get("link_source") or "manual"
    if not evidence:
        raise HTTPException(status_code=400, detail="请填写关联依据（evidence）")
    if source not in LINK_SOURCES:
        raise HTTPException(status_code=400, detail="link_source 非法")
    if source == "derived":
        raise HTTPException(status_code=400, detail="业务页面只允许 manual 来源")
    try:
        link = create_link(
            db, tenant_id, legacy_type="project", legacy_id=int(legacy_id),
            canonical_type="biz_project", canonical_id=int(canonical_id),
            link_source=source, evidence=evidence,
            created_by=f"user:{user.id}", principal=principal,
        )
        db.commit()
        return {"id": link.id, "canonical_id": link.canonical_id,
                "legacy_id": link.legacy_id, "created_at": link.created_at}
    except LinkConflictError as exc:
        db.rollback(); raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (IdentityRequiredError, UnsupportedLinkSourceError, UnsupportedRelationError) as exc:
        db.rollback(); raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=409, detail=str(exc)[:200]) from exc


@router.post("/links/{link_id}/void")
def void(link_id: int, payload: dict = Body(default={}),
         tenant_id: int = Depends(require_legacy_tenant),
         user=Depends(require_password_current),
         db: Session = Depends(get_db)):
    """软失效：保留历史行，只置 voided_at/by。"""
    principal = _require_bridge(db, tenant_id, user)
    try:
        void_link(db, tenant_id, link_id, voided_by=f"user:{user.id}",
                  principal=principal)
        db.commit()
        return {"id": link_id, "voided": True}
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=409, detail=str(exc)[:200]) from exc
