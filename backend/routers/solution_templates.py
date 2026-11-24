"""D-02（Phase 50）— 内置官方模板包 REST 面。

- ``GET  /api/solution-templates/builtin``              内置模板目录（只读）
- ``GET  /api/solution-templates/builtin/{code}``       单模板正文（章节骨架 + 写作指引）
- ``POST /api/solution-templates/builtin/{code}/adopt`` 采纳为本租户模板（可改可派生）

内容红线见 ``builtin_templates`` 模块文档：模板不含任何具体招标事实、评分条款或客户信息。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import require_password_current
from builtin_templates import (BuiltinTemplateError, adopt_template,
                               get_builtin_template, list_builtin_templates)
from database import get_db, serialize
from legacy_tenant_http import resolve_tenant_for_user

router = APIRouter(prefix="/api/solution-templates", tags=["solution-templates"])


@router.get("/builtin")
def list_builtin():
    """内置官方模板目录（平台预置，与租户无关，所有人可读）。"""
    return list_builtin_templates()


@router.get("/builtin/{code}")
def get_builtin(code: str):
    try:
        return get_builtin_template(code)
    except BuiltinTemplateError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/builtin/{code}/adopt")
def adopt_builtin(code: str, payload: dict = Body(default=None),
                  db: Session = Depends(get_db),
                  user=Depends(require_password_current)):
    """采纳内置模板到本租户（幂等：重复采纳返回既有行）。

    采纳只是**复制骨架**，不改变内置包；后续客户可在本租户内自由修改/派生。
    """
    opts = payload if isinstance(payload, dict) else {}
    tenant_id = resolve_tenant_for_user(db, user.id, opts.get("tenant_id"))
    # BP-SEC-F2-10：采纳模板属业务写操作，需 solution.write（复用共用授权闸）。
    from routers.bidops import _require_project_permission
    _require_project_permission(db, user, tenant_id, "solution.write")
    try:
        row, created = adopt_template(db, tenant_id, code, actor=user,
                                      template_code=opts.get("template_code"))
    except BuiltinTemplateError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if created:
        from audit_ops import audit_write
        audit_write(db, tenant_id, entity_type="solution_template", action="adopt",
                    entity_id=getattr(row, "id", None),
                    detail=f"builtin={code} local_code={row.template_code}")

    data = serialize(row)
    data["adopted"] = created
    data["source"] = "platform_builtin"
    return data
