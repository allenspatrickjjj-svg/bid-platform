"""M1B 建项守卫：走真实链路（ImportSession → ImportSource → ImportField → preview → commit_session）。

不使用 mock preview：直接落 ImportField 行，让 preview() 走真实的 DB 读取与冲突计算。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import import_intel_service as svc
from database import Base
from models import BizProject, ImportField, ImportSession, ImportSource, Tenant


@pytest.fixture()
def env():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    t1 = Tenant(code="m1b-t1", name="T1", status="active")
    t2 = Tenant(code="m1b-t2", name="T2", status="active")
    db.add_all([t1, t2]); db.commit(); db.refresh(t1); db.refresh(t2)
    return db, t1, t2


def _seed_session(db, tenant_id, *, code, name="测试项目", sha="a" * 64):
    """真实落库：会话 + 来源 + 字段（preview 会自己读这些行）。"""
    s = ImportSession(tenant_id=tenant_id, status="parsed", created_by="tester")
    db.add(s); db.commit(); db.refresh(s)

    src = ImportSource(tenant_id=tenant_id, session_id=s.id,
                       filename="招标文件.docx", kind="docx", sha256=sha)
    db.add(src); db.commit(); db.refresh(src)

    for field, value in (("project_name", name), ("project_code", code),
                         ("tenderer", "某采购单位"), ("combined_text", "正文内容")):
        db.add(ImportField(tenant_id=tenant_id, session_id=s.id, field=field,
                           value=value, source_id=src.id, status="auto", confidence=0.9))
    db.commit()
    return s, src


def test_duplicate_code_rejected_with_real_project(env):
    db, t1, _ = env
    s1, _ = _seed_session(db, t1.id, code="ZHWZ-001", name="第一次")
    first = svc.commit_session(db, t1.id, s1.id)

    s2, _ = _seed_session(db, t1.id, code="ZHWZ-001", name="第二次")
    with pytest.raises(svc.DuplicateProjectCode) as ei:
        svc.commit_session(db, t1.id, s2.id)

    assert ei.value.code == "ZHWZ-001"
    assert ei.value.existing_id == first["project_id"]
    assert ei.value.existing_name == "第一次"


def test_cross_tenant_same_code_allowed(env):
    db, t1, t2 = env
    a, _ = _seed_session(db, t1.id, code="SAME-1")
    b, _ = _seed_session(db, t2.id, code="SAME-1")
    assert svc.commit_session(db, t1.id, a.id)["project_id"] != \
           svc.commit_session(db, t2.id, b.id)["project_id"]


def test_multiple_blank_codes_allowed_and_stored_as_null(env):
    db, t1, _ = env
    ids = []
    for raw in ("", "   "):
        s, _ = _seed_session(db, t1.id, code=raw)
        ids.append(svc.commit_session(db, t1.id, s.id)["project_id"])
    assert len(set(ids)) == 2
    assert all(db.get(BizProject, i).code is None for i in ids)   # 落 NULL，不是空串


def test_conflict_preserves_session_source_and_sha(env):
    db, t1, _ = env
    s1, _ = _seed_session(db, t1.id, code="KEEP-1", sha="b" * 64)
    svc.commit_session(db, t1.id, s1.id)

    s2, src2 = _seed_session(db, t1.id, code="KEEP-1", sha="c" * 64)
    with pytest.raises(svc.DuplicateProjectCode):
        svc.commit_session(db, t1.id, s2.id)

    assert db.get(ImportSession, s2.id) is not None                 # 会话保留
    kept = db.query(ImportSource).filter_by(session_id=s2.id).first()
    assert kept is not None and kept.sha256 == "c" * 64             # 文件与哈希保留


def test_recommit_is_idempotent(env):
    db, t1, _ = env
    s, _ = _seed_session(db, t1.id, code="IDEM-1")
    first = svc.commit_session(db, t1.id, s.id)
    again = svc.commit_session(db, t1.id, s.id)
    assert again["idempotent"] is True
    assert again["project_id"] == first["project_id"]
    assert db.query(BizProject).filter_by(tenant_id=t1.id, code="IDEM-1").count() == 1


def test_non_target_integrity_error_not_misreported(env, monkeypatch):
    """非 uq_biz_projects_tenant_code 的 IntegrityError 必须原样抛出。"""
    db, t1, _ = env
    s, _ = _seed_session(db, t1.id, code="FK-1")

    def boom():
        raise IntegrityError("INSERT", {}, Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(db, "commit", boom)
    with pytest.raises(IntegrityError):
        svc.commit_session(db, t1.id, s.id)
