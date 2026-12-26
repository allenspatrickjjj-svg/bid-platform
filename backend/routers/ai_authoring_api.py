"""AI Provider 配置与直连编写（AI_PROVIDER_AUTHORING_01）。"""
from __future__ import annotations

from typing import Optional

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

import ai_authoring as svc
import rbac as rbac_service
from auth import require_password_current
from database import get_db
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant
from models import AiAuthoringProvider
from router_errors import domain_error

router = APIRouter(tags=["ai-authoring"])


def _authz(db: Session, tenant_id: int, user, permission: str) -> None:
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(403, "未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(403, f"缺少 {permission} 权限")


def _err(exc: Exception) -> HTTPException:
    # REPAIR-47A-17：委托统一映射（见 router_errors 模块文档）。
    # 原实现有 7 处复制；且 PermissionError 继承 OSError、**不是** ValueError，
    # 授权拒绝会落进 `return HTTPException(500, str(exc))` —— 确定性授权失败
    # 变 500，同时把异常字符串回显给客户端（违反 500 脱敏红线）。
    return domain_error(exc)


def _ser(p: AiAuthoringProvider) -> dict:
    return {"id": p.id, "name": p.name, "base_url": p.base_url, "model": p.model,
            "api_key_masked": svc.mask_key(p.api_key_enc), "timeout_s": p.timeout_s,
            "enabled": bool(p.enabled), "note": p.note,
            "last_test_at": p.last_test_at, "last_test_ok": bool(p.last_test_ok),
            "last_test_error": p.last_test_error}


@router.get("/api/ai-providers")
def list_providers(tenant_id: int = Depends(require_legacy_tenant),
                   db: Session = Depends(get_db),
                   user=Depends(require_password_current)):
    _authz(db, tenant_id, user, "project.read")
    rows = (db.query(AiAuthoringProvider)
            .filter(AiAuthoringProvider.tenant_id == tenant_id)
            .order_by(AiAuthoringProvider.id).all())
    return {"providers": [_ser(p) for p in rows],
            "private_allowed": svc._private_allowed()}


@router.post("/api/ai-providers")
def create_provider(payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        ok, why = svc.validate_base_url(body.get("base_url") or "")
        if not ok:
            raise ValueError(f"地址未通过安全校验：{why}")
        if not body.get("api_key"):
            raise ValueError("必须填写 API Key")
        p = AiAuthoringProvider(
            tenant_id=tenant_id, name=(body.get("name") or "").strip() or "未命名",
            base_url=body["base_url"].rstrip("/"), model=body.get("model") or "default",
            api_key_enc=svc.encrypt_key(body["api_key"]),
            timeout_s=int(body.get("timeout_s") or 60),
            enabled=1 if body.get("enabled", True) else 0,
            note=body.get("note") or "", created_by=getattr(user, "username", ""),
            created_at=svc._now())
        db.add(p)
        db.commit()
        return _ser(p)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.patch("/api/ai-providers/{provider_id}")
def update_provider(provider_id: int, payload: dict = Body(default=None),
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        p = (db.query(AiAuthoringProvider)
             .filter(AiAuthoringProvider.id == provider_id,
                     AiAuthoringProvider.tenant_id == tenant_id).first())
        if p is None:
            raise LookupError("Provider 不存在或不属于当前租户")
        if "base_url" in body and body["base_url"]:
            ok, why = svc.validate_base_url(body["base_url"])
            if not ok:
                raise ValueError(f"地址未通过安全校验：{why}")
            p.base_url = body["base_url"].rstrip("/")
        if body.get("api_key"):
            p.api_key_enc = svc.encrypt_key(body["api_key"])
        for field in ("name", "model", "note"):
            if body.get(field) is not None:
                setattr(p, field, body[field])
        if body.get("timeout_s") is not None:
            p.timeout_s = int(body["timeout_s"])
        if body.get("enabled") is not None:
            p.enabled = 1 if body["enabled"] else 0
        db.commit()
        return _ser(p)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.delete("/api/ai-providers/{provider_id}")
def delete_provider(provider_id: int,
                    tenant_id: int = Depends(require_legacy_tenant),
                    db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        p = (db.query(AiAuthoringProvider)
             .filter(AiAuthoringProvider.id == provider_id,
                     AiAuthoringProvider.tenant_id == tenant_id).first())
        if p is None:
            raise LookupError("Provider 不存在或不属于当前租户")
        db.delete(p)
        db.commit()
        return {"deleted": provider_id}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/ai-providers/{provider_id}/test")
def test_provider(provider_id: int,
                  tenant_id: int = Depends(require_legacy_tenant),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    try:
        _authz(db, tenant_id, user, "project.write")
        p = (db.query(AiAuthoringProvider)
             .filter(AiAuthoringProvider.id == provider_id,
                     AiAuthoringProvider.tenant_id == tenant_id).first())
        if p is None:
            raise LookupError("Provider 不存在或不属于当前租户")
        ok, why = svc.validate_base_url(p.base_url)
        if not ok:
            raise ValueError(f"地址未通过安全校验：{why}")
        url = p.base_url.rstrip("/") + "/models"
        try:
            with httpx.Client(timeout=min(p.timeout_s or 30, 30)) as client:
                r = client.get(url, headers={"Authorization":
                                             f"Bearer {svc.decrypt_key(p.api_key_enc)}"})
            ok2 = r.status_code < 400
            err = "" if ok2 else f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            ok2, err = False, type(exc).__name__
        p.last_test_at = svc._now()
        p.last_test_ok = 1 if ok2 else 0
        p.last_test_error = None if ok2 else (err or "未知错误")
        db.commit()
        return {"ok": ok2, "error": err, "tested_at": p.last_test_at}
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/ai-authoring/preview")
def preview_api(payload: dict = Body(default=None),
                tenant_id: int = Depends(require_legacy_tenant),
                db: Session = Depends(get_db),
                user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        for k in ("project_id", "score_item_id", "provider_id"):
            if not body.get(k):
                raise ValueError(f"缺少参数 {k}")
        return svc.create_preview(db, tenant_id,
                                  project_id=int(body["project_id"]),
                                  score_item_id=int(body["score_item_id"]),
                                  provider_id=int(body["provider_id"]),
                                  template_id=body.get("template_id"),
                                  user=user,
                                  payload_text=body.get("payload_text"),
                                  model=body.get("model"))
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/ai-authoring/run")
def run_api(payload: dict = Body(default=None),
            tenant_id: int = Depends(require_legacy_tenant),
            db: Session = Depends(get_db),
            user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return svc.run_request(db, tenant_id,
                               request_id=body.get("request_id") or "",
                               confirmed=bool(body.get("confirmed")),
                               user=user,
                               model=body.get("model"),
                               payload_text=body.get("payload_text"))
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.post("/api/ai-authoring/cancel")
def cancel_api(payload: dict = Body(default=None),
               tenant_id: int = Depends(require_legacy_tenant),
               db: Session = Depends(get_db),
               user=Depends(require_password_current)):
    body = payload or {}
    try:
        _authz(db, tenant_id, user, "project.write")
        return svc.cancel_request(db, tenant_id, body.get("request_id") or "")
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
