from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import require_legacy_tenant, resolve_tenant_for_user
from canonical_project import resolve_biz_project_for_user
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
    → 定位目标 **canonical BizProject**（资源存在性不泄露；绝不查 legacy Project）
    → 取资源的权威 tenant_id（**绝不**信任客户端 tenant 选择）
    → 校验 User 确实是该租户成员（fail closed）
    → 身份桥解析 TenantUser/principal
    → RBAC project.read
    → 返回看板

    跨租户 / 未绑定 / 无权限一律 404/403，不暴露资源存在性。

    权威收敛（§6）：项目唯一业务权威 = BizProject / biz_projects。legacy 集合
    （scores / products / tasks / inquiries / schemes / cost / result）尚未迁移到
    canonical 项目，返回空集合 + canonical_note，绝不伪造行。
    """
    p = resolve_biz_project_for_user(db, user, project_id)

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

    # canonical 权威收敛（§6）：项目身份取自 BizProject。legacy 集合（scores /
    # products / tasks / inquiries / schemes / cost / result）尚未随 canonical
    # 项目迁移，此处返回**空集合并显式标注**，绝不伪造行、绝不 resurrect legacy
    # Project 作为业务权威。
    return {
        "project": {
            "id": p.id,
            "tenant_id": p.tenant_id,
            "code": p.code,
            "name": p.name,
            "description": p.description,
            "status": p.status,
            "created_at": p.created_at,
            "source": "canonical:biz_projects",
        },
        "scores": [],
        "products": [],
        "tasks": [],
        "inquiries": [],
        "schemes": [],
        "cost": None,
        "result": None,
        "canonical_note": (
            "项目基础信息来自平台权威项目库；各项业务明细（评分/产品/任务等）"
            "正在向新数据体系迁移，迁移完成前此处显示为空，绝不虚构数据。"
            "项目的整体作战视图请前往「作战指挥台」查看。"
        ),
    }
