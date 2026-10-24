"""Phase 40 — 横切治理收口测试（RBAC + 服务端身份 + 审计 + 结果单一口径）。

覆盖：
A. v11 决策/提交/结果：权限断言（403）、服务端身份（忽略请求体伪造）、审计留痕。
B. legacy CRUD 治理：问询函写 409 收敛指引；寻源写（product/spec）需 sourcing.write；
   写操作落审计。
C. 结果单一口径：canonical 优先、未建桥 legacy 仅披露不计入、无 canonical 时兼容兜底、
   租户隔离；/api/stats 暴露 result_source。
D. llm.py 弃用收口：显式 DEPRECATED 标记 + 仅允许既有两个模块直接引用（静态守卫）。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import llm
import main as app_main
import models
import rbac as rbac_service
import result_metrics
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    BizProject, LegacyUserMembership, Membership, Organization, Project,
    Role, SubmissionEvidence, TenantUser, User,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent


# ----------------------------------------------------------------------
# fixtures
# ----------------------------------------------------------------------

@pytest.fixture()
def db():
    eng = create_engine("sqlite:///:memory:",
                        connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    session = S()
    try:
        yield session
    finally:
        session.close()
        eng.dispose()


@pytest.fixture()
def api_env(monkeypatch):
    eng = create_engine("sqlite:///:memory:",
                        connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    S = sessionmaker(bind=eng)
    session = S()
    monkeypatch.setattr(seed_mod, "SessionLocal", S)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(session)
    app_main.app.dependency_overrides[get_db] = lambda: session
    with TestClient(app_main.app) as client:
        yield client, session
    app_main.app.dependency_overrides.pop(get_db, None)
    session.close()
    eng.dispose()


def _setup_actor(api_env, code="g40", perms=("project.read",)):
    """已认证 admin + 真主体（TenantUser）+ 指定权限。"""
    client, db = api_env
    auth = client.post("/api/auth/login",
                       json={"username": "admin", "password": "123456"}).json()
    tenant = tenant_service.create_tenant(db, code, code.upper())
    principal = TenantUser(tenant_id=tenant.id, username=f"{code}#u", name="U",
                           password_hash=hash_password("pw"), status="active")
    db.add(principal)
    db.commit()
    db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    role = Role(tenant_id=tenant.id, code=f"{code}-ops", name=code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for perm in set(perms):
        rbac_service.assign_permission_to_role(db, role.id, perm)
    org = Organization(tenant_id=tenant.id, code=f"{code}-org", name=code)
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                tenant_user_id=principal.id, role_code="member"))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}",
               "X-Tenant-ID": str(tenant.id)}
    return client, db, tenant, headers


def _biz_project(db, tenant_id, name="项目A"):
    row = BizProject(tenant_id=tenant_id, name=name, code=f"P-{name}",
                     status="active")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _legacy_project(db, tenant_id, name="legacy"):
    row = Project(tenant_id=tenant_id, name=name, status="进行中")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ======================================================================
# A. v11 决策 / 提交 / 结果
# ======================================================================

class TestV11Governance:

    def test_decide_requires_permission(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d1")
        bp = _biz_project(db, tenant.id)
        r = client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                        json={"tenant_id": tenant.id, "decision": "bid", "reason": "有利"})
        assert r.status_code == 403
        assert "bid.decision" in r.json()["detail"]

    def test_decide_identity_is_server_side(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d2",
                                                   perms=("project.read",
                                                          "bid.decision"))
        bp = _biz_project(db, tenant.id)
        r = client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                        json={"tenant_id": tenant.id, "decision": "bid",
                              "reason": "有利", "decided_by": "冒名者"})
        assert r.status_code == 200, r.text
        assert r.json()["decided_by"] == "admin", "身份必须来自会话，不取请求体"

        rows = db.execute(text(
            "SELECT action FROM audit_logs WHERE tenant_id=:t"), {"t": tenant.id}
        ).fetchall()
        assert any(x[0] == "decide" for x in rows), rows

    def test_submit_identity_and_audit(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d3",
                                                   perms=("project.read",
                                                          "bid.decision",
                                                          "bid.submit"))
        bp = _biz_project(db, tenant.id)
        client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                    json={"tenant_id": tenant.id, "decision": "bid", "reason": "有利"})
        r = client.post(f"/api/v11/projects/{bp.id}/submit", headers=headers,
                        json={"tenant_id": tenant.id, "submitted_by": "冒名者"})
        assert r.status_code == 200, r.text
        assert r.json()["submitted_by"] == "admin"

        rows = db.execute(text(
            "SELECT action FROM audit_logs WHERE tenant_id=:t"), {"t": tenant.id}
        ).fetchall()
        assert any(x[0] == "submit" for x in rows), rows

    def test_submit_requires_permission(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d4",
                                                   perms=("bid.decision",))
        bp = _biz_project(db, tenant.id)
        client.post(f"/api/v11/projects/{bp.id}/decision", headers=headers,
                    json={"tenant_id": tenant.id, "decision": "bid", "reason": "有利"})
        r = client.post(f"/api/v11/projects/{bp.id}/submit", headers=headers,
                        json={"tenant_id": tenant.id})
        assert r.status_code == 403

    def test_result_identity_and_audit(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d5",
                                                   perms=("project.read",
                                                          "bid.result"))
        bp = _biz_project(db, tenant.id)
        r = client.post(f"/api/v11/projects/{bp.id}/result", headers=headers,
                        json={"tenant_id": tenant.id, "result": "won",
                              "recorded_by": "冒名者", "bid_amount": 88.5})
        assert r.status_code == 200, r.text
        assert r.json()["recorded_by"] == "admin"
        assert r.json()["result"] == "won"

        rows = db.execute(text(
            "SELECT action FROM audit_logs WHERE tenant_id=:t"), {"t": tenant.id}
        ).fetchall()
        assert any(x[0] == "result" for x in rows), rows

    def test_result_requires_permission(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40d6")
        bp = _biz_project(db, tenant.id)
        assert client.post(f"/api/v11/projects/{bp.id}/result",
                           headers=headers,
                           json={"tenant_id": tenant.id, "result": "won"}).status_code == 403


# ======================================================================
# B. legacy CRUD 治理
# ======================================================================

class TestLegacyCrudGovernance:

    def test_inquiry_write_is_closed_with_pointer(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40c1")
        project = _legacy_project(db, tenant.id)
        pid = project.id        # 先取值：请求异常时 get_db 会关闭会话，对象会失联
        for method, url in (
            ("post", "/api/crud/inquiry"),
            ("patch", "/api/crud/inquiry/1"),
            ("delete", "/api/crud/inquiry/1"),
        ):
            kwargs = {} if method == "delete" else {
                "json": {"question": "q", "project_id": pid}}
            r = getattr(client, method)(url, headers=headers, **kwargs)
            assert r.status_code == 409, (method, r.text)
            assert "LEGACY_INQUIRY_WRITE_DISABLED" in r.json()["detail"]
            assert "/api/inquiry-letters" in r.json()["detail"]

    def test_product_write_requires_sourcing_permission(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40c2")
        project = _legacy_project(db, tenant.id)
        r = client.post("/api/crud/product", headers=headers,
                        json={"name": "交换机", "project_id": project.id})
        assert r.status_code == 403
        assert "sourcing.write" in r.json()["detail"]

    def test_canonical_target_409_beats_missing_permission(self, api_env):
        """顺序锁定：无 sourcing.write + canonical 靶 → 必须 409 指引，不得被 403 掩盖。

        理由：409 表达「该改走 canonical 端点」，属路由可用性判断，不泄露数据；
        E2E（pricing/sourcing 闭环）依赖该语义。
        """
        client, db, tenant, headers = _setup_actor(api_env, "g40c4")
        bp = _biz_project(db, tenant.id)
        bpid = bp.id
        r = client.post("/api/crud/product", headers=headers,
                        json={"name": "canonical 靶产品", "project_id": bpid})
        assert r.status_code == 409, r.text
        assert r.json()["error_code"] == "LEGACY_PROJECT_CANONICAL"

    def test_product_write_with_permission_is_audited(self, api_env):
        client, db, tenant, headers = _setup_actor(
            api_env, "g40c3", perms=("project.read", "sourcing.write"))
        project = _legacy_project(db, tenant.id)
        r = client.post("/api/crud/product", headers=headers,
                        json={"name": "交换机", "project_id": project.id,
                              "brand": "H3C"})
        assert r.status_code == 200, r.text
        pid = r.json()["id"]

        upd = client.patch(f"/api/crud/product/{pid}", headers=headers,
                           json={"brand": "华为"})
        assert upd.status_code == 200, upd.text

        rows = db.execute(text(
            "SELECT action, entity_type FROM audit_logs WHERE tenant_id=:t"),
            {"t": tenant.id}).fetchall()
        assert ("create", "legacy_product") in rows, rows
        assert ("update", "legacy_product") in rows, rows


# ======================================================================
# C. 结果单一口径
# ======================================================================

def _evidence(db, tenant_id, project_id, result="won", **kw):
    row = SubmissionEvidence(
        tenant_id=tenant_id, project_id=project_id, evidence_type="result",
        result=result, recorded_by="tester",
        rank=kw.get("rank"), bid_amount=kw.get("bid_amount"),
        award_amount=kw.get("award_amount"),
        procuring_unit=kw.get("procuring_unit"),
        reference=kw.get("reference"))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class TestResultMetrics:

    def test_canonical_priority_and_unmapped_legacy_disclosed(self, db):
        t = tenant_service.create_tenant(db, "g40r1", "G40R1")
        bp = _biz_project(db, t.id)
        _evidence(db, t.id, bp.id, "won", bid_amount=100.0,
                  procuring_unit="采购中心A")
        _evidence(db, t.id, bp.id, "lost", bid_amount=0.0)
        # 未建桥的 legacy 结果：不得并入 canonical 口径
        db.add(models.BidResult(tenant_id=t.id, project_id=None,
                                result="中标", bid_amount=999.0))
        db.commit()

        m = result_metrics.compute(db, t.id)
        assert m["source"] == "canonical"
        assert m["won"] == 1 and m["lost"] == 1 and m["other"] == 0
        assert m["win_rate"] == 50.0
        assert m["won_amount"] == 100.0, "legacy 未建桥金额不得混入"
        assert m["unmapped_legacy_count"] == 1
        assert m["top_units"][0]["unit"] == "采购中心A"

    def test_legacy_compat_fallback_is_labeled(self, db):
        t = tenant_service.create_tenant(db, "g40r2", "G40R2")
        p = _legacy_project(db, t.id, name="历史项目")
        db.add(models.BidResult(tenant_id=t.id, project_id=p.id,
                                result="中标", bid_amount=50.0,
                                purchase_unit="老采购单位"))
        db.add(models.BidResult(tenant_id=t.id, project_id=p.id,
                                result="未中标", bid_amount=0.0))
        db.commit()

        m = result_metrics.compute(db, t.id)
        assert m["source"] == "legacy_compat"
        assert m["won"] == 1 and m["lost"] == 1
        assert m["win_rate"] == 50.0
        assert m["won_amount"] == 50.0
        assert m["canonical_count"] == 0

    def test_empty_when_no_results(self, db):
        t = tenant_service.create_tenant(db, "g40r3", "G40R3")
        m = result_metrics.compute(db, t.id)
        assert m["source"] == "empty"
        assert m["won"] == 0 and m["lost"] == 0 and m["win_rate"] == 0.0

    def test_tenant_isolation(self, db):
        t1 = tenant_service.create_tenant(db, "g40r4a", "G40R4A")
        t2 = tenant_service.create_tenant(db, "g40r4b", "G40R4B")
        bp1 = _biz_project(db, t1.id)
        _evidence(db, t1.id, bp1.id, "won", bid_amount=10.0)
        assert result_metrics.compute(db, t2.id)["source"] == "empty"

    def test_result_value_normalization(self):
        assert result_metrics.normalize_result("won") == "won"
        assert result_metrics.normalize_result("中标") == "won"
        assert result_metrics.normalize_result("lost") == "lost"
        assert result_metrics.normalize_result("未中标") == "lost"
        assert result_metrics.normalize_result("流标") == "other"
        assert result_metrics.normalize_result(None) == "other"

    def test_stats_endpoint_exposes_single_caliber(self, api_env):
        client, db, tenant, headers = _setup_actor(api_env, "g40r5")
        bp = _biz_project(db, tenant.id)
        _evidence(db, tenant.id, bp.id, "won", bid_amount=20.0,
                  procuring_unit="采购单位X")
        r = client.get("/api/stats", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["result_source"] == "canonical"
        assert body["won_count"] == 1 and body["lost_count"] == 0
        assert body["win_rate"] == 100.0
        assert body["trend_basis"] == "project_deadline"
        assert body["top_units"][0]["unit"] == "采购单位X"


# ======================================================================
# D. llm.py 弃用收口
# ======================================================================

class TestLlmDeprecation:

    def test_llm_declares_deprecation(self):
        assert llm.DEPRECATED is True
        assert "generate_with_fallback" in llm.DEPRECATION_NOTE
        head = (BACKEND_DIR / "llm.py").read_text(encoding="utf-8")[:400]
        assert "DEPRECATED" in head

    def test_only_allowlisted_modules_import_llm(self):
        # 允许清单（Phase 40 冻结快照）：除配置页与既有解析回退外，其余模块
        # 仅以 ``legacy_chat_json=chat_json`` 的「第二优先回退」形式引用 llm。
        allowlist = {
            "routers/ai.py",          # AI 引擎设置页：配置读写/连通性测试
            "routers/biddoc.py",      # 招标文件解析既有回退通道
            "ai/service.py",          # 统一服务内部回退实现
            "main.py",                # 应用装配
            "agent_console.py",       # 既有 Agent 控制台回退通道
            "proposal_outline_builder.py",  # 大纲生成的既有回退通道
            "inquiry_service.py",     # Phase 39：问询函 AI 起草的 legacy 回退
            "match_service.py",       # Phase 39：指标比对的 legacy 回退
        }
        offenders = []
        for path in BACKEND_DIR.rglob("*.py"):
            rel = path.relative_to(BACKEND_DIR).as_posix()
            if rel.startswith(("tests/", "alembic/")) or path.name == "llm.py":
                continue
            text_src = path.read_text(encoding="utf-8", errors="replace")
            if ("from llm import" in text_src) or ("import llm\n" in text_src):
                if rel not in allowlist:
                    offenders.append(rel)
        assert offenders == [], f"新增未获准的 llm.py 引用需先迁移到 ai.service：{offenders}"
