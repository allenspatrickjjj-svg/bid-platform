"""V1.0-25 — SafeJSONResponse 测试：孤立代理字符不再导致接口 500。

真实浏览器回归发现 `GET /api/tenants/{tid}/jobs` 偶发 500：
外部 AI 回传 / 历史入库的结果夹带孤立代理字符（lone surrogate U+D800–DFFF），
FastAPI 默认 JSONResponse 以 ensure_ascii=False + UTF-8 编码时抛
UnicodeEncodeError。SafeJSONResponse 在编码失败时递归净化（U+FFFD）重试。
"""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
import tenant as tenant_service
import main as app_main
import job as job_service


def _make_client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    return c, db


def _auth(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_jobs_with_lone_surrogate_result_does_not_500(monkeypatch):
    """job 结果含孤立代理字符时，GET /jobs 仍应 200 且输出可正常 UTF-8 解码。"""
    c, db = _make_client(monkeypatch)
    h = _auth(c)
    t = tenant_service.create_tenant(db, "sur1", "代理租户")
    db.commit()
    # 租户端点要求成员关系；admin 默认只在默认租户内，此处补成员关系（非放宽授权）
    from models import User, LegacyUserMembership
    _admin = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=_admin.id, tenant_id=t.id, role_code="member"))
    db.commit()

    # 构造含孤立代理字符的 job result（模拟外部 AI 回传 / 历史脏数据）
    job = job_service.create_job(db, t.id, "external_task",
                                 input_data={"solution_id": None})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": "确收链路\udca1最终版正文\ud800"})
    db.commit()

    r = c.get(f"/api/tenants/{t.id}/jobs", headers=h)
    assert r.status_code == 200, f"孤立代理不应导致 500，实际 {r.status_code}: {r.text[:200]}"
    # 原始响应体必须是合法 UTF-8（r.content 已成功解码）
    body = r.content.decode("utf-8")
    assert not any(0xD800 <= ord(ch) <= 0xDFFF for ch in body), "响应不应含孤立代理字符"
    data = r.json()
    assert len(data) == 1
    # 内容被净化为替换字符（结构保留、不伪造语义）
    assert "确收链路" in data[0]["result"]["content"]


def test_normal_response_unchanged(monkeypatch):
    """正常中文/Emoji 响应不受影响（正常路径零额外开销）。"""
    c, db = _make_client(monkeypatch)
    h = _auth(c)
    t = tenant_service.create_tenant(db, "sur2", "正常租户")
    db.commit()
    from models import User, LegacyUserMembership
    _admin = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=_admin.id, tenant_id=t.id, role_code="member"))
    db.commit()
    job = job_service.create_job(db, t.id, "external_task", input_data={})
    job_service.transition_job(db, job.id, "running")
    job_service.transition_job(db, job.id, "awaiting_review")
    job_service.set_job_result(db, job.id, {"content": "正常中文与🎯emoji保持不变"})
    db.commit()

    r = c.get(f"/api/tenants/{t.id}/jobs", headers=h)
    assert r.status_code == 200, r.text
    assert "正常中文与🎯emoji保持不变" in r.json()[0]["result"]["content"]
