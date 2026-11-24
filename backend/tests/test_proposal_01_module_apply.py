"""TP-01 — 技术方案章节正文写入与版本控制。"""
from __future__ import annotations
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Tenant, User, Project, SchemeModule
from ai.apply_service import ApplyError
from ai.handlers.module_handler import apply_module_rewrite
from routers.proposal import list_modules, save_content


class _Ctx:
    def __init__(self, tenant_id): self.tenant_id = tenant_id


@pytest.fixture()
def env():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    t = Tenant(code=f"t-{uuid.uuid4().hex[:6]}", name="t"); db.add(t); db.flush()
    u = User(username=f"u-{uuid.uuid4().hex[:6]}", name="U", role="manager",
             password_hash="x"); db.add(u); db.flush()
    p = Project(tenant_id=t.id, name="P", tenderer="x", description="d"); db.add(p); db.flush()
    m = SchemeModule(tenant_id=t.id, project_id=p.id, name="技术方案", category="技术",
                     progress=0)
    db.add(m); db.commit()
    yield db, t, u, p, m
    db.close(); eng.dispose()


def _payload(module, content="正文草稿", ptype="scheme_module", version=None):
    return {"_target": {"type": ptype, "id": module.id, "project_id": module.project_id,
                        "version": int(module.version or 0) if version is None else version},
            "result": {"content": content}}


def test_apply_writes_content_and_bumps_version(env):
    db, t, u, p, m = env
    out = apply_module_rewrite(db, None, _payload(m), _Ctx(t.id))
    db.commit()
    db.refresh(m)
    assert m.content == "正文草稿" and m.version == 1
    assert out["version"] == 1


def test_apply_rejects_other_tenant(env):
    db, t, u, p, m = env
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, _payload(m), _Ctx(t.id + 999))
    assert ei.value.status_code == 403


def test_apply_rejects_project_mismatch(env):
    db, t, u, p, m = env
    bad = _payload(m); bad["_target"]["project_id"] = m.project_id + 999
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, bad, _Ctx(t.id))
    assert ei.value.code == "PROJECT_MISMATCH"


def test_apply_rejects_version_conflict(env):
    db, t, u, p, m = env
    apply_module_rewrite(db, None, _payload(m), _Ctx(t.id)); db.commit()
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, _payload(m, version=0), _Ctx(t.id))
    assert ei.value.code == "VERSION_CONFLICT"


def test_apply_rejects_empty_content(env):
    db, t, u, p, m = env
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, _payload(m, content="   "), _Ctx(t.id))
    assert ei.value.code == "EMPTY_CONTENT"


def test_apply_rejects_missing_target(env):
    db, t, u, p, m = env
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, {"result": {"content": "x"}}, _Ctx(t.id))
    assert ei.value.code == "APPLY_NOT_SUPPORTED"


def test_apply_rejects_wrong_target_type(env):
    db, t, u, p, m = env
    with pytest.raises(ApplyError) as ei:
        apply_module_rewrite(db, None, _payload(m, ptype="score_item"), _Ctx(t.id))
    assert ei.value.code == "UNSUPPORTED_TARGET_TYPE"


def test_manual_save_bumps_version(env):
    db, t, u, p, m = env
    out = save_content(m.id, {"content": "人工编辑", "expected_version": 0},
                       tenant_id=t.id, user=u, db=db)
    assert out["version"] == 1
    db.refresh(m)
    assert m.content == "人工编辑"


def test_manual_save_conflict(env):
    db, t, u, p, m = env
    save_content(m.id, {"content": "v1", "expected_version": 0},
                 tenant_id=t.id, user=u, db=db)
    with pytest.raises(HTTPException) as ei:
        save_content(m.id, {"content": "v2", "expected_version": 0},
                     tenant_id=t.id, user=u, db=db)
    assert ei.value.status_code == 409


def test_list_modules_scoped_to_tenant(env):
    db, t, u, p, m = env
    res = list_modules(p.id, tenant_id=t.id, user=u, db=db)
    assert [x["id"] for x in res["modules"]] == [m.id]
    other = Tenant(code=f"o-{uuid.uuid4().hex[:6]}", name="o"); db.add(other); db.commit()
    with pytest.raises(HTTPException) as ei:
        list_modules(p.id, tenant_id=other.id, user=u, db=db)
    assert ei.value.status_code == 404
