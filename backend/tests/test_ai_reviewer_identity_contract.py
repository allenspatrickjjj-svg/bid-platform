"""C-5.7 Reviewer Identity — 审批人身份可信性安全契约。

【缺陷背景】``/api/ai/reviews/{id}/approve|reject`` 原以
``reviewer: str = Body(..., embed=True)`` 接收审批人，并原样写入
``review.reviewer`` 与日志 —— 客户端可传 ``reviewer="冒名者"`` 冒充他人，
且审批记录不留真实身份（``audit_write`` 未传 principal）。实测确认可达 200。

【修复后的安全不变量】
1. 审批人**只能**由服务端认证用户（``require_password_current`` → ``User``）派生；
   请求体 ``reviewer`` 降级为可选占位，其值**一律被覆盖**。
2. approve 与 reject 使用**同一**身份派生策略（单一来源，口径不得漂移）。
3. 审计记录携带真实身份：``principal``（→ ``AuditLog.user_id``）+
   ``detail`` 内 ``actor=<username>``（未绑定 TenantUser 时仍有可追溯身份）。
4. 既有 RBAC / 租户隔离 / 状态机 / 管理员兼容策略不变。

隔离说明：本文件全部用例走 pytest + 内存 SQLite（StaticPool），
**不**启动真实应用 lifespan、**不**触碰 ``backend/bid_platform.db``。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from ai.execution_persistence import ExecutionPersistenceService
from ai.human_gate import AIExecutionReview, HumanGateService
from auth import hash_password
from database import Base, get_db
from models import AuditLog, LegacyUserMembership, Tenant, User


@pytest.fixture()
def client(monkeypatch):
    # 局部引擎名必须为 tmp_engine：test_test_isolation.py 纯文本静态扫描禁止把
    # 真实 engine 绑到 create_all / drop_all（注释里出现该字面量同样命中）。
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


def _login(c, username: str, password: str = "123456") -> dict:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tenant(db, code: str) -> int:
    """建租户并归一化为租户 id（create_tenant 可能返回 Tenant 对象或 int）。"""
    created = tenant_service.create_tenant(db, code, f"租户{code}")
    return getattr(created, "id", created)


def _approver(db, tid: int, username: str, role: str = "member"):
    """建 legacy 用户并加入租户（未绑定 TenantUser → legacy 白名单回退路径）。"""
    u = User(username=username, name=username, role=role, title="身份契约",
             password_hash=hash_password("123456"))
    db.add(u)
    db.add(LegacyUserMembership(user=u, tenant_id=tid, role_code="member"))
    db.commit()
    return u


def _bind_rbac(db, tid: int, user: User, code: str, *, with_review: bool):
    """把 legacy 用户绑定为真实 RBAC 主体（可选授予 agent.review）。

    绑定后权限判定走真实 RBAC 分支（fail closed，不回退 legacy 角色），
    用于验证「审计身份」与「RBAC 放行」同时成立。
    """
    tu = tenant_service.create_tenant_user(db, tid, f"tu_{code}", "123456", name="TU")
    org = tenant_service.create_organization(db, tid, f"org_{code}", "部门")
    role = rbac_service.create_role(db, tid, f"reviewer_{code}", "审批角色")
    if with_review:
        rbac_service.assign_permission_to_role(db, role.id, "agent.review")
    tenant_service.add_membership(db, tid, org.id, tu.id, role_code=f"reviewer_{code}")
    lm = (db.query(LegacyUserMembership)
          .filter_by(user_id=user.id, tenant_id=tid).first())
    lm.tenant_user_id = tu.id
    db.commit()
    return tu


class _Capture(HumanGateService):
    """只注入待审夹具；身份、授权和审计仍执行真实 HumanGateService。"""

    def __init__(self, db=None, *, fail_if_called: bool = False):
        super().__init__(ExecutionPersistenceService(db))
        self.called = 0
        self.reviewers = []
        self._fail = fail_if_called

    def _prepare(self, kw):
        self.called += 1
        if self._fail:
            raise AssertionError("服务层被调用 —— 权限闸未生效")
        execution_id = kw["execution_id"]
        self.mark_for_review(
            execution_id=execution_id, request_id=execution_id,
            tenant_id=kw["tenant_id"], output_type="solution", content_hash="hash",
        )

    def approve(self, **kw):
        self._prepare(kw)
        result = super().approve(**kw)
        self.reviewers.append(result.reviewer)
        return result

    def reject(self, **kw):
        self._prepare(kw)
        result = super().reject(**kw)
        self.reviewers.append(result.reviewer)
        return result


def _stub(monkeypatch, capture: _Capture, db=None):
    import routers.ai as ai_router

    def get_service(session):
        capture._persistence._session = session
        return capture

    monkeypatch.setattr(ai_router, "get_human_gate_service", get_service)


def _ai_review_audits(db, tid: int):
    return (db.query(AuditLog)
            .filter_by(tenant_id=tid, entity_type="ai_review").all())


# ---------------------------------------------------------------------------
# 1-2. 管理员正常路径不回归
# ---------------------------------------------------------------------------
class TestAdminHappyPath:
    def test_admin_approve_ok(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid1")
        _approver(db, tid, "rid_admin1", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin1")

        r = c.post("/api/ai/reviews/e1/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"comments": "ok"})
        assert r.status_code == 200, r.text
        assert r.json()["reviewer"] == "rid_admin1"

    def test_admin_reject_ok(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid2")
        _approver(db, tid, "rid_admin2", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin2")

        r = c.post("/api/ai/reviews/e2/reject",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"comments": "no"})
        assert r.status_code == 200, r.text
        assert r.json()["reviewer"] == "rid_admin2"


# ---------------------------------------------------------------------------
# 3-4. 无权限拒绝（含服务层 0 调用）
# ---------------------------------------------------------------------------
class TestPermissionDenied:
    def test_member_approve_403_service_untouched(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid3")
        _approver(db, tid, "rid_mem3", role="member")
        cap = _Capture(fail_if_called=True)
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_mem3")

        r = c.post("/api/ai/reviews/e3/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"reviewer": "冒名者"})
        assert r.status_code == 403, r.text
        assert "agent.review" in r.json()["detail"]
        assert cap.called == 0, "无权限时服务层调用次数必须为 0"
        assert _ai_review_audits(db, tid) == [], "无权限不得产生审计记录"

    def test_member_reject_403_service_untouched(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid4")
        _approver(db, tid, "rid_mem4", role="member")
        cap = _Capture(fail_if_called=True)
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_mem4")

        r = c.post("/api/ai/reviews/e4/reject",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"reviewer": "冒名者"})
        assert r.status_code == 403, r.text
        assert cap.called == 0
        assert _ai_review_audits(db, tid) == []


# ---------------------------------------------------------------------------
# 5-7. 身份派生：伪造 / 空 / 缺失
# ---------------------------------------------------------------------------
class TestServerDerivedIdentity:
    def test_forged_reviewer_is_overridden(self, client, monkeypatch):
        """客户端传「冒名者」→ 审批记录与审计必须是真实用户，伪造身份不得出现。"""
        c, db = client
        tid = _tenant(db, "rid5")
        _approver(db, tid, "rid_admin5", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin5")

        r = c.post("/api/ai/reviews/e5/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"reviewer": "冒名者", "comments": "ok"})
        assert r.status_code == 200, r.text
        # 服务层收到的是服务端身份，而非客户端值
        assert cap.reviewers == ["rid_admin5"]
        # 响应回显真实身份
        assert r.json()["reviewer"] == "rid_admin5"
        # 审计不含伪造身份
        rows = _ai_review_audits(db, tid)
        assert len(rows) == 1
        assert "冒名者" not in (rows[0].detail or "")
        assert "actor=rid_admin5" in (rows[0].detail or "")

    def test_empty_reviewer_derives_server_identity(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid6")
        _approver(db, tid, "rid_admin6", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin6")

        r = c.post("/api/ai/reviews/e6/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"reviewer": ""})
        assert r.status_code == 200, r.text
        assert cap.reviewers == ["rid_admin6"]

    def test_missing_reviewer_derives_server_identity(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid7")
        _approver(db, tid, "rid_admin7", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin7")

        r = c.post("/api/ai/reviews/e7/reject",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"comments": "no reviewer key"})
        assert r.status_code == 200, r.text
        assert cap.reviewers == ["rid_admin7"]


# ---------------------------------------------------------------------------
# 8. 审计身份一致性（绑定真实 RBAC 主体时，user_id 必须是该主体）
# ---------------------------------------------------------------------------
class TestAuditIdentityIntegrity:
    def test_audit_user_id_matches_bound_principal(self, client, monkeypatch):
        c, db = client
        tid = _tenant(db, "rid8")
        u = _approver(db, tid, "rid_bound8", role="member")
        tu = _bind_rbac(db, tid, u, "rid8", with_review=True)
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_bound8")

        r = c.post("/api/ai/reviews/e8/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={"reviewer": "冒名者"})
        assert r.status_code == 200, r.text
        assert cap.reviewers == ["rid_bound8"]

        rows = _ai_review_audits(db, tid)
        assert len(rows) == 1
        # 真实身份：principal → AuditLog.user_id
        assert rows[0].user_id == tu.id, "审计 user_id 必须是真实主体"
        assert "actor=rid_bound8" in (rows[0].detail or "")
        assert "冒名者" not in (rows[0].detail or "")

    def test_unbound_session_still_records_actor(self, client, monkeypatch):
        """未绑定 TenantUser 时 principal 为 None，但 detail.actor 仍留真实身份。

        与项目既有 ``principal_of`` 容错语义一致（不冒用、不 500）。
        """
        c, db = client
        tid = _tenant(db, "rid9")
        _approver(db, tid, "rid_admin9", role="admin")
        cap = _Capture()
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin9")

        r = c.post("/api/ai/reviews/e9/approve",
                   headers={**auth, "X-Tenant-ID": str(tid)},
                   json={})
        assert r.status_code == 200, r.text
        rows = _ai_review_audits(db, tid)
        assert len(rows) == 1
        assert rows[0].user_id is None
        assert "actor=rid_admin9" in (rows[0].detail or "")


# ---------------------------------------------------------------------------
# 10. 跨租户不可审批
# ---------------------------------------------------------------------------
class TestCrossTenant:
    def test_cross_tenant_approve_rejected(self, client, monkeypatch):
        c, db = client
        own = _tenant(db, "rid10a")
        other = _tenant(db, "rid10b")
        _approver(db, own, "rid_admin10", role="admin")
        cap = _Capture(fail_if_called=True)
        _stub(monkeypatch, cap)
        auth = _login(c, "rid_admin10")

        r = c.post("/api/ai/reviews/e10/approve",
                   headers={**auth, "X-Tenant-ID": str(other)},
                   json={})
        # 既有租户规则：非成员 → 403 或 404（fail closed，不泄露存在性）
        assert r.status_code in (403, 404), r.text
        assert cap.called == 0
