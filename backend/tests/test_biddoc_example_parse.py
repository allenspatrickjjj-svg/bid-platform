"""REGRESSION: 「示例一键解析」（无文件/无原文）必须返回确定性 simulated 演示数据。

背景：42e3d31 把「未配置大模型」的回退改为 `_unparsed_analysis`（绝不返回虚构项目），
但前端「使用示例一键解析」按钮只提交 filename（不提交 file/text），
导致示例请求落入 unparsed 分支（项目名称为空、0 评分项），biddoc-score-closed-loop
E2E 步骤 1 在本机与 CI 均复现失败。

修复契约：
- 仅当既无文件又无原文（示例按钮请求）时装载 SAMPLE_DOC 并走 `_simulate_analysis`；
- 真实上传/粘贴（含上传空文件）仍走诚实回退，绝不返回演示项目信息；
- 示例请求不调用大模型（配置了 Provider 也不漂移）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import tenant as tenant_service
from auth import create_session, hash_password
from database import Base, get_db
from models import LegacyUserMembership, User
from routers import biddoc as biddoc_router

SAMPLE_PROJECT = "某市智慧城市政务云平台建设项目"


class UnavailableAIService:
    def __init__(self):
        self.calls = []

    def is_available(self, capability):
        return False

    def generate_with_fallback(self, capability, **kwargs):
        self.calls.append((capability, kwargs))
        raise RuntimeError("provider not configured")


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    tenant = tenant_service.create_tenant(db, "ex-a", "Example A")
    user = User(username="ex-admin", password_hash=hash_password("password"), role="admin")
    db.add_all([user, LegacyUserMembership(user=user, tenant_id=tenant.id, role_code="member")])
    db.commit()
    token = create_session(db, user.id)
    fake = UnavailableAIService()
    monkeypatch.setattr(biddoc_router, "get_service", lambda: fake)
    app_main.app.dependency_overrides[get_db] = lambda: db
    yield (
        TestClient(app_main.app),
        db,
        fake,
        {"Authorization": f"Bearer {token}"},
    )
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def test_sample_button_request_returns_simulated_demo_analysis(client):
    http, _db, fake, headers = client
    # 前端「使用示例一键解析」：runAnalyze(null, null) 仅提交 filename
    response = http.post("/api/biddoc/analyze", headers=headers, data={
        "filename": "某市政务云项目_招标文件.pdf",
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["engine"] == "simulated"
    assert payload["project_info"]["project_name"] == SAMPLE_PROJECT
    assert len(payload["score_items"]) == 9
    assert sum(item["max"] for item in payload["score_items"]) == 100
    assert len(payload["abolishments"]) == 4
    assert "演示数据" in payload["note"]
    # 示例解析是确定性演示：不调用大模型
    assert fake.calls == []


def test_real_text_without_provider_never_returns_demo_project(client):
    http, _db, _fake, headers = client
    response = http.post("/api/biddoc/analyze", headers=headers, data={
        "filename": "真实招标.txt",
        "text": "本项目要求核心设备满足等保三级要求。",
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["engine"] == "none"
    assert payload["project_info"]["project_name"] == ""
    assert payload["score_items"] == []
    assert SAMPLE_PROJECT not in response.text


def test_uploaded_empty_file_stays_unparsed(client):
    http, _db, _fake, headers = client
    response = http.post(
        "/api/biddoc/analyze",
        headers=headers,
        data={"filename": "empty.txt"},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["engine"] == "none"
    assert payload["project_info"]["project_name"] == ""
    assert SAMPLE_PROJECT not in response.text
