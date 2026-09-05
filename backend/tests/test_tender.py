"""TASK-014 — Tender / Document Domain 测试：Tender/Document/Section/Requirement + Tenant Isolation。

覆盖：
- Tender 创建（关联 BizProject，跨租户绑定拒绝）。
- TenderDocument 添加/列表。
- TenderSection 添加。
- Requirement 添加/列表。
- Tenant Isolation：跨租户访问拒绝。
- 边界：不实现 Scoring（TASK-015）/Strategy（TASK-016）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
import tenant as tenant_service
import enterprise as ent_service
import tender as tender_service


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


def _make_tender(db, t, title="某市智慧城市项目招标"):
    return tender_service.create_tender(db, t.id, title)


# =====================================================================
# Tender
# =====================================================================

class TestTender:

    def test_create_tender(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t, title="政务云平台招标")
        assert tdr.tenant_id == t.id and tdr.title == "政务云平台招标"
        assert tdr.status == "draft"

    def test_tender_with_biz_project(self, db):
        t = _make_tenant(db)
        p = ent_service.create_biz_project(db, t.id, "云平台项目")
        tdr = tender_service.create_tender(db, t.id, "云平台招标", biz_project_id=p.id)
        assert tdr.biz_project_id == p.id

    def test_cross_tenant_biz_project_binding_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        p_a = ent_service.create_biz_project(db, ta.id, "P-A")
        with pytest.raises(ent_service.CrossTenantError):
            tender_service.create_tender(db, tb.id, "招标", biz_project_id=p_a.id)

    def test_list_tenders_tenant_scoped(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        _make_tender(db, ta, "招标A")
        _make_tender(db, tb, "招标B")
        assert len(tender_service.list_tenders(db, ta.id)) == 1
        assert len(tender_service.list_tenders(db, tb.id)) == 1


# =====================================================================
# TenderDocument / Section / Requirement
# =====================================================================

class TestTenderDocuments:

    def test_add_and_list_documents(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        d = tender_service.add_tender_document(db, t.id, tdr.id, "招标文件.pdf", content="...")
        assert d.tender_id == tdr.id
        assert len(tender_service.list_tender_documents(db, t.id, tdr.id)) == 1

    def test_add_section_and_requirement(self, db):
        t = _make_tenant(db)
        tdr = _make_tender(db, t)
        s = tender_service.add_tender_section(db, t.id, tdr.id, "技术需求", order_index=0)
        r = tender_service.add_requirement(db, t.id, tdr.id, "云资源池",
                                           category="technical", section_id=s.id,
                                           content="≥1200 核 vCPU")
        assert r.tender_id == tdr.id and r.section_id == s.id
        reqs = tender_service.list_requirements(db, t.id, tdr.id)
        assert len(reqs) == 1 and reqs[0].name == "云资源池"


# =====================================================================
# Tenant Isolation
# =====================================================================

class TestTenderIsolation:

    def test_cross_tenant_tender_access_rejected(self, db):
        ta = _make_tenant(db, "ta")
        tb = _make_tenant(db, "tb")
        tdr_a = _make_tender(db, ta, "招标A")
        with pytest.raises(ent_service.CrossTenantError):
            tender_service.add_tender_document(db, tb.id, tdr_a.id, "x.pdf")
        with pytest.raises(ent_service.CrossTenantError):
            tender_service.add_requirement(db, tb.id, tdr_a.id, "要求")


# =====================================================================
# 边界：不实现 Scoring / Strategy
# =====================================================================

class TestBoundary:

    def test_no_scoring_or_strategy(self):
        assert not hasattr(tender_service, "create_score_card")
        assert not hasattr(tender_service, "create_strategy")
        assert not hasattr(tender_service, "ScoreItem")
