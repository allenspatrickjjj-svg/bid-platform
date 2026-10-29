"""V1.0-07 — 投标作战新域 REST API（Phase 1：Enterprise + Tender）。

TASK-007~017 新增的投标作战核心域此前只有服务层 + MCP 工具暴露，
本文件为其建立 HTTP REST 访问面，供前端对接（V1.0 产品化缺口）。

设计（对齐 TASK-007/008 既有约定）：
- 挂在 main.py 认证保护之下（全部要求登录）。
- 租户隔离沿用服务层 CrossTenantError（客户端传 tenant_id，服务层
  assert 归属；跨租户一律拒绝，返回 404 不暴露存在性）。
- 纯新增 router，不触碰 MCP 安全边界 / 现有业务 Router。

租户成员校验（V1.2.1 交付安全项 D2③，2026-10-23 用户裁决「发布前补齐」）：
- 上述服务层 assert 只证明「资源属于被声明的租户」，不证明「调用方属于
  该租户」——任意登录用户可传任意 tenant_id 跨租户读写。
- 全部端点（含 GET）现按 canonical 授权链补 ``resolve_tenant_for_user``：
  请求中的 tenant_id（path/query/body）只能作为「选择项」，成员关系只信
  服务端会话推导；非成员 → 404 不泄露存在性（无 tenant_id 的详情端点按
  资源自身租户校验）。

端点（Phase 1）：
  Enterprise
    GET    /api/tenants/{tid}/enterprises          列出租户企业
    POST   /api/tenants/{tid}/enterprises          创建企业
    GET    /api/enterprises/{eid}                  企业详情
  BizProject
    GET    /api/tenants/{tid}/projects             列出项目（可 ?enterprise_id=）
    POST   /api/tenants/{tid}/projects             创建项目
    GET    /api/projects/{pid}                     项目详情
  Tender
    GET    /api/tenants/{tid}/tenders              列出招标
    POST   /api/tenants/{tid}/tenders              创建招标
    GET    /api/tenders/{tid}                      招标详情
    GET    /api/tenders/{tid}/sections             招标章节
    POST   /api/tenders/{tid}/sections             新增章节
    GET    /api/tenders/{tid}/requirements         列出要求
    POST   /api/tenders/{tid}/requirements         新增要求
    PATCH  /api/tenders/{tid}/requirements/{rid}/check
                                                    人工核对废标自查项（Phase 59）
    GET    /api/tenants/{tid}/tenders/abolition-check-overview
                                                    废标自查核对状态招标级汇总
                                                    （Phase 60，只读，tender.read）
    GET    /api/tenders/{tid}/documents            列出招标文档
    POST   /api/tenders/{tid}/documents            新增招标文档
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db, serialize
from auth import require_password_current
from identity_bridge import resolve_principal
from legacy_tenant_http import resolve_tenant_for_user
import rbac as rbac_service
from enterprise import (
    EnterpriseError,
    EnterpriseNotFoundError,
    CrossTenantError as EntCrossTenant,
    add_project_member,
    create_biz_project,
    create_enterprise,
    delete_biz_project,
    get_biz_project,
    get_enterprise,
    list_biz_projects,
    list_enterprises,
    list_project_members,
    update_biz_project,
)
from tender import (
    TenderError,
    TenderNotFoundError,
    abolition_check_overview,
    add_requirement,
    add_tender_document,
    add_tender_section,
    create_tender,
    get_tender,
    list_requirements,
    list_tender_documents,
    list_tenders,
    set_requirement_check,
)

router = APIRouter(prefix="/api", tags=["bidops"])


def _err(e: Exception) -> HTTPException:
    """把企业/招标域错误映射为 HTTP 错误（跨租户 → 404 不暴露存在性）。

    HTTPException 原样穿透：成员校验（resolve_tenant_for_user）与 canonical
    写闸抛出的 HTTPException 经 except 捕获后由这里原样再抛，状态码/详情
    不被降级为 500。
    """
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, (EnterpriseNotFoundError, TenderNotFoundError)):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, (EntCrossTenant,)):
        return HTTPException(status_code=404, detail="资源不存在或无权访问")
    if isinstance(e, (EnterpriseError, TenderError)):
        return HTTPException(status_code=400, detail=str(e))
    return HTTPException(status_code=500, detail=str(e))


def _audit(db: Session, tenant_id: int, user, *, entity_type: str, action: str,
           entity_id: int | None = None, detail: str = "") -> None:
    """Phase 42：企业/项目/招标域写审计（主体取身份桥；无主体则记 None）。"""
    from audit_ops import audit_write, principal_of
    audit_write(db, tenant_id, entity_type=entity_type, action=action,
                principal=principal_of(db, tenant_id, user),
                entity_id=entity_id, detail=detail)


def _authorize(db: Session, user, requested, permission: str):
    """Canonical 授权链（fail closed）：成员校验 → 身份桥主体 → 按域 RBAC。

    非成员 404、未绑定身份主体 403、缺权限点 403。
    返回 ``(tenant_id, principal)``，principal 为 TenantUser（供服务端派生操作人）。
    """
    tenant_id = resolve_tenant_for_user(db, user.id, requested)
    principal = resolve_principal(db, user.id, tenant_id)
    if principal is None:
        raise HTTPException(status_code=403, detail="未绑定身份主体")
    if not rbac_service.has_permission(db, tenant_id, principal.id, permission):
        raise HTTPException(status_code=403, detail=f"缺少 {permission} 权限")
    return tenant_id, principal


# ---------------------------------------------------------------- Enterprise

@router.get("/tenants/{tenant_id}/enterprises")
def list_enterprise_api(tenant_id: int, db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(e) for e in list_enterprises(db, tenant_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/enterprises")
def create_enterprise_api(tenant_id: int, payload: dict = Body(...),
                          db: Session = Depends(get_db),
                          user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        ent = create_enterprise(
            db, tenant_id,
            code=payload.get("code", ""),
            name=payload.get("name", ""),
            industry=payload.get("industry", ""),
            scale=payload.get("scale", ""),
            description=payload.get("description", ""),
        )
        _audit(db, tenant_id, user, entity_type="enterprise", action="create",
               entity_id=ent.id, detail=f"code={payload.get('code', '')}")
        return serialize(ent)
    except Exception as e:
        raise _err(e)


@router.get("/enterprises/{enterprise_id}")
def get_enterprise_api(enterprise_id: int, db: Session = Depends(get_db),
                       user=Depends(require_password_current)):
    """企业详情（D2③：无 tenant_id，按资源自身租户校验调用方成员关系）。"""
    try:
        ent = get_enterprise(db, enterprise_id)
        resolve_tenant_for_user(db, user.id, ent.tenant_id)
        return serialize(ent)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- BizProject

@router.get("/tenants/{tenant_id}/projects")
def list_biz_project_api(tenant_id: int,
                         enterprise_id: int | None = Query(None),
                         db: Session = Depends(get_db),
                         user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(p) for p in list_biz_projects(db, tenant_id,
                                                        enterprise_id=enterprise_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/projects")
def create_biz_project_api(tenant_id: int, payload: dict = Body(...),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        p = create_biz_project(
            db, tenant_id,
            name=payload.get("name", ""),
            enterprise_id=payload.get("enterprise_id"),
            organization_id=payload.get("organization_id"),
            code=payload.get("code", ""),
            description=payload.get("description", ""),
        )
        _audit(db, tenant_id, user, entity_type="biz_project", action="create",
               entity_id=p.id, detail=f"code={payload.get('code', '')}")
        return serialize(p)
    except Exception as e:
        raise _err(e)


@router.get("/projects/{project_id}")
def get_biz_project_api(project_id: int, db: Session = Depends(get_db),
                        user=Depends(require_password_current)):
    """项目详情（D2③：无 tenant_id，按资源自身租户校验调用方成员关系）。"""
    try:
        p = get_biz_project(db, project_id)
        resolve_tenant_for_user(db, user.id, p.tenant_id)
        return serialize(p)
    except Exception as e:
        raise _err(e)


@router.patch("/tenants/{tenant_id}/projects/{project_id}")
def update_biz_project_api(tenant_id: int, project_id: int, payload: dict = Body(...),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    """更新 canonical BizProject 基础字段（V1.0-42 legacy 页写收敛面）。

    调用方必须是该租户成员（``resolve_tenant_for_user`` fail closed：非成员
    404 不泄露存在性）——bidops 既有端点缺此校验（见交付安全项），本端点
    及同批 delete 按 canonical 授权链补齐。
    """
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        p = update_biz_project(
            db, tenant_id, project_id,
            name=payload.get("name"),
            code=payload.get("code"),
            description=payload.get("description"),
        )
        _audit(db, tenant_id, user, entity_type="biz_project", action="update",
               entity_id=project_id,
               detail=",".join(k for k in ("name", "code", "description")
                               if k in payload))
        return serialize(p)
    except Exception as e:
        raise _err(e)


@router.delete("/tenants/{tenant_id}/projects/{project_id}")
def delete_biz_project_api(tenant_id: int, project_id: int,
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    """删除 canonical BizProject（调用方租户成员校验，同 update）。"""
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        delete_biz_project(db, tenant_id, project_id)
        _audit(db, tenant_id, user, entity_type="biz_project", action="delete",
               entity_id=project_id)
        return {"deleted": True, "project_id": project_id}
    except Exception as e:
        raise _err(e)


@router.get("/projects/{project_id}/members")
def list_project_members_api(project_id: int, tenant_id: int = Query(...),
                             db: Session = Depends(get_db),
                             user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(m) for m in list_project_members(db, tenant_id, project_id)]
    except Exception as e:
        raise _err(e)


@router.post("/projects/{project_id}/members")
def add_project_member_api(project_id: int, payload: dict = Body(...),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    try:
        m = add_project_member(
            db, payload.get("tenant_id"),
            project_id,
            payload.get("user_id"),
            role_code=payload.get("role_code", "member"),
        )
        _audit(db, payload.get("tenant_id"), user, entity_type="project_member",
               action="create", entity_id=getattr(m, "id", None),
               detail=f"project={project_id} user={payload.get('user_id')} "
                      f"role={payload.get('role_code', 'member')}")
        return serialize(m)
    except Exception as e:
        raise _err(e)


# ---------------------------------------------------------------- Tender

@router.get("/tenants/{tenant_id}/tenders")
def list_tender_api(tenant_id: int, db: Session = Depends(get_db),
                    user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(t) for t in list_tenders(db, tenant_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenants/{tenant_id}/tenders")
def create_tender_api(tenant_id: int, payload: dict = Body(...),
                      db: Session = Depends(get_db),
                      user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        t = create_tender(
            db, tenant_id,
            title=payload.get("title", ""),
            biz_project_id=payload.get("biz_project_id"),
            code=payload.get("code", ""),
            tenderer=payload.get("tenderer", ""),
            agency=payload.get("agency", ""),
            budget=payload.get("budget"),
            bid_deadline=payload.get("bid_deadline", ""),
            open_time=payload.get("open_time", ""),
        )
        _audit(db, tenant_id, user, entity_type="tender", action="create",
               entity_id=t.id, detail=f"code={payload.get('code', '')}")
        return serialize(t)
    except Exception as e:
        raise _err(e)


@router.get("/tenders/{tender_id}")
def get_tender_api(tender_id: int, db: Session = Depends(get_db),
                   user=Depends(require_password_current)):
    """招标详情（D2③：无 tenant_id，按资源自身租户校验调用方成员关系）。"""
    try:
        t = get_tender(db, tender_id)
        resolve_tenant_for_user(db, user.id, t.tenant_id)
        return serialize(t)
    except Exception as e:
        raise _err(e)


@router.get("/tenders/{tender_id}/sections")
def list_tender_sections_api(tender_id: int, tenant_id: int = Query(...),
                             db: Session = Depends(get_db),
                             user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        from models import TenderSection
        # 校验招标归属（跨租户 → 404）
        t = get_tender(db, tender_id)
        if t.tenant_id != tenant_id:
            raise EntCrossTenant("招标不属于该租户")
        secs = (db.query(TenderSection)
                .filter(TenderSection.tender_id == tender_id,
                        TenderSection.tenant_id == tenant_id)
                .order_by(TenderSection.order_index).all())
        return [serialize(s) for s in secs]
    except Exception as e:
        raise _err(e)


@router.post("/tenders/{tender_id}/sections")
def add_tender_section_api(tender_id: int, payload: dict = Body(...),
                           db: Session = Depends(get_db),
                           user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    try:
        sec = add_tender_section(
            db, payload.get("tenant_id"), tender_id,
            title=payload.get("title", ""),
            order_index=payload.get("order_index", 0),
            document_id=payload.get("document_id"),
            content=payload.get("content", ""),
        )
        _audit(db, payload.get("tenant_id"), user, entity_type="tender_section",
               action="create", entity_id=sec.id, detail=f"tender={tender_id}")
        return serialize(sec)
    except Exception as e:
        raise _err(e)


@router.get("/tenders/{tender_id}/requirements")
def list_tender_requirements_api(tender_id: int, tenant_id: int = Query(...),
                                 db: Session = Depends(get_db),
                                 user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(r) for r in list_requirements(db, tenant_id, tender_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenders/{tender_id}/requirements")
def add_tender_requirement_api(tender_id: int, payload: dict = Body(...),
                               db: Session = Depends(get_db),
                               user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    try:
        r = add_requirement(
            db, payload.get("tenant_id"), tender_id,
            name=payload.get("name", ""),
            category=payload.get("category", "technical"),
            section_id=payload.get("section_id"),
            requirement_type=payload.get("requirement_type", "must"),
            content=payload.get("content", ""),
            source_ref=payload.get("source_ref", ""),
        )
        _audit(db, payload.get("tenant_id"), user, entity_type="tender_requirement",
               action="create", entity_id=r.id, detail=f"tender={tender_id}")
        return serialize(r)
    except Exception as e:
        raise _err(e)


@router.patch("/tenders/{tender_id}/requirements/{requirement_id}/check")
def set_tender_requirement_check_api(tender_id: int, requirement_id: int,
                                     payload: dict = Body(...),
                                     db: Session = Depends(get_db),
                                     user=Depends(require_password_current)):
    """Phase 59：人工核对废标/否决自查项（满足/不满足/未核）。

    仅 category=disqualification 项可核对；普通要求返回 400。状态只能人工设置，
    核对人由服务端身份主体派生、时间由服务端生成（忽略客户端传入）。需 tender.write。
    """
    try:
        tenant_id, principal = _authorize(
            db, user, payload.get("tenant_id"), "tender.write")
        checked_by = getattr(principal, "name", None) or getattr(principal, "username", None)
        r = set_requirement_check(
            db, tenant_id, tender_id, requirement_id,
            str(payload.get("check_status", "")), checked_by=checked_by)
        _audit(db, tenant_id, user, entity_type="tender_requirement",
               action="check", entity_id=r.id,
               detail=f"tender={tender_id} check_status={r.check_status}")
        return serialize(r)
    except Exception as e:
        raise _err(e)


@router.get("/tenants/{tenant_id}/tenders/abolition-check-overview")
def abolition_check_overview_api(tenant_id: int, db: Session = Depends(get_db),
                                 user=Depends(require_password_current)):
    """Phase 60：废标/否决自查项核对状态「招标级」汇总（只读）。

    按招标汇总 disqualification 自查项的 satisfied/unsatisfied/unchecked
    计数与 last_checked_at，附全局 totals；无自查项的招标不列入。
    仅作「投标前逐条核对完毕」的人工把关提示，系统不据此判定废标。
    需 tender.read；无写操作、无审计。
    """
    try:
        _authorize(db, user, tenant_id, "tender.read")
        return abolition_check_overview(db, tenant_id)
    except Exception as e:
        raise _err(e)


@router.get("/tenders/{tender_id}/documents")
def list_tender_documents_api(tender_id: int, tenant_id: int = Query(...),
                              db: Session = Depends(get_db),
                              user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, tenant_id)
    try:
        return [serialize(d) for d in list_tender_documents(db, tenant_id, tender_id)]
    except Exception as e:
        raise _err(e)


@router.post("/tenders/{tender_id}/documents")
def add_tender_document_api(tender_id: int, payload: dict = Body(...),
                            db: Session = Depends(get_db),
                            user=Depends(require_password_current)):
    resolve_tenant_for_user(db, user.id, payload.get("tenant_id"))
    try:
        d = add_tender_document(
            db, payload.get("tenant_id"), tender_id,
            title=payload.get("title", ""),
            file_type=payload.get("file_type", "pdf"),
            content=payload.get("content", ""),
        )
        _audit(db, payload.get("tenant_id"), user, entity_type="tender_document",
               action="create", entity_id=d.id, detail=f"tender={tender_id}")
        return serialize(d)
    except Exception as e:
        raise _err(e)
