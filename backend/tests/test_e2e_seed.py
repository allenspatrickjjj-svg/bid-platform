"""E2E 隔离种子测试（ensure_e2e_delivery_tenant / ensure_e2e_governor）。

背景（f168d9f → 33 项 browser-e2e 存量失败清算）：
前端默认租户收敛到交付租户 3 且 request() 全局注入 X-Tenant-ID，而 E2E 隔离
backend 种子只建默认租户 1 → 隔离库租户 3 缺失 → 全部租户作用域请求 404。
ensure_e2e_delivery_tenant 把隔离库拓扑对齐交付库（租户存在 + 种子用户成员
+ manager 治理主体）。本测试固化其不变量：

  1. 全新库：显式落租户 3（code/name/status），三种子用户获成员关系，
     manager 获治理主体授权；
  2. 幂等：重复调用不产生重复成员关系 / 授权 / 租户行；
  3. 已存在租户 3（如 dev 库）：整体跳过，绝不改建名 / 状态；
  4. 种子用户缺失（如仅 admin）：不崩溃，可用用户仍获成员关系。

隔离：独立内存 SQLite engine + StaticPool，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from e2e_seed import ensure_e2e_delivery_tenant, ensure_e2e_governor
from models import LegacyUserMembership, Tenant, TenantGovernanceGrant, User


@pytest.fixture()
def seed_db():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    try:
        # 模拟 ensure_default_users 的最小产出：默认租户 1 + 三个种子用户 +
        # 三用户的租户 1 成员关系（不含 manager 治理主体，由 governor 种子补）。
        # 注意：users 与 memberships（user= 关系）必须同批落库——legacy_tenant_access
        # 的 before_flush 守卫会对「无关联 membership 的新 User」自动补插默认租户，
        # 与夹具的显式租户 id 冲突（UNIQUE tenants.id）。
        tenant = Tenant(id=1, code="legacy-default-v1",
                        name="Legacy Default Tenant", status="active")
        users = [
            User(id=1, username="admin", password_hash="x", role="admin"),
            User(id=2, username="manager", password_hash="x", role="manager"),
            User(id=3, username="member", password_hash="x", role="member"),
        ]
        db.add(tenant)
        db.add_all(users)
        db.add_all([
            LegacyUserMembership(user=u, tenant_id=1, role_code="member")
            for u in users
        ])
        db.commit()
        yield db
    finally:
        db.close()
        tmp_engine.dispose()


def _membership_count(db: Session, tenant_id: int) -> int:
    return db.query(LegacyUserMembership).filter_by(tenant_id=tenant_id).count()


def _governor_grants(db: Session, tenant_id: int) -> list[int]:
    return [g.user_id for g in db.query(TenantGovernanceGrant).filter_by(tenant_id=tenant_id)]


def test_delivery_tenant_topology_on_fresh_db(seed_db):
    """全新库：租户 3 显式落库 + 三种子用户成员 + manager 治理主体。"""
    ensure_e2e_delivery_tenant(seed_db)

    tenant = seed_db.query(Tenant).filter_by(id=3).first()
    assert tenant is not None
    assert tenant.code == "local-delivery-biz"
    assert tenant.name == "Local Delivery Business Tenant"
    assert tenant.status == "active"

    # 三个种子用户均获得交付租户成员关系（require_legacy_tenant 只信服务端成员关系）
    assert _membership_count(seed_db, 3) == 3
    members = {m.user_id for m in seed_db.query(LegacyUserMembership).filter_by(tenant_id=3)}
    assert members == {1, 2, 3}

    # manager 为交付租户治理主体（治理链可在交付租户上真实跑通）
    assert _governor_grants(seed_db, 3) == [2]

    # 租户 1 拓扑不受影响（governor 种子另跑，本函数不碰）
    assert _membership_count(seed_db, 1) == 3
    assert _governor_grants(seed_db, 1) == []


def test_delivery_tenant_idempotent(seed_db):
    """幂等：重复调用不产生重复成员关系 / 授权 / 租户行。"""
    ensure_e2e_delivery_tenant(seed_db)
    ensure_e2e_delivery_tenant(seed_db)
    ensure_e2e_delivery_tenant(seed_db)

    assert seed_db.query(Tenant).filter_by(code="local-delivery-biz").count() == 1
    assert _membership_count(seed_db, 3) == 3
    assert _governor_grants(seed_db, 3) == [2]


def test_delivery_tenant_existing_is_untouched(seed_db):
    """租户 3 已存在（如 dev 库）：整体跳过，绝不改建名 / 状态。"""
    seed_db.add(Tenant(id=3, code="pre-existing", name="既有租户", status="disabled"))
    seed_db.commit()

    ensure_e2e_delivery_tenant(seed_db)

    tenant = seed_db.query(Tenant).filter_by(id=3).first()
    assert tenant.code == "pre-existing"
    assert tenant.name == "既有租户"
    assert tenant.status == "disabled"
    # 已存在租户仍补齐成员关系与治理主体（幂等语义：存在性按 id 判定）
    assert _membership_count(seed_db, 3) == 3
    assert _governor_grants(seed_db, 3) == [2]


def test_delivery_tenant_tolerates_missing_seed_users(seed_db):
    """种子用户缺失（如仅 admin）：不崩溃，可用用户仍获成员关系。"""
    for uid in (2, 3):
        seed_db.query(User).filter_by(id=uid).delete()
    seed_db.query(LegacyUserMembership).filter_by(user_id=2).delete()
    seed_db.query(LegacyUserMembership).filter_by(user_id=3).delete()
    seed_db.commit()

    ensure_e2e_delivery_tenant(seed_db)

    tenant = seed_db.query(Tenant).filter_by(id=3).first()
    assert tenant is not None
    assert _membership_count(seed_db, 3) == 1  # 仅 admin
    # manager 缺失 → 不建治理主体授权，但函数不失败
    assert _governor_grants(seed_db, 3) == []


def test_governor_seed_still_works_on_default_tenant(seed_db):
    """原有 governor 种子语义不回退：manager 成为默认租户治理主体。"""
    ensure_e2e_governor(seed_db, tenant_id=1)
    assert _governor_grants(seed_db, 1) == [2]
    assert _membership_count(seed_db, 1) == 3
