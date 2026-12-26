"""REPAIR-28 — AI 任务项目归属与项目过滤测试。

覆盖：显式归属、input 推导、项目过滤隔离、跨租户隔离、无归属不猜测。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import job as job_mod
import seed as seed_mod
from database import Base
from models import AIJob, BizProject, Tender, Tenant


@pytest.fixture()
def db(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    session = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    yield session
    session.close()
    tmp_engine.dispose()


def _tenant(session, code="r28"):
    t = Tenant(code=code, name=f"租户{code}", status="active")
    session.add(t); session.commit(); session.refresh(t)
    return t


def test_explicit_project_and_tender_persisted(db):
    t = _tenant(db)
    p = BizProject(tenant_id=t.id, name="P", code="P28", status="active")
    db.add(p); db.commit(); db.refresh(p)
    tender = Tender(tenant_id=t.id, biz_project_id=p.id, code="T28", title="招标")
    db.add(tender); db.commit(); db.refresh(tender)

    j = job_mod.create_job(db, t.id, "tender_ops", capability="loop",
                           input_data={"tender_id": tender.id},
                           tender_id=tender.id, biz_project_id=p.id,
                           source="flywheel", created_by="admin")
    assert j.biz_project_id == p.id
    assert j.tender_id == tender.id
    assert j.source == "flywheel" and j.created_by == "admin"


def test_tender_id_derived_from_input_only(db):
    t = _tenant(db, "r28b")
    j = job_mod.create_job(db, t.id, "tender_ops",
                           input_data={"tender_id": 42, "project_id": 7})
    assert j.tender_id == 42
    assert j.biz_project_id == 7


def test_no_guess_when_absent(db):
    t = _tenant(db, "r28c")
    j = job_mod.create_job(db, t.id, "ai_review", input_data={"foo": "bar"})
    assert j.biz_project_id is None and j.tender_id is None


def test_list_jobs_project_filter_isolates(db):
    t = _tenant(db, "r28d")
    a = job_mod.create_job(db, t.id, "tender_ops", biz_project_id=1, tender_id=1)
    b = job_mod.create_job(db, t.id, "tender_ops", biz_project_id=2, tender_id=2)
    job_mod.create_job(db, t.id, "ai_review")   # 无归属

    only_a = job_mod.list_jobs(db, t.id, project_id=1)
    assert [j.id for j in only_a] == [a.id]
    assert [j.id for j in job_mod.list_jobs(db, t.id, project_id=2)] == [b.id]
    assert len(job_mod.list_jobs(db, t.id)) == 3


def test_list_jobs_tenant_isolated(db):
    t1, t2 = _tenant(db, "r28e"), _tenant(db, "r28f")
    job_mod.create_job(db, t1.id, "tender_ops", biz_project_id=9)
    job_mod.create_job(db, t2.id, "tender_ops", biz_project_id=9)
    assert len(job_mod.list_jobs(db, t1.id)) == 1
    assert len(job_mod.list_jobs(db, t2.id)) == 1
    assert job_mod.list_jobs(db, t1.id)[0].tenant_id == t1.id


def test_pagination_limits_results(db):
    """REPAIR-31：limit/offset 服务端分页，不改变默认全量语义。"""
    t = _tenant(db, "r31")
    for i in range(5):
        job_mod.create_job(db, t.id, "tender_ops", biz_project_id=1)
    assert len(job_mod.list_jobs(db, t.id)) == 5
    assert len(job_mod.list_jobs(db, t.id, limit=2)) == 2
    page2 = job_mod.list_jobs(db, t.id, limit=2, offset=2)
    assert len(page2) == 2
    assert page2[0].id > job_mod.list_jobs(db, t.id, limit=2)[1].id
    assert len(job_mod.list_jobs(db, t.id, limit=999)) == 5  # 上限不放大结果
