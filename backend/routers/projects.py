from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
import rbac as rbac_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(session_tenant: int = Depends(require_legacy_tenant),
                  user=Depends(require_password_current),
                  db: Session = Depends(get_db)):
    """列出当前服务端解析出的授权租户下的项目。

    安全模型（对齐 legacy tenant auth + canconical 语义）：
    - 授权租户由 ``require_legacy_tenant`` 服务端解析（X-Tenant-ID 仅为选择项，
      且必须经 ``LegacyUserMembership`` 成员关系校验，绝不允许客户端自由声明）。
    - 列表严格按 ``Project.tenant_id == session_tenant`` 过滤，杜绝跨租户泄露。
    - 普通租户用户永远只看到自己被授权的那个租户的项目。
    """
    projects = (db.query(Project)
                .filter(Project.tenant_id == session_tenant)
                .order_by(Project.days_left).all())
    return [serialize(p) for p in projects]


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: int,
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    """项目作战看板（读视图）。完整授权链（PROJECT LOOKUP ORDER, 见安全审计）：

    已认证 User
    → 定位目标 Project（资源存在性不泄露）
    → 取资源的权威 tenant_id（**绝不**信任客户端 tenant 选择）
    → 校验 User 确实是该租户成员（fail closed）
    → 身份桥解析 TenantUser/principal
    → RBAC project.read
    → 返回看板

    跨租户 / 未绑定 / 无权限一律 404/403，不暴露资源存在性。
    """
    p = db.query(Project).filter(Project.id == project_id).first()
    if p is None:
        raise HTTPException(status_code=404, detail="资源不存在或不属于当前租户")

    # 权威租户取自资源本身（非客户端声明）。
    tenant_id = p.tenant_id
    # 校验当前用户确为该资源租户的成员（fail closed，不泄露跨租户存在性）。
    resolve_tenant_for_user(db, user.id, tenant_id)
    # 身份桥解析主体（仅证明身份对应关系，不等于授权）。
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    # RBAC 最小权限校验。
    if not rbac_service.has_permission(db, tenant_id, principal.id, "project.read"):
        raise HTTPException(status_code=403, detail="缺少 project.read 权限")

    return {
        "project": serialize(p),
        "scores": [serialize(s) for s in p.scores],
        "products": [
            {**serialize(pr), "specs": [serialize(sp) for sp in pr.specs]}
            for pr in p.products
        ],
        "tasks": [serialize(t) for t in p.tasks],
        "inquiries": [serialize(i) for i in p.inquiries],
        "schemes": [serialize(s) for s in p.schemes],
        "cost": serialize(p.cost) if p.cost else None,
        "result": serialize(p.result) if p.result else None,
    }
