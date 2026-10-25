"""Phase 49 — D-01 平台内置执行器（授权依据 docs/authorization-decisions-v1.2.md）。

验证四条实施约束：
1. 不绕过 Human Gate：产物只进 AWAITING_REVIEW，`external_result_is_final=False`；
2. 必须区分执行者：`executor_kind=platform`（外部回传为 external）；
3. 审计区分：平台执行记 `execute_internal`，**不得**出现 `submit`；
4. 沿用既有 lease / retry：平台失败落 FAILED，`/retry` 通道可继续（不新建第二套重试）。
另外验证：能力不可用时**诚实拒绝**；外部已领取时拒绝（防双执行）；非人工触发 403。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from database import Base, get_db
from models import (AITaskPackage, AIJob, AuditLog, ExternalDispatch,
                    ExternalExecutionAttempt, User)
from governance_helpers import (
    auth, bootstrap_orphan_governor, bootstrap_platform_admin, create_tenant,
    user_id_by_username,
)


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine("sqlite:///:memory:",
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    db = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


class FakeAIService:
    def __init__(self, available=True, raises=None):
        self.available = available
        self.raises = raises
        self.calls = []

    def is_available(self, capability):
        return self.available

    def generate(self, capability, **kwargs):
        self.calls.append((capability, kwargs))
        if self.raises:
            raise self.raises
        return {"summary": "平台执行结果稿", "items": [], "advisory": True}


def _setup(c, db, monkeypatch, code="p49", task_input=None, job_status="pending"):
    tok = bootstrap_platform_admin(c, monkeypatch)
    tid = create_tenant(c, tok, code, f"租户{code}")
    bootstrap_orphan_governor(c, tok, tid, user_id_by_username("admin"))

    pkg = AITaskPackage(
        tenant_id=tid, task_id=f"task-{code}", agent="bid_analysis",
        objective="生成投标分析建议",
        constraints="不得虚构招标事实",
        input_json=json.dumps(task_input or {"task_type": "analysis.suggest",
                                            "capability": "bid_analysis"},
                              ensure_ascii=False))
    db.add(pkg)
    db.commit()

    job = AIJob(tenant_id=tid, job_type="analysis.suggest",
                capability="bid_analysis", status=job_status, input_json="{}",
                idempotency_key=f"idem-{code}")
    db.add(job)
    db.commit()

    merged = dict(task_input or {"task_type": "analysis.suggest",
                                 "capability": "bid_analysis"})
    merged["job_id"] = job.id
    pkg.input_json = json.dumps(merged, ensure_ascii=False)
    db.commit()

    dispatch = ExternalDispatch(tenant_id=tid, task_id=pkg.task_id,
                                status="READY", requested_by="admin")
    db.add(dispatch)
    db.commit()
    attempt = ExternalExecutionAttempt(
        tenant_id=tid, dispatch_id=dispatch.id, attempt_no=1,
        idempotency_key=f"dispatch-{dispatch.id}-1", status="DISPATCHED")
    db.add(attempt)
    db.commit()
    return tok, tid, job, dispatch, attempt


def _call(c, tok, dispatch_id, monkeypatch, service, tenant_id):
    import platform_executor
    monkeypatch.setattr(platform_executor, "_resolve_service", lambda: service,
                        raising=False)
    return c.post(f"/api/external-dispatch/{dispatch_id}/execute-platform",
                  headers={**auth(tok), "X-Tenant-ID": str(tenant_id)},
                  json={"tenant_id": tenant_id})


class TestPlatformExecutor:

    def test_execute_success_keeps_human_gate_and_marks_platform(
            self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch, attempt = _setup(c, db, monkeypatch)
        svc = FakeAIService()
        # 直接注入 service（模块内部若未提供注入点则改走 get_service）
        import platform_executor
        monkeypatch.setattr(
            platform_executor, "execute_dispatch_platform",
            _wrap_with_service(platform_executor.execute_dispatch_platform, svc))

        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["executor_kind"] == "platform"
        assert body["external_result_is_final"] is False
        assert body["requires_human_review"] is True

        db.expire_all()
        at = db.query(ExternalExecutionAttempt).filter_by(id=attempt.id).first()
        assert at.status == "SUBMITTED"
        assert at.executor_kind == "platform"
        assert at.executor == "platform"
        assert at.submission_digest

        j = db.query(AIJob).filter_by(id=job.id).first()
        assert j.status == "awaiting_review", "产物必须停在待人工复核"
        assert json.loads(j.result_json)["advisory"] is True

        actions = {a.action for a in
                   db.query(AuditLog).filter_by(tenant_id=tid,
                                                entity_type="external_attempt").all()}
        assert "execute_internal" in actions
        assert "submit" not in actions, "平台执行不得伪装成外部回传"

    def test_unavailable_capability_is_honest_refusal(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch, attempt = _setup(c, db, monkeypatch, code="p49b")
        svc = FakeAIService(available=False)
        import platform_executor
        monkeypatch.setattr(
            platform_executor, "execute_dispatch_platform",
            _wrap_with_service(platform_executor.execute_dispatch_platform, svc))

        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 422
        assert "不可用" in r.text
        db.expire_all()
        at = db.query(ExternalExecutionAttempt).filter_by(id=attempt.id).first()
        assert at.status == "DISPATCHED", "拒绝时不得改状态（不产生假进度）"
        assert svc.calls == []

    def test_external_claimed_attempt_is_rejected(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch, attempt = _setup(c, db, monkeypatch, code="p49c")
        attempt.status = "CLAIMED"
        attempt.executor = "workbuddy"
        attempt.executor_kind = "external"
        # Phase 52（用户裁定「lease 未过期不可接手」）：必须带**有效** lease 才拒绝
        from datetime import datetime, timedelta
        attempt.lease_expires_at = (
            datetime.now() + timedelta(minutes=5)).isoformat()
        db.commit()
        svc = FakeAIService()
        import platform_executor
        monkeypatch.setattr(
            platform_executor, "execute_dispatch_platform",
            _wrap_with_service(platform_executor.execute_dispatch_platform, svc))
        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 409
        assert svc.calls == []

    def test_failure_falls_into_existing_retry_channel(self, client, monkeypatch):
        c, db = client
        tok, tid, job, dispatch, attempt = _setup(c, db, monkeypatch, code="p49d")
        svc = FakeAIService(raises=RuntimeError("provider timeout"))
        import platform_executor
        monkeypatch.setattr(
            platform_executor, "execute_dispatch_platform",
            _wrap_with_service(platform_executor.execute_dispatch_platform, svc))

        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   headers={**auth(tok), "X-Tenant-ID": str(tid)},
                   json={"tenant_id": tid})
        assert r.status_code == 502
        db.expire_all()
        at = db.query(ExternalExecutionAttempt).filter_by(id=attempt.id).first()
        assert at.status == "FAILED" and "platform_executor" in (at.failure or "")

        # 既有 retry 通道接手（不新建第二套重试）
        retried = c.post(f"/api/external-dispatch/attempts/{at.id}/retry",
                         headers={**auth(tok), "X-Tenant-ID": str(tid)},
                         json={"tenant_id": tid})
        assert retried.status_code in (200, 409), retried.text
        if retried.status_code == 200:
            assert retried.json()["attempt_no"] == 2

    def test_non_human_trigger_is_forbidden(self, client, monkeypatch):
        """MCP 内部函数复用（user 非 User 实例）必须 403；HTTP 未登录另由 401 拦截。"""
        c, db = client
        tok, tid, job, dispatch, attempt = _setup(c, db, monkeypatch, code="p49e")
        from fastapi import HTTPException
        from routers.external_dispatch import execute_platform
        with pytest.raises(HTTPException) as exc:
            execute_platform(dispatch.id, {"tenant_id": tid}, db, None)
        assert exc.value.status_code == 403

        r = c.post(f"/api/external-dispatch/{dispatch.id}/execute-platform",
                   json={"tenant_id": tid})
        assert r.status_code == 401


def _wrap_with_service(fn, service):
    """把 ai_service 注入到被测函数（不改生产签名：它是关键字参数）。"""
    def wrapper(db, tenant_id, dispatch_id, user, ai_service=None):
        return fn(db, tenant_id, dispatch_id, user, ai_service=service)
    return wrapper
