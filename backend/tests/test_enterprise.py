"""TASK-013 — Enterprise / Project Domain 测试：Enterprise/BizProject/ProjectMember + Tenant Isolation。

覆盖：
- Enterprise CRUD 与租户归属。
- BizProject 创建、企业/组织归属（跨租户绑定拒绝）。
- ProjectMember 加入/列表（跨租户拒绝）。
- Tenant Isolation：跨租户访问/列表拒绝。
- 与 legacy Project 并存不冲突（legacy 表未被破坏）。
- 边界：不实现 Tender（TASK-014）。

服务层测试用独立内存 SQLite（不污染真实库）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service


@pytest.fixture()
def db():
    tmp_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    s = TmpSession()
    yield s
    s.close()
    tmp_engine.dispose()


def _make_tenant(db, code="t1"):
    return tenant_service.create_tenant(db, code, f"租户{code}")


def _make_enterprise(db, t, code="ent1"):
    return ent_service.create_enterprise(db, t.id, code, "某企业")


# =====================================================================
# Enterprise
# =====================================================================

class TestEnterprise:

    def test_create_enterprise(self, db):
        t = _make_tenant(db)
        e = ent_service.create_enterprise(db, t.id, "ent1", "某科技公司", industry="软件")
        assert e.tenant_id == t.id and e.code == "ent1"

    def test_duplicate_code_rejected(self, db):
        t = _make_tenant(db)
        ent_service.create_enterprise(db, t.id, "ent1", "企业A")
        with pytest.raises(ent_service.DuplicateEnterpriseError):
            ent_service.create_enterprise(db, t.id, "ent1", "重复")

    def test_list_enterprises_tenant_scoped(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        ent_service.create_enterprise(db, ta.id, "entA", "A企业")
        ent_service.create_enterprise(db, tb.id, "entB", "B企业")
        assert len(ent_service.list_enterprises(db, ta.id)) == 1
        assert len(ent_service.list_enterprises(db, tb.id)) == 1


# =====================================================================
# BizProject
# =====================================================================

class TestBizProject:

    def test_create_project(self, db):
        t = _make_tenant(db)
        e = _make_enterprise(db, t)
        p = ent_service.create_biz_project(db, t.id, "智慧城市项目", enterprise_id=e.id)
        assert p.tenant_id == t.id and p.enterprise_id == e.id

    def test_cross_tenant_enterprise_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        ent_a = ent_service.create_enterprise(db, ta.id, "entA", "A企业")
        # B 租户创建项目却绑定 A 的企业 → 拒绝
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.create_biz_project(db, tb.id, "项目", enterprise_id=ent_a.id)

    def test_cross_tenant_org_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        org_a = tenant_service.create_organization(db, ta.id, "orgA", "A部门")
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.create_biz_project(db, tb.id, "项目", organization_id=org_a.id)

    def test_list_projects_tenant_scoped(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        ent_service.create_biz_project(db, ta.id, "P-A")
        ent_service.create_biz_project(db, tb.id, "P-B")
        assert len(ent_service.list_biz_projects(db, ta.id)) == 1
        assert len(ent_service.list_biz_projects(db, tb.id)) == 1

    # ---- V1.0-42：legacy 页写收敛（update / delete canonical 面） ----

    def test_update_project_canonical_fields(self, db):
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "旧名称", code="C1", description="旧描述")
        u = ent_service.update_biz_project(db, t.id, p.id,
                                           name="新名称", code="C2", description="新描述")
        assert u.name == "新名称" and u.code == "C2" and u.description == "新描述"
        # 不传的字段保持原值（None = 不改，不是清空）
        u2 = ent_service.update_biz_project(db, t.id, p.id, name="再改一次")
        assert u2.name == "再改一次" and u2.code == "C2"

    def test_update_project_empty_name_rejected(self, db):
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "项目")
        with pytest.raises(ent_service.EnterpriseError):
            ent_service.update_biz_project(db, t.id, p.id, name="   ")

    def test_update_project_cross_tenant_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a = ent_service.create_biz_project(db, ta.id, "P-A")
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.update_biz_project(db, tb.id, p_a.id, name="越权改名")

    def test_update_project_not_found(self, db):
        t = _make_tenant(db)
        with pytest.raises(ent_service.BizProjectNotFoundError):
            ent_service.update_biz_project(db, t.id, 999999, name="x")

    def test_delete_project(self, db):
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "待删除")
        ent_service.delete_biz_project(db, t.id, p.id)
        with pytest.raises(ent_service.BizProjectNotFoundError):
            ent_service.get_biz_project(db, p.id)

    def test_delete_project_cross_tenant_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a = ent_service.create_biz_project(db, ta.id, "P-A")
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.delete_biz_project(db, tb.id, p_a.id)


# =====================================================================
# ProjectMember
# =====================================================================

class TestProjectMember:

    def test_add_member(self, db):
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "项目")
        u = tenant_service.create_tenant_user(db, t.id, "alice", "pw123456", name="Alice")
        m = ent_service.add_project_member(db, t.id, p.id, u.id, role_code="member")
        assert m.project_id == p.id and m.user_id == u.id

    def test_cross_tenant_member_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a = ent_service.create_biz_project(db, ta.id, "P-A")
        u_b = tenant_service.create_tenant_user(db, tb.id, "bob", "pw", name="Bob")
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.add_project_member(db, ta.id, p_a.id, u_b.id)

    def test_list_members_requires_same_tenant(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a = ent_service.create_biz_project(db, ta.id, "P-A")
        # B 租户尝试列出 A 项目的成员 → 跨租户拒绝
        with pytest.raises(ent_service.CrossTenantError):
            ent_service.list_project_members(db, tb.id, p_a.id)


# =====================================================================
# 边界：legacy 并存 + 不实现 Tender
# =====================================================================

class TestBoundary:

    def test_legacy_project_not_broken(self, db):
        """legacy `projects` 表（V0.1 单体业务）未被破坏，与新 biz_projects 并存。"""
        from models import Project as LegacyProject, BizProject
        assert LegacyProject.__tablename__ == "projects"
        assert BizProject.__tablename__ == "biz_projects"
        assert LegacyProject is not BizProject   # 两个独立类

    def test_no_tender_domain(self):
        """本阶段未实现 Tender（TASK-014）。"""
        assert not hasattr(ent_service, "create_tender")
        assert not hasattr(ent_service, "Tender")
