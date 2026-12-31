"""REPAIR-47A-26（D5）—— v11 兼容层五个写端点的业务写入与审计同一事务。

背景：``routers/v11.py`` 的 ``create_artifact`` / ``decide`` / ``submit`` /
``result`` / ``create_quote_snapshot`` 属 ADR §7 的 D5 站点。修复前形态均是
「``db.add(x); db.commit(); db.refresh(x); _audit(...)``」：业务先提交、审计
再独立提交 —— 审计失败时业务已落库，接口却返回 500（假失败），重试即重复写入。

本文件钉住**数据库侧可证**的契约（故障注入纪律与 REPAIR-47A-23 / 24 / 25 相同：
内存 SQLite、每请求独立 Session、不共享 Session）：

* 成功：恰好 1 条业务行 + 1 条审计，审计的 ``entity_id`` 指向该行、``tenant_id``
  为请求租户、``user_id`` 为身份桥 principal；
* 审计写入失败：HTTP 500，业务 0 行、审计 0 行（flush 随请求会话回滚）；
* 审计失败后重试：恰好 1 行 + 1 条审计（无重复业务行）；
* ``decide`` 带 ``ai_suggestion_id`` 且人工结论与建议不一致：``veto_ai_suggestion``
  与 ``decide`` 两条审计 + 业务行在同一次提交里（审计失败 → 两条审计与决策全回滚）；
* ``decide`` 的 ``load_suggestion`` 校验已移到写入之前：非法 ``ai_suggestion_id``
  返回 404 时不再留下已提交的 BidDecision（修复前会落库后再 404）。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import observability
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    AIJob, AuditLog, BidDecision, BidDocumentArtifact, BizProject,
    LegacyUserMembership, Membership, Organization, ProductQuoteSnapshot,
    Role, SubmissionEvidence, SubmissionSnapshot, TenantUser, User,
)

PERMS = ("bid.submit", "bid.decision", "bid.result")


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
    rbac_service.ensure_system_rbac(seed_db)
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


def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _setup(Session):
    """建租户 + 身份桥 principal（授予 v11 全部写权限）+ BizProject。

    返回 ``(tenant_id, principal_id, biz_project_id, headers)``。
    """
    db = Session()
    try:
        tenant = tenant_service.create_tenant(db, "d5", "D5-v11")
        principal = TenantUser(tenant_id=tenant.id, username="d5#u",
                               name="u", password_hash=hash_password("pw"),
                               status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)
        role = Role(tenant_id=tenant.id, code="d5-ops", name="d5", is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for perm in PERMS:
            rbac_service.assign_permission_to_role(db, role.id, perm)
        org = Organization(tenant_id=tenant.id, code="d5-org", name="d5")
        db.add(org)
        db.commit()
        db.refresh(org)
        db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                          user_id=principal.id, role_code="d5-ops"))
        admin = db.query(User).filter(User.username == "admin").first()
        assert admin is not None
        db.add(LegacyUserMembership(user_id=admin.id, tenant_id=tenant.id,
                                    tenant_user_id=principal.id, role_code="member"))
        bp = BizProject(tenant_id=tenant.id, name="D5 项目", code="D5-P1",
                        status="active")
        db.add(bp)
        db.commit()
        db.refresh(bp)
        return tenant.id, principal.id, bp.id
    finally:
        db.close()


def _count(Session, model, **filters):
    s = Session()
    try:
        q = s.query(model)
        for key, value in filters.items():
            q = q.filter(getattr(model, key) == value)
        return q.count()
    finally:
        s.close()


def _audit_rows(Session, entity_type=None, action=None):
    s = Session()
    try:
        q = s.query(AuditLog)
        if entity_type is not None:
            q = q.filter(AuditLog.entity_type == entity_type)
        if action is not None:
            q = q.filter(AuditLog.action == action)
        rows = q.order_by(AuditLog.id).all()
        return [
            {"id": r.id, "tenant_id": r.tenant_id, "user_id": r.user_id,
             "entity_id": r.entity_id, "action": r.action,
             "entity_type": r.entity_type, "detail": r.detail or ""}
            for r in rows
        ]
    finally:
        s.close()


def _raise_audit(*_args, **_kwargs):
    raise RuntimeError("audit store unavailable (injected)")


def _headers(c, tid):
    return {**_login(c), "X-Tenant-ID": str(tid)}


def _make_suggestion(Session, tid, suggestion="bid"):
    """直接落一条 decision.suggest 的 AIJob（供 decide 对比/否决用）。"""
    s = Session()
    try:
        job = AIJob(
            tenant_id=tid, job_type="decision.suggest",
            capability="strategy_suggest", status="awaiting_review",
            result_json=json.dumps({"suggestion": suggestion,
                                    "parse_state": "ok"}, ensure_ascii=False),
        )
        s.add(job)
        s.commit()
        s.refresh(job)
        return job.id
    finally:
        s.close()


# ----------------------------------------------------------------------
# create_artifact
# ----------------------------------------------------------------------
def test_create_artifact_writes_row_and_audit_in_single_commit(env):
    c, S = env
    tid, principal_id, bp_id = _setup(S)
    r = c.post(f"/api/v11/projects/{bp_id}/artifacts",
               headers=_headers(c, tid),
               json={"tenant_id": tid, "title": "技术标", "kind": "technical"})
    assert r.status_code == 200, r.text
    assert _count(S, BidDocumentArtifact) == 1
    rows = _audit_rows(S, entity_type="bid_document_artifact", action="create")
    assert len(rows) == 1
    assert rows[0]["entity_id"] == r.json()["id"]
    assert rows[0]["tenant_id"] == tid
    assert rows[0]["user_id"] == principal_id
    assert "kind=technical" in rows[0]["detail"]


def test_artifact_audit_failure_rolls_back_and_retry_leaves_single_row(env, monkeypatch):
    c, S = env
    tid, _, bp_id = _setup(S)
    headers = _headers(c, tid)
    body = {"tenant_id": tid, "title": "回滚标", "kind": "technical"}
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)

    r = c.post(f"/api/v11/projects/{bp_id}/artifacts", headers=headers, json=body)
    assert r.status_code == 500, r.text
    assert _count(S, BidDocumentArtifact) == 0
    assert _audit_rows(S) == []

    # 只恢复这一个函数（不能 undo 夹具对 SessionLocal 的 patch）
    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post(f"/api/v11/projects/{bp_id}/artifacts", headers=headers, json=body)
    assert r2.status_code == 200, r2.text
    assert _count(S, BidDocumentArtifact) == 1
    rows = _audit_rows(S, entity_type="bid_document_artifact")
    assert len(rows) == 1
    assert rows[0]["entity_id"] == r2.json()["id"]


# ----------------------------------------------------------------------
# decide
# ----------------------------------------------------------------------
def test_decide_writes_decision_and_audit_in_single_commit(env):
    c, S = env
    tid, principal_id, bp_id = _setup(S)
    r = c.post(f"/api/v11/projects/{bp_id}/decision",
               headers=_headers(c, tid),
               json={"tenant_id": tid, "decision": "bid", "reason": "有利"})
    assert r.status_code == 200, r.text
    assert _count(S, BidDecision) == 1
    rows = _audit_rows(S, entity_type="bid_decision", action="decide")
    assert len(rows) == 1
    assert rows[0]["entity_id"] == r.json()["id"]
    assert rows[0]["tenant_id"] == tid
    assert rows[0]["user_id"] == principal_id
    assert "decision=bid by=admin" in rows[0]["detail"]


def test_decide_audit_failure_rolls_back_and_retry_leaves_single_row(env, monkeypatch):
    c, S = env
    tid, _, bp_id = _setup(S)
    headers = _headers(c, tid)
    body = {"tenant_id": tid, "decision": "bid", "reason": "有利"}
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)

    r = c.post(f"/api/v11/projects/{bp_id}/decision", headers=headers, json=body)
    assert r.status_code == 500, r.text
    assert _count(S, BidDecision) == 0
    assert _audit_rows(S) == []

    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post(f"/api/v11/projects/{bp_id}/decision", headers=headers, json=body)
    assert r2.status_code == 200, r2.text
    assert _count(S, BidDecision) == 1
    rows = _audit_rows(S, entity_type="bid_decision")
    assert len(rows) == 1
    assert rows[0]["action"] == "decide"
    assert rows[0]["entity_id"] == r2.json()["id"]


def test_decide_veto_suggestion_writes_two_audits_in_single_commit(env):
    """人工结论与 AI 建议不一致：veto_ai_suggestion + decide 两条审计共享一次提交。"""
    c, S = env
    tid, principal_id, bp_id = _setup(S)
    job_id = _make_suggestion(S, tid, suggestion="bid")
    r = c.post(f"/api/v11/projects/{bp_id}/decision",
               headers=_headers(c, tid),
               json={"tenant_id": tid, "decision": "no_bid", "reason": "放弃",
                     "ai_suggestion_id": job_id})
    assert r.status_code == 200, r.text
    assert r.json()["ai_suggestion_id"] == job_id
    assert r.json()["ai_agreed"] is False
    assert _count(S, BidDecision) == 1

    rows = _audit_rows(S, entity_type="bid_decision")
    assert [x["action"] for x in rows] == ["veto_ai_suggestion", "decide"], rows
    decision_id = r.json()["id"]
    for row in rows:
        assert row["entity_id"] == decision_id
        assert row["tenant_id"] == tid
        assert row["user_id"] == principal_id
    assert f"suggestion_job={job_id}" in rows[0]["detail"]
    assert f"ai_suggestion={job_id} agreed=False" in rows[1]["detail"]


def test_decide_veto_audit_failure_rolls_back_decision_and_both_audits(env, monkeypatch):
    c, S = env
    tid, _, bp_id = _setup(S)
    job_id = _make_suggestion(S, tid, suggestion="bid")
    body = {"tenant_id": tid, "decision": "no_bid", "reason": "放弃",
            "ai_suggestion_id": job_id}
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)

    r = c.post(f"/api/v11/projects/{bp_id}/decision",
               headers=_headers(c, tid), json=body)
    assert r.status_code == 500, r.text
    assert _count(S, BidDecision) == 0, "veto 审计失败时决策不得落库"
    assert _audit_rows(S) == []

    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post(f"/api/v11/projects/{bp_id}/decision",
                headers=_headers(c, tid), json=body)
    assert r2.status_code == 200, r2.text
    assert _count(S, BidDecision) == 1
    assert [x["action"] for x in _audit_rows(S, entity_type="bid_decision")] == [
        "veto_ai_suggestion", "decide"]


def test_decide_invalid_suggestion_returns_404_without_writing_decision(env):
    """REPAIR-47A-26 次序修正：404 发生在写入之前，不得留下已提交的 BidDecision。"""
    c, S = env
    tid, _, bp_id = _setup(S)
    r = c.post(f"/api/v11/projects/{bp_id}/decision",
               headers=_headers(c, tid),
               json={"tenant_id": tid, "decision": "bid", "reason": "有利",
                     "ai_suggestion_id": 999999})
    assert r.status_code == 404, r.text
    assert _count(S, BidDecision) == 0
    assert _audit_rows(S) == []


# ----------------------------------------------------------------------
# submit / result / create_quote_snapshot
# ----------------------------------------------------------------------
_CASES = {
    "submit": {
        "path": "/submit",
        "body": {},
        "model": SubmissionSnapshot,
        "entity_type": "submission_snapshot",
        "action": "submit",
        "detail": "snapshot_no=1",
    },
    "result": {
        "path": "/result",
        "body": {"result": "won", "bid_amount": 88.5},
        "model": SubmissionEvidence,
        "entity_type": "submission_evidence",
        "action": "result",
        "detail": "result=won by=admin",
    },
    "quote": {
        "path": "/quote-snapshots",
        "body": {"product_name": "服务器", "quote": 12.5},
        "model": ProductQuoteSnapshot,
        "entity_type": "product_quote_snapshot",
        "action": "create",
        "detail": "product=服务器",
    },
}


def _prepare_case(c, headers, tid, bp_id, case):
    """submit 依赖既有 bid 决策（先以正常路径建好，再注入故障）。"""
    if case == "submit":
        r = c.post(f"/api/v11/projects/{bp_id}/decision", headers=headers,
                   json={"tenant_id": tid, "decision": "bid", "reason": "有利"})
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("case", sorted(_CASES))
def test_v11_write_endpoints_audit_atomic_and_retry_single_row(env, monkeypatch, case):
    spec = _CASES[case]
    c, S = env
    tid, principal_id, bp_id = _setup(S)
    headers = _headers(c, tid)
    _prepare_case(c, headers, tid, bp_id, case)
    path = f"/api/v11/projects/{bp_id}{spec['path']}"
    body = {"tenant_id": tid, **spec["body"]}

    # ① 正常成功：1 业务行 + 1 审计，entity_id 对齐
    r = c.post(path, headers=headers, json=body)
    assert r.status_code == 200, r.text
    assert _count(S, spec["model"]) == 1
    rows = _audit_rows(S, entity_type=spec["entity_type"])
    assert len(rows) == 1
    assert rows[0]["entity_id"] == r.json()["id"]
    assert rows[0]["tenant_id"] == tid
    assert rows[0]["user_id"] == principal_id
    assert spec["detail"] in rows[0]["detail"]

    # ② 审计失败：500，业务 0 行（相对前一条断言：仅剩上一轮已成功的 1 行？）
    #    这里改用独立租户隔离计数，避免与第 ① 步的成功行混淆。
    tid2, _, bp2 = _setup_second_tenant(S)
    headers2 = _headers(c, tid2)
    if case == "submit":
        # 第二个租户独立建 bid 决策（成功路径，正常提交）
        r0 = c.post(f"/api/v11/projects/{bp2}/decision", headers=headers2,
                    json={"tenant_id": tid2, "decision": "bid", "reason": "有利"})
        assert r0.status_code == 200, r0.text
    path2 = f"/api/v11/projects/{bp2}{spec['path']}"
    body2 = {"tenant_id": tid2, **spec["body"]}
    real_record_audit = observability.record_audit
    monkeypatch.setattr(observability, "record_audit", _raise_audit)
    rf = c.post(path2, headers=headers2, json=body2)
    assert rf.status_code == 500, rf.text
    assert _count(S, spec["model"], tenant_id=tid2) == 0
    assert [x for x in _audit_rows(S, entity_type=spec["entity_type"])
            if x["tenant_id"] == tid2] == [], \
        "第二个租户审计失败不得留下任何审计行"

    # ③ 恢复后重试：恰好 1 行 + 1 条审计（无重复）
    monkeypatch.setattr(observability, "record_audit", real_record_audit)
    r2 = c.post(path2, headers=headers2, json=body2)
    assert r2.status_code == 200, r2.text
    assert _count(S, spec["model"], tenant_id=tid2) == 1
    rows2 = [x for x in _audit_rows(S, entity_type=spec["entity_type"])
             if x["tenant_id"] == tid2]
    assert len(rows2) == 1
    assert rows2[0]["entity_id"] == r2.json()["id"]


def _setup_second_tenant(Session):
    """第二个租户（独立计数用），复用 admin 的身份桥绑定。"""
    db = Session()
    try:
        tenant = tenant_service.create_tenant(db, "d5b", "D5-v11-b")
        principal = TenantUser(tenant_id=tenant.id, username="d5#ub",
                               name="ub", password_hash=hash_password("pw"),
                               status="active")
        db.add(principal)
        db.commit()
        db.refresh(principal)
        role = Role(tenant_id=tenant.id, code="d5b-ops", name="d5b",
                    is_system=False)
        db.add(role)
        db.commit()
        db.refresh(role)
        for perm in PERMS:
            rbac_service.assign_permission_to_role(db, role.id, perm)
        org = Organization(tenant_id=tenant.id, code="d5b-org", name="d5b")
        db.add(org)
        db.commit()
        db.refresh(org)
        db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                          user_id=principal.id, role_code="d5b-ops"))
        admin = db.query(User).filter(User.username == "admin").first()
        db.add(LegacyUserMembership(user_id=admin.id, tenant_id=tenant.id,
                                    tenant_user_id=principal.id, role_code="member"))
        bp = BizProject(tenant_id=tenant.id, name="D5 项目B", code="D5-P2",
                        status="active")
        db.add(bp)
        db.commit()
        db.refresh(bp)
        return tenant.id, principal.id, bp.id
    finally:
        db.close()
