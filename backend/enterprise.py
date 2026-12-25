"""TASK-013 — Enterprise / Project Domain 服务层。

职责（docs/task-roadmap.md）：
- Enterprise（企业）、Organization（组织，复用 TASK-007）、BizProject（业务项目）、
  ProjectMember（项目成员）的多租户业务域。
- 所有操作按 tenant_id 隔离，跨租户默认拒绝。
- 与 TASK-007 ResourceOwnership 衔接：项目可显式挂到租户资源归属。

边界：
- 与 legacy `projects` 表（V0.1 单体业务）并存但不混用；
- 本 TASK 只建业务域基础，不实现 Tender（TASK-014）/Scoring（TASK-015）等。
"""
from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import serialize
from models import (
    BizProject,
    Enterprise,
    ProjectMember,
)
from tenant import get_tenant, get_organization, get_tenant_user


# ----------------------------------------------------------------------
# 领域错误
# ----------------------------------------------------------------------

class EnterpriseError(Exception):
    """业务域基础错误。"""


class EnterpriseNotFoundError(EnterpriseError):
    """企业不存在。"""


class BizProjectNotFoundError(EnterpriseError):
    """业务项目不存在。"""


class DuplicateProjectCode(EnterpriseError):
    """并发/重复提交导致项目编号冲突（由数据库唯一索引兜底）。"""


class DuplicateEnterpriseError(EnterpriseError):
    """企业编码冲突。"""


class CrossTenantError(EnterpriseError):
    """跨租户绑定/访问被拒绝。"""


# ----------------------------------------------------------------------
# Enterprise
# ----------------------------------------------------------------------

def create_enterprise(db: Session, tenant_id: int, code: str, name: str,
                      industry: str = "", scale: str = "", description: str = "") -> Enterprise:
    code = (code or "").strip()
    name = (name or "").strip()
    if not code or not name:
        raise EnterpriseError("企业编码与名称不能为空")
    get_tenant(db, tenant_id)
    if db.query(Enterprise).filter(Enterprise.code == code).first():
        raise DuplicateEnterpriseError(f"企业编码已存在: {code}")
    e = Enterprise(tenant_id=tenant_id, code=code, name=name,
                   industry=industry, scale=scale, description=description)
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def get_enterprise(db: Session, enterprise_id: int) -> Enterprise:
    e = db.query(Enterprise).filter(Enterprise.id == enterprise_id).first()
    if not e:
        raise EnterpriseNotFoundError(f"企业不存在: {enterprise_id}")
    return e


def list_enterprises(db: Session, tenant_id: int) -> list[Enterprise]:
    return (db.query(Enterprise)
            .filter(Enterprise.tenant_id == tenant_id)
            .order_by(Enterprise.id).all())


def _assert_enterprise_tenant(db, tenant_id: int, enterprise_id: int) -> Enterprise:
    e = get_enterprise(db, enterprise_id)
    if e.tenant_id != tenant_id:
        raise CrossTenantError("企业不属于指定租户，拒绝跨租户访问")
    return e


# ----------------------------------------------------------------------
# BizProject
# ----------------------------------------------------------------------

def create_biz_project(db: Session, tenant_id: int, name: str,
                       enterprise_id: int | None = None,
                       organization_id: int | None = None,
                       code: str = "", description: str = "") -> BizProject:
    name = (name or "").strip()
    if not name:
        raise EnterpriseError("项目名称不能为空")
    get_tenant(db, tenant_id)
    if enterprise_id is not None:
        _assert_enterprise_tenant(db, tenant_id, enterprise_id)
    if organization_id is not None:
        o = get_organization(db, organization_id)
        if o.tenant_id != tenant_id:
            raise CrossTenantError("组织不属于指定租户，拒绝跨租户绑定")
    # 144027 唯一索引契约：空白项目编号必须规范化成 NULL。
    # 唯一索引 (tenant_id, code) 把 NULL 视为互不相等、而空串会互相冲突；
    # 未初始化编号的项目必须可并存。显式编号仅去除首尾空白。
    code = (code or "").strip() or None
    p = BizProject(tenant_id=tenant_id, name=name,
                   enterprise_id=enterprise_id, organization_id=organization_id,
                   code=code, description=description)
    db.add(p)
    try:
        db.commit()
    except IntegrityError:
        # 并发建项：应用层预查在竞态下不可靠，唯一索引 uq_biz_projects_tenant_code
        # 才是最终防线。转成领域异常 → 路由层映射 409，而不是 500。
        db.rollback()
        raise DuplicateProjectCode(f"项目编号已存在：{(code or '').strip()}") from None
    db.refresh(p)
    return p


def get_biz_project(db: Session, project_id: int) -> BizProject:
    p = db.query(BizProject).filter(BizProject.id == project_id).first()
    if not p:
        raise BizProjectNotFoundError(f"业务项目不存在: {project_id}")
    return p


def list_biz_projects(db: Session, tenant_id: int,
                      enterprise_id: int | None = None) -> list[BizProject]:
    q = db.query(BizProject).filter(BizProject.tenant_id == tenant_id)
    if enterprise_id is not None:
        _assert_enterprise_tenant(db, tenant_id, enterprise_id)
        q = q.filter(BizProject.enterprise_id == enterprise_id)
    return q.order_by(BizProject.id).all()


def _assert_project_tenant(db, tenant_id: int, project_id: int) -> BizProject:
    p = get_biz_project(db, project_id)
    if p.tenant_id != tenant_id:
        raise CrossTenantError("项目不属于指定租户，拒绝跨租户访问")
    return p


def update_biz_project(db: Session, tenant_id: int, project_id: int,
                       name: str | None = None, code: str | None = None,
                       description: str | None = None) -> BizProject:
    """更新 canonical BizProject 的基础字段（租户归属 fail closed）。

    只允许改 canonical 模型自身字段（name / code / description）；
    legacy 专属字段（stage / risk_level / completion 等）在 canonical 无对应
    概念，不接受写入（调用方传了也忽略——不猜测、不落 legacy 语义）。
    """
    p = _assert_project_tenant(db, tenant_id, project_id)
    if name is not None:
        name = (name or "").strip()
        if not name:
            raise EnterpriseError("项目名称不能为空")
        p.name = name
    if code is not None:
        p.code = code or ""
    if description is not None:
        p.description = description
    db.commit()
    db.refresh(p)
    return p


def delete_biz_project(db: Session, tenant_id: int, project_id: int) -> None:
    """删除 canonical BizProject（租户归属 fail closed；级联由 ORM 关系处理）。"""
    p = _assert_project_tenant(db, tenant_id, project_id)
    db.delete(p)
    db.commit()


# ----------------------------------------------------------------------
# ProjectMember（项目成员）
# ----------------------------------------------------------------------

def add_project_member(db: Session, tenant_id: int, project_id: int,
                       user_id: int, role_code: str = "member") -> ProjectMember:
    """把用户加入项目（强校验同租户）。"""
    p = _assert_project_tenant(db, tenant_id, project_id)
    u = get_tenant_user(db, user_id)
    if u.tenant_id != tenant_id:
        raise CrossTenantError("用户不属于指定租户，拒绝跨租户绑定")
    dup = (db.query(ProjectMember)
           .filter(ProjectMember.tenant_id == tenant_id,
                   ProjectMember.project_id == project_id,
                   ProjectMember.user_id == user_id)
           .first())
    if dup:
        raise EnterpriseError("该用户已是项目成员")
    m = ProjectMember(tenant_id=tenant_id, project_id=project_id,
                      user_id=user_id, role_code=role_code or "member")
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def list_project_members(db: Session, tenant_id: int, project_id: int) -> list[ProjectMember]:
    _assert_project_tenant(db, tenant_id, project_id)
    return (db.query(ProjectMember)
            .filter(ProjectMember.tenant_id == tenant_id,
                    ProjectMember.project_id == project_id)
            .order_by(ProjectMember.id).all())


def remove_project_member(db: Session, member_id: int) -> None:
    m = db.query(ProjectMember).filter(ProjectMember.id == member_id).first()
    if not m:
        raise EnterpriseError("项目成员不存在")
    db.delete(m)
    db.commit()


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------

def _enterprise_dict(e: Enterprise) -> dict:
    return serialize(e)


def _biz_project_dict(p: BizProject) -> dict:
    return serialize(p)


def _member_dict(m: ProjectMember) -> dict:
    return serialize(m)
