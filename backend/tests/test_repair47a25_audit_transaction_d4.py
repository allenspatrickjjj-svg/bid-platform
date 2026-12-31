"""REPAIR-47A-25（D4-biddoc）—— 招标解析 analyze 的业务写入与审计同一事务。

背景：``routers/biddoc.py::analyze`` 是 ADR §6 的 D4（外部副作用）站点 ——
文件解析（docparse）/ RAG 检索 / 大模型调用都发生在数据库事务之外且不可回滚。
本文件不假设外部调用可以补偿，只钉**数据库侧可证**的契约（故障注入纪律与
REPAIR-47A-23 / 47A-24 相同：内存 SQLite、每请求独立 Session、不共享 Session）：

* 成功：恰好 1 条 BidDocument + 1 条 AuditLog（``entity_type=bid_document``、
  ``action=analyze``），审计的 ``entity_id`` 指向该行、``tenant_id`` 为请求租户、
  ``user_id`` 为身份桥 principal；
* 审计写入失败：HTTP 500，BidDocument 0 行、AuditLog 0 行（flush 随请求会话回滚），
  不再出现「业务已落库但未审计」的孤儿行；
* 审计失败后重试：恰好 1 行 + 1 条审计（无重复业务行）；
* 外部调用的残余（已登记 ADR §6/§14，本修复不消除）：走大模型路径时
  一次请求调用一次模型；审计失败会丢弃已返回的结果，重试必然再次调用模型；
* 缺失 ``legacy_tenant_id`` 的既有回退语义保持不变（落库、告警、不伪造租户）。
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import observability
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import AuditLog, BidDocument, LegacyUserMembership, TenantUser, User
from routers import biddoc as biddoc_router


class _FakeAIService:
    """记录调用次数的假 AI 服务（大模型路径）。"""

    def __init__(self):
        self.calls: list[str] = []

    def is_available(self, capability):
        return True

    def generate_with_fallback(self, capability, **_kwargs):
        self.calls.append(capability)
        return {
            "project_info": {"project_name": "测试招标", "project_code": "D4-001"},
            "score_items": [],
            "abolishments": [],
            "risks": [],
            "tasks": [],
            "reference_summary": "",
        }


@pytest.fixture()
def env(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    seed_db = TmpSession()
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    seed_db.close()

    # One Session per request (mirrors production get_db) — a shared Session
    # would turn a failed request's flushed rows into a later commit's payload.
    def _per_request_session():
        s = TmpSession()
        try:
            yield s
        finally:
            s.close()

    app_main.app.dependency_overrides[get_db] = _per_request_session
    with TestClient(app_main.app, raise_server_exceptions=False) as c:
        yield c, TmpSession
    app_main.app.dependency_overrides.pop(get_db, None)
    tmp_engine.dispose()


def _setup(Session):
    """建租户 + 绑定身份桥 principal 的 admin 成员关系；返回 (tenant_id, principal_id)。"""
    db = Session()
    try:
        tenant = tenant_service.create_tenant(db, "d4b", "D4-biddoc")
        principal = TenantUser(tenant_id=tenant.id, username="d4#biddoc",
                               name="b", password_hash=hash_password("pw"),
                               status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)
        admin = db.query(User).filter(User.username == "admin").first()
        assert admin is not None
        db.add(LegacyUserMembership(user_id=admin.id, tenant_id=tenant.id,
                                    tenant_user_id=principal.id, role_code="member"))
        db.commit()
        return tenant.id, principal.id
    finally:
        db.close()


def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _count(Session, model, **filters):
    s = Session()
    try:
        q = s.query(model)
        for key, value in filters.items():
            q = q.filter(getattr(model, key) == value)
        return q.count()
    finally:
        s.close()


def _audit_rows(Session):
    s = Session()
    try:
        rows = (s.query(AuditLog)
                .filter(AuditLog.entity_type == "bid_document",
                        AuditLog.action == "analyze")
                .order_by(AuditLog.id).all())
        return [
            {"id": r.id, "tenant_id": r.tenant_id, "user_id": r.user_id,
             "entity_id": r.entity_id, "detail": r.detail or ""}
            for r in rows
        ]
    finally:
        s.close()


def _doc_row(Session, filename):
    s = Session()
    try:
        return (s.query(BidDocument)
                .filter(BidDocument.filename == filename)
                .first())
    finally:
        s.close()


def _raise_audit(*_args, **_kwargs):
    raise RuntimeError("audit store unavailable (injected)")


def test_analyze_writes_document_and_audit_in_single_commit(env):
    c, S = env
    tid, principal_id = _setup(S)
    headers = {**_login(c), "X-Tenant-ID": str(tid)}
    r = c.post("/api/biddoc/analyze", headers=headers,
               data={"filename": "示例招标.pdf"})
    assert r.status_code == 200, r.text
    assert r.json()["engine"] == "simulated"
    assert _count(S, BidDocument) == 1
    rows = _audit_rows(S)
    assert len(rows) == 1
    doc = _doc_row(S, "示例招标.pdf")
    assert doc is not None
    assert rows[0]["entity_id"] == doc.id
    assert rows[0]["tenant_id"] == tid
    assert rows[0]["user_id"] == principal_id
    assert "engine=simulated" in rows[0]["detail"]


def test_audit_failure_rolls_back_document_and_retry_leaves_single_row(env, monkeypatch):
    c, S = env
    tid, _ = _setup(S)
    headers = {**_login(c), "X-Tenant-ID": str(tid)}
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)

    body = {"filename": "回滚招标.pdf"}
    r = c.post("/api/biddoc/analyze", headers=headers, data=body)
    assert r.status_code == 500, r.text
    # flush 过的 BidDocument 随请求会话回滚：不留「业务已落库但无审计」的孤儿行
    assert _count(S, BidDocument) == 0
    assert _audit_rows(S) == []

    # 恢复被注入的函数（只回设这一个，不 undo 夹具对 SessionLocal 的 patch）
    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post("/api/biddoc/analyze", headers=headers, data=body)
    assert r2.status_code == 200, r2.text
    assert _count(S, BidDocument, filename="回滚招标.pdf") == 1
    rows = _audit_rows(S)
    assert len(rows) == 1
    assert rows[0]["entity_id"] == _doc_row(S, "回滚招标.pdf").id


def test_llm_result_discarded_on_audit_failure_and_retry_reinvokes_model(env, monkeypatch):
    """外部调用的残余登记：模型调用在事务之外，审计失败无法撤回已发生的计费。

    本测试钉住两件可证事实：①审计失败时数据库侧 0 行（结果被丢弃而非半写入）；
    ②重试会**再次**调用模型（一次请求一次调用，无自动重试）——这是已登记的
    残余风险（ADR §6/§14），不是本修复能够消除的部分。
    """
    c, S = env
    tid, _ = _setup(S)
    headers = {**_login(c), "X-Tenant-ID": str(tid)}
    fake = _FakeAIService()
    monkeypatch.setattr(biddoc_router, "get_service", lambda: fake)
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)

    body = {"filename": "真实招标.txt", "text": "本项目要求核心设备满足等保三级要求。"}
    r = c.post("/api/biddoc/analyze", headers=headers, data=body)
    assert r.status_code == 500, r.text
    assert fake.calls == ["bid_doc_parse"]
    assert _count(S, BidDocument) == 0
    assert _audit_rows(S) == []

    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post("/api/biddoc/analyze", headers=headers, data=body)
    assert r2.status_code == 200, r2.text
    assert r2.json()["engine"] == "llm"
    assert fake.calls == ["bid_doc_parse", "bid_doc_parse"]
    assert _count(S, BidDocument) == 1
    rows = _audit_rows(S)
    assert len(rows) == 1
    assert "engine=llm" in rows[0]["detail"]


def test_missing_tenant_context_commits_without_fabricating_audit(env):
    """既有回退语义：无 legacy_tenant_id 时落库但跳过审计（告警），绝不伪造租户。"""
    _c, S = env
    _setup(S)
    s = S()
    try:
        user = s.query(User).filter(User.username == "admin").first()
        assert user is not None
        # 直接调用端点（绕过 require_legacy_tenant 的租户绑定）以制造缺失上下文
        result = asyncio.run(biddoc_router.analyze(
            file=None, filename="无租户.txt", text=None,
            allowed_document_ids=None, db=s, user=user))
    finally:
        s.close()
    assert result["note"]
    assert _count(S, BidDocument, filename="无租户.txt") == 1
    assert _audit_rows(S) == []
