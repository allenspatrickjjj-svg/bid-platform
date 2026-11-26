"""E2E 隔离种子：为默认租户种一个【测试治理主体】。

为何需要
--------
治理门禁（V1.0）下，正常租户治理端点（provision 租户身份 / 建角色 / 授权 /
授角色）都要求操作者是【该租户治理主体 + 租户成员】。而首个治理主体的建立
（一次性系统引导 → 孤儿租户治理）在 E2E 中被刻意保留为「不执行真实提升」的
红线：不把任何用户提升为 platform_admin、不自动把 platform_admin 加入租户。

但 dev 种子库中租户 1 已有成员（manager），并非孤儿，孤儿治理天然拒绝，
导致正常治理链路在 E2E 隔离库中无法启动。本模块在【仅 dev + 显式开启】下，
为默认租户种一个测试治理主体（manager），使正常治理端点可用；与生产的
「用户授权首个治理主体」流程互不冲突——生产绝不注入（双 env 门控）。

安全边界
--------
- 仅当 ``BID_E2E_SEED_GOVERNOR=1`` 且 ``APP_ENV`` 非 prod 时调用（main.py 门控）。
- 幂等：已存在治理主体则不重复创建。
- 只影响 E2E 隔离临时库；不写真实开发库、不进生产。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from models import (
    LegacyUserMembership,
    Tenant,
    TenantGovernanceGrant,
    User,
)


def _now_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")


def ensure_e2e_governor(db: Session, *, tenant_id: int = 1,
                        username: str = "manager") -> None:
    """确保默认租户存在一个测试治理主体（manager）。重复调用安全。"""
    tenant = db.query(Tenant).filter_by(id=tenant_id).first()
    actor = db.query(User).filter_by(username=username).first()
    if tenant is None or actor is None:
        return  # 种子用户尚未就绪（如全新库未跑 ensure_default_users）

    # 治理主体必须是租户成员（require_governor 的硬约束）
    if db.query(LegacyUserMembership.id).filter_by(
            tenant_id=tenant_id, user_id=actor.id).first() is None:
        db.add(LegacyUserMembership(
            user_id=actor.id, tenant_id=tenant_id, role_code="member"))
        db.flush()

    # 治理主体授权（幂等）
    if db.query(TenantGovernanceGrant.id).filter_by(
            tenant_id=tenant_id, user_id=actor.id).first() is None:
        db.add(TenantGovernanceGrant(
            tenant_id=tenant_id, user_id=actor.id, created_at=_now_iso()))

    db.commit()


def ensure_e2e_delivery_tenant(db: Session, *, tenant_id: int = 3,
                               code: str = "local-delivery-biz",
                               name: str = "Local Delivery Business Tenant") -> None:
    """幂等确保【交付租户】存在，且种子用户可在其上完整工作。重复调用安全。

    为何需要
    --------
    f168d9f 起前端默认租户收敛到交付租户（tenantStore.DEFAULT_TENANT_ID=3，
    与 deploy/local-prod 的 BID_LOCAL_PROVISION_BIZ_ADMIN_TENANT=3 对齐），
    且 api.js 的 request() 对所有请求统一注入 X-Tenant-ID。而 E2E 隔离
    backend 的种子只建默认租户 1（ensure_default_users），导致隔离库里
    租户 3 不存在 → 全部租户作用域请求 404「租户或资源不存在」，
    治理链（ tenants 1）与 UI 租户（3）错位。本函数把隔离库拓扑对齐交付库。

    语义（与生产 provisioning 分离，仅测试环境）
    ------------------------------------------
    - 租户存在性按 id 幂等判定：已存在（如 dev 库租户 3 已建）则整体跳过，
      绝不改建名/状态；不存在则以显式 id 落库（不依赖自增顺序，保证与
      DEFAULT_TENANT_ID 精确对齐）。
    - admin / manager / member 三个种子用户均获得该租户成员关系
      （require_legacy_tenant 的 resolve_tenant_for_user 只信服务端成员关系）。
    - manager 获得该租户治理主体授权（与租户 1 的 governor 种子同模式），
      使治理链（provision/角色/授权/绑定）可在交付租户上真实跑通。

    安全边界：仅当 BID_E2E_SEED_GOVERNOR=1 且 APP_ENV 非 prod 时由 main.py
    调用；只影响 E2E 隔离临时库，不写真实开发库、不进生产。
    """
    tenant = db.query(Tenant).filter_by(id=tenant_id).first()
    if tenant is None:
        db.add(Tenant(id=tenant_id, code=code, name=name, status="active"))
        db.flush()

    for username in ("admin", "manager", "member"):
        user = db.query(User).filter_by(username=username).first()
        if user is None:
            continue  # 种子用户尚未就绪
        if db.query(LegacyUserMembership.id).filter_by(
                tenant_id=tenant_id, user_id=user.id).first() is None:
            db.add(LegacyUserMembership(
                user_id=user.id, tenant_id=tenant_id, role_code="member"))
    db.flush()

    governor = db.query(User).filter_by(username="manager").first()
    if governor is not None and db.query(TenantGovernanceGrant.id).filter_by(
            tenant_id=tenant_id, user_id=governor.id).first() is None:
        db.add(TenantGovernanceGrant(
            tenant_id=tenant_id, user_id=governor.id, created_at=_now_iso()))

    db.commit()


def ensure_e2e_legacy_project(db: Session, *, tenant_id: int = 3,
                              project_id: int = 9001,
                              name: str = "E2E 映射项目") -> None:
    """幂等构造一对**已显式映射**的项目（canonical + legacy），供寻源类 spec 使用。

    为什么需要
    ----------
    产品只能挂 legacy ``projects``；而下拉只投影 canonical ``biz_projects``（含已桥接
    legacy）。两者 id 不同且禁止按名称/ID 相等猜测，故测试库必须先把两侧都造出来，
    再用 ``canonical_bridge.create_link`` 建立**真实映射记录**（带 evidence）。

    仅测试环境：main.py 在 BID_E2E_ISOLATED 时调用。权限位在此预置为 True（种子身份），
    其余校验（租户归属、实体存在、冲突检测、幂等）全部走真实实现。
    """
    from models import BizProject, Project
    from datetime import datetime, timezone
    _now = lambda: datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec='seconds')
    from canonical_bridge import create_link

    legacy = db.query(Project).filter(Project.id == project_id).first()
    if legacy is None:
        legacy = Project(id=project_id, tenant_id=tenant_id, name=name,
                         tenderer="E2E", description="E2E legacy 项目（隔离库）")
        db.add(legacy); db.commit()

    biz = db.query(BizProject).filter(BizProject.id == project_id).first()
    if biz is None:
        biz = BizProject(id=project_id, tenant_id=tenant_id, name=name,
                         code=f"E2E-{project_id}", description="E2E canonical 项目")
        db.add(biz); db.commit()

    # 启动阶段尚无 TenantUser（治理链在 spec 里才建），create_link 的实名
    # 校验必然失败。此处直接落**同构**映射记录：字段与 create_link 写出的完全一致，
    # 仅跳过「当时不存在的主体」这一步；唯一性/租户校验由 create_link 的专项测试
    # 覆盖，不在此重复实现第二套逻辑。
    from models import CanonicalEntityLink

    exists = (db.query(CanonicalEntityLink)
              .filter(CanonicalEntityLink.tenant_id == tenant_id,
                      CanonicalEntityLink.legacy_type == "project",
                      CanonicalEntityLink.legacy_id == legacy.id)
              .first())
    if exists is None:
        db.add(CanonicalEntityLink(
            tenant_id=tenant_id, legacy_type="project", legacy_id=legacy.id,
            canonical_type="biz_project", canonical_id=biz.id,
            link_source="manual", link_source_ref="e2e-seed",
            evidence="e2e-seed: 隔离库固定映射对（启动期无主体可签发）",
            created_by="system:e2e-seed", created_at=_now()))
        db.commit()
