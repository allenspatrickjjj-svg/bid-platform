"""租户级持久补授（biz_admin ``extra_permissions``）契约测试。

2026-11-02 裁决：tenant 3 biz_admin 需要自助登记 MCP 工具版本（``mcp.manage``），
但 **不全局放开**——``BIZ_ADMIN_PERMISSIONS`` 是全局集合，加进去会影响所有租户
并推翻 C-5.1「治理写不随业务管理员自动授予」的裁定。故引入租户级补授：
仅指定租户的 biz_admin 角色获得，且随启动期 provision 重放（能扛卷重建）。

本文件锁定四条不变量：
1. 补授生效且幂等；重放能补回被撤销的权限（持久性）。
2. 补授**不污染**全局 BIZ_ADMIN_PERMISSIONS；未配置补授的其他租户拿不到（租户级隔离）。
3. 未知权限点被拒，但**不中断**核心最小授权集的授予。
4. 系统独占权限点（tenant.manage / rbac.manage）**永不**通过补授下放（防经配置自我提权）。

服务层测试用独立内存 SQLite（StaticPool），绝不触碰真实库。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
import rbac as rbac_service
import tenant as tenant_service


@pytest.fixture()
def db():
    # 局部引擎名必须为 tmp_engine：test_test_isolation.py 的静态扫描禁止把
    # 真实 engine 绑到 create_all / drop_all（连注释里的字面量也会命中）。
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    s = S()
    rbac_service.ensure_system_rbac(s)
    yield s
    s.close()
    tmp_engine.dispose()


def _tenant_and_biz_admin_role(db, code: str = "t1"):
    """建租户 + 其自定义 biz_admin 角色，返回 (tenant_id, role_id)。"""
    t = tenant_service.create_tenant(db, code, f"租户{code}")
    role = rbac_service.create_role(db, t.id, "biz_admin", "业务管理员")
    return t.id, role.id


class TestExtraPermissionGranted:
    def test_extra_granted_and_idempotent(self, db):
        tid, rid = _tenant_and_biz_admin_role(db)
        r1 = rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])
        assert "mcp.manage" in r1["granted"]
        assert r1["rejected"] == []
        assert "mcp.manage" in rbac_service.role_permission_codes(db, rid)

        # 幂等重放：第二次不再 granted，转入 already
        r2 = rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])
        assert r2["granted"] == []
        assert "mcp.manage" in r2["already"]

    def test_replay_restores_revoked_extra(self, db):
        """启动期重放能补回被撤销的补授 —— 这是「能扛卷重建」的可执行证据。"""
        tid, rid = _tenant_and_biz_admin_role(db)
        rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])
        rbac_service.revoke_permission_from_role(db, rid, "mcp.manage")
        assert "mcp.manage" not in rbac_service.role_permission_codes(db, rid)

        r = rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])
        assert "mcp.manage" in r["granted"]
        assert "mcp.manage" in rbac_service.role_permission_codes(db, rid)


class TestTenantScopedNotGlobal:
    def test_global_biz_admin_set_not_polluted(self, db):
        """补授不得写回全局最小授权集（否则等于全局放开）。"""
        tid, rid = _tenant_and_biz_admin_role(db)
        rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])
        assert "mcp.manage" not in rbac_service.BIZ_ADMIN_PERMISSIONS

    def test_other_tenant_without_extra_does_not_get_it(self, db):
        """未配置补授的另一租户 biz_admin 拿不到 mcp.manage（租户级隔离）。"""
        tid, rid = _tenant_and_biz_admin_role(db, code="t1")
        rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage"])

        t2 = tenant_service.create_tenant(db, "t2", "租户t2")
        role2 = rbac_service.create_role(db, t2.id, "biz_admin", "业务管理员")
        rbac_service.provision_tenant_business_admin(db, t2.id, role2.id)
        codes2 = rbac_service.role_permission_codes(db, role2.id)
        assert "mcp.manage" not in codes2
        assert codes2 >= rbac_service.BIZ_ADMIN_PERMISSIONS


class TestRejectionGuards:
    def test_unknown_code_rejected_without_breaking_core(self, db):
        """未知编码被拒，但核心最小授权集仍完整授予（不因一个错码中断整体）。"""
        tid, rid = _tenant_and_biz_admin_role(db)
        r = rbac_service.provision_tenant_business_admin(
            db, tid, rid, extra_permissions=["mcp.manage", "no.such.perm"])
        assert r["rejected"] == ["no.such.perm"]
        codes = rbac_service.role_permission_codes(db, rid)
        assert "mcp.manage" in codes
        assert codes >= rbac_service.BIZ_ADMIN_PERMISSIONS

    def test_system_only_extras_rejected(self, db):
        """系统独占权限点永不通过补授下放 —— 杜绝经配置自我提权。"""
        tid, rid = _tenant_and_biz_admin_role(db)
        r = rbac_service.provision_tenant_business_admin(
            db, tid, rid,
            extra_permissions=["tenant.manage", "rbac.manage", "mcp.manage"])
        assert sorted(r["rejected"]) == ["rbac.manage", "tenant.manage"]
        codes = rbac_service.role_permission_codes(db, rid)
        assert "tenant.manage" not in codes
        assert "rbac.manage" not in codes
        assert "mcp.manage" in codes


class TestBaselineUnchanged:
    def test_without_extras_behavior_identical(self, db):
        """不传 extra_permissions 时行为与改动前完全一致（存量契约回归锁）。"""
        tid, rid = _tenant_and_biz_admin_role(db)
        rbac_service.provision_tenant_business_admin(db, tid, rid)
        r2 = rbac_service.provision_tenant_business_admin(db, tid, rid)
        assert r2["granted"] == []
        assert set(r2["already"]) == rbac_service.BIZ_ADMIN_PERMISSIONS
        assert "mcp.manage" not in rbac_service.role_permission_codes(db, rid)
