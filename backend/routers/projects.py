from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db, serialize
from models import Project
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
import rbac as rbac_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("")
def list_projects(db: Session = Depends(get_db), user = Depends(require_password_current)):
    projects = db.query(Project).order_by(Project.days_left).all()
    return [serialize(p) for p in projects]


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: int, db: Session = Depends(get_db), user = Depends(require_password_current)):
    # 身份桥校验 / 权限验证（fail closed，符合 Phase 33 安全模型）
    tenant_id = resolve_tenant_for_user(db, user.id, project_id)
    principal = resolve_principal(db, user.id, tenant_id)
    if not principal:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    # RBAC 权限验证（使用最小权限 project.read）
    if not rbac_service.has_permission(db, tenant_id, principal.id, "project.read"):
        raise HTTPException(status_code=403, detail="缺少 project.read 权限")
    # 项目必须存在且属于当前租户（不泄露跨租户存在性）
    p = db.query(Project).filter(Project.id == project_id, Project.tenant_id == tenant_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="资源不存在或不属于当前租户")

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
