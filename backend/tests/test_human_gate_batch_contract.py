"""C-5.7 / D-16 — 批处理 Human Gate 契约测试（三层）。

Architecture Controller 裁决：docs/authorization-decisions-v1.2.md D-16。
本文件锁定「批处理不放松人工门禁」这一核心不变量的**可执行证据**：

A. 服务层 ``BatchHumanGate``
   - 结构校验（空 / 超上限 / 重复 / 非法 id）→ 请求错误
   - 预校验 fail closed（非本租户 → 找不到；非 WAITING_HUMAN → 状态冲突）
     ＊ 预校验失败必须零状态变更、零审计（原子拒绝）
   - 逐条经 ``HumanGate`` 原生路径执行 + 每条一条 audit 行（禁批量汇总审计）
   - 执行期失败如实报告 ``partial``，禁伪报全成功
B. HTTP 层
   - 400 / 404 / 409 三态 fail closed，且失败请求不产生任何写入
   - 鉴权与单条端点一致（未登录 401）
   - ``/executions/batch/approve`` 不被 ``/executions/{execution_id}/approve``
     吞成 422（路由声明顺序回归锁）
C. 语义不放松
   - 批准后摘要带 ``APPROVED:`` 前缀（AI_GENERATED 标记链不丢）
   - 已决策任务再次批处理 → 409（不静默幂等放行）
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
import rbac as rbac_service
import seed as seed_mod
from agent_runtime.batch_gate import (
    MAX_BATCH,
    BatchHumanGate,
    BatchNotFoundError,
    BatchRequestError,
    BatchStateError,
)
from agent_runtime.models import AgentDefinition, AgentTask
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from models import AuditLog, LegacyUserMembership, Tenant, User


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


def _make_user(db, username: str, tenant_ids: list[int], role: str = "member") -> User:
    user = User(username=username, name=username, role=role,
                title="批处理契约", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


_ACTOR_CACHE: dict = {}


def _actor_user(db, tenant_id: int, name: str):
    """真实 DB 用户（manager：legacy 回退可过 agent.review），替代旧 actor 字符串。"""
    key = (tenant_id, name)
    if key not in _ACTOR_CACHE:
        u = User(username=f"{name}_{tenant_id}", name=name, role="manager",
                 title="批处理契约", password_hash=hash_password("123456"))
        db.add(u); db.flush()
        db.add(LegacyUserMembership(user=u, tenant_id=tenant_id, role_code="member"))
        db.commit()
        _ACTOR_CACHE[key] = u
    return _ACTOR_CACHE[key]


def _make_task(db, tenant_id: int, status: str = "WAITING_HUMAN") -> int:
    # agent_definitions 有 UNIQUE(tenant_id, name)：每个任务用独立定义名，
    # 否则同租户第二条任务会撞约束（非产品缺陷，测试夹具问题）。
    adef = AgentDefinition(tenant_id=tenant_id, name=f"batch_analysis_{uuid.uuid4().hex[:10]}")
    db.add(adef)
    db.commit()
    task = AgentTask(tenant_id=tenant_id, agent_id=adef.id, status=status,
                     output_summary="AI_GENERATED: 批量测试结果",
                     request_id=str(uuid.uuid4()))
    db.add(task)
    db.commit()
    return task.id


def _audits(db, entity_id: int | None = None) -> list[AuditLog]:
    q = db.query(AuditLog).filter(AuditLog.entity_type == "agent_task")
    if entity_id is not None:
        q = q.filter(AuditLog.entity_id == entity_id)
    return q.order_by(AuditLog.id).all()


def _status_of(db, task_id: int) -> str:
    db.expire_all()
    return db.query(AgentTask).filter(AgentTask.id == task_id).first().status


# ---------------------------------------------------------------------------
# A. 服务层
# ---------------------------------------------------------------------------
class TestBatchStructureContract:
    """结构校验：畸形请求在触碰数据库前就被拒绝。"""

    def test_empty_batch_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bt1", "租户BT1")
        with pytest.raises(BatchRequestError):
            BatchHumanGate(db, tid).normalize_ids([])

    def test_over_cap_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bt2", "租户BT2")
        ids = list(range(1, MAX_BATCH + 2))
        assert len(ids) == MAX_BATCH + 1
        with pytest.raises(BatchRequestError) as exc:
            BatchHumanGate(db, tid).normalize_ids(ids)
        assert "MAX_BATCH" in str(exc.value)

    def test_duplicate_ids_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bt3", "租户BT3")
        with pytest.raises(BatchRequestError) as exc:
            BatchHumanGate(db, tid).normalize_ids([1, 2, 1])
        assert "duplicate" in str(exc.value)

    @pytest.mark.parametrize("bad", [0, -1, True, "3", None, 1.5])
    def test_non_positive_or_non_int_ids_rejected(self, client, monkeypatch, bad):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, f"bt4{bad}", "租户BT4")
        with pytest.raises(BatchRequestError):
            BatchHumanGate(db, tid).normalize_ids([bad])

    def test_invalid_tenant_rejected(self, client, monkeypatch):
        c, db = client
        bootstrap_platform_admin(c, monkeypatch)
        with pytest.raises(BatchRequestError):
            BatchHumanGate(db, 0)


class TestBatchPrevalidationContract:
    """预校验：fail closed 且零副作用。"""

    def test_missing_id_raises_not_found(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bp1", "租户BP1")
        with pytest.raises(BatchNotFoundError) as exc:
            BatchHumanGate(db, tid).prevalidate([999999])
        assert exc.value.missing == [999999]

    def test_cross_tenant_id_treated_as_not_found(self, client, monkeypatch):
        """跨租户 id 一律按「找不到」处理：不泄露其他租户资源存在性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a = create_tenant(c, tok, "bp2a", "租户BP2A")
        tid_b = create_tenant(c, tok, "bp2b", "租户BP2B")
        foreign = _make_task(db, tid_b)
        with pytest.raises(BatchNotFoundError):
            BatchHumanGate(db, tid_a).prevalidate([foreign])
        assert _status_of(db, foreign) == "WAITING_HUMAN"

    def test_wrong_state_raises_state_error(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bp3", "租户BP3")
        done = _make_task(db, tid, status="APPROVED")
        with pytest.raises(BatchStateError) as exc:
            BatchHumanGate(db, tid).prevalidate([done])
        assert exc.value.blocked == {done: "APPROVED"}

    def test_prevalidate_failure_leaves_zero_side_effects(self, client, monkeypatch):
        """混合批次（合法 + 状态不符）→ 整批拒绝：合法条目也必须零变更、零审计。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "bp4", "租户BP4")
        ok_id = _make_task(db, tid)
        bad_id = _make_task(db, tid, status="REJECTED")

        with pytest.raises(BatchStateError):
            BatchHumanGate(db, tid).decide([ok_id, bad_id], action="approve", user=_actor_user(db, tid, "u"))

        assert _status_of(db, ok_id) == "WAITING_HUMAN"
        assert _status_of(db, bad_id) == "REJECTED"
        assert _audits(db) == []


class TestBatchExecutionContract:
    """执行：逐条 Gate 原生路径 + 逐条审计 + 诚实报告。"""

    def test_approve_all_items(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be1", "租户BE1")
        ids = [_make_task(db, tid) for _ in range(3)]

        result = BatchHumanGate(db, tid).decide(ids, action="approve", user=_actor_user(db, tid, "alice"), note="批量通过")

        assert result["success"] is True
        assert result["requested"] == 3
        assert result["approved"] == 3
        assert result["failed"] == 0
        assert result["partial"] is False
        assert result["batch_id"].startswith("batch-")
        assert all(_status_of(db, i) == "APPROVED" for i in ids)

    def test_reject_all_items(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be2", "租户BE2")
        ids = [_make_task(db, tid) for _ in range(2)]

        result = BatchHumanGate(db, tid).decide(ids, action="reject", user=_actor_user(db, tid, "bob"), note="数据不实")

        assert result["success"] is True
        assert result["rejected"] == 2
        assert all(_status_of(db, i) == "REJECTED" for i in ids)

    def test_reject_requires_reason(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be3", "租户BE3")
        task_id = _make_task(db, tid)
        with pytest.raises(BatchRequestError):
            BatchHumanGate(db, tid).decide([task_id], action="reject", user=_actor_user(db, tid, "bob"), note="   ")
        assert _status_of(db, task_id) == "WAITING_HUMAN"

    def test_unsupported_action_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be4", "租户BE4")
        task_id = _make_task(db, tid)
        with pytest.raises(BatchRequestError):
            BatchHumanGate(db, tid).decide([task_id], action="apply", user=_actor_user(db, tid, "bob"))

    def test_one_audit_row_per_item(self, client, monkeypatch):
        """禁批量汇总审计：N 条目必须产生 N 条决策留痕（同批次标注可关联）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be5", "租户BE5")
        ids = [_make_task(db, tid) for _ in range(3)]

        result = BatchHumanGate(db, tid).decide(ids, action="approve", user=_actor_user(db, tid, "carol"), note="季度复核")

        audits = _audits(db)
        assert len(audits) == 3
        assert {a.entity_id for a in audits} == set(ids)
        for row in audits:
            assert row.action == "approve"
            assert result["batch_id"] in row.detail
            assert "by=carol" in row.detail

    def test_partial_failure_is_reported_honestly(self, client, monkeypatch):
        """执行期单条失败 → partial=True + 逐条原因，禁伪报全成功。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be6", "租户BE6")
        ids = [_make_task(db, tid) for _ in range(2)]
        poison = ids[1]

        import agent_runtime.batch_gate as bg
        original = bg.HumanGate.approve

        def flaky(self, task_id, tenant_id, user, notes=None, _audit_detail=None):
            if task_id == poison:
                raise ValueError("concurrent review detected")
            return original(self, task_id=task_id, tenant_id=tenant_id, user=user,
                            notes=notes, _audit_detail=_audit_detail)

        monkeypatch.setattr(bg.HumanGate, "approve", flaky)

        result = BatchHumanGate(db, tid).decide(ids, action="approve", user=_actor_user(db, tid, "dave"))

        assert result["success"] is False
        assert result["partial"] is True
        assert result["approved"] == 1
        assert result["failed"] == 1
        failed = [i for i in result["items"] if not i["ok"]]
        assert failed[0]["execution_id"] == poison
        assert "concurrent review" in failed[0]["error"]
        # 成功条目仍逐条审计（失败条目不产生审计行）
        assert [a.entity_id for a in _audits(db)] == [ids[0]]

    def test_approved_summary_keeps_gate_marking(self, client, monkeypatch):
        """批准后摘要保留 APPROVED: 前缀（AI_GENERATED 标记链不被批处理抹掉）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "be7", "租户BE7")
        task_id = _make_task(db, tid)

        BatchHumanGate(db, tid).decide([task_id], action="approve", user=_actor_user(db, tid, "erin"))

        db.expire_all()
        task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
        assert task.output_summary.startswith("APPROVED: AI_GENERATED:")
        assert "approved by erin" in task.output_summary


# ---------------------------------------------------------------------------
# B. HTTP 层
# ---------------------------------------------------------------------------
class TestBatchHTTPContract:

    def _setup(self, c, db, monkeypatch, code: str):
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, code, f"租户{code.upper()}")
        # C-5.7：审批者须具 legacy admin/manager 回退角色（或绑定 agent.review
        # 的 TenantUser）才能通过新门禁；member 无审批权。
        _make_user(db, f"batch_{code}", [tid], role="manager")
        return tid, auth(login(c, f"batch_{code}"))

    def test_batch_approve_200_all_items(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h1")
        ids = [_make_task(db, tid) for _ in range(3)]

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": ids, "notes": "HTTP 批量"}, headers=hdrs)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True and body["approved"] == 3
        assert body["partial"] is False and len(body["items"]) == 3
        assert all(_status_of(db, i) == "APPROVED" for i in ids)

    def test_batch_reject_200_with_reason(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h2")
        ids = [_make_task(db, tid) for _ in range(2)]

        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": ids, "reason": "不符合要求"}, headers=hdrs)
        assert r.status_code == 200, r.text
        assert r.json()["rejected"] == 2
        assert all(_status_of(db, i) == "REJECTED" for i in ids)

    def test_batch_route_not_shadowed_by_param_route(self, client, monkeypatch):
        """/executions/batch/approve 不得被 /executions/{execution_id}/approve 吞成 422。"""
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h3")
        task_id = _make_task(db, tid)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [task_id]}, headers=hdrs)
        assert r.status_code != 422, r.text
        assert r.status_code == 200 and "batch_id" in r.json()

    def test_empty_ids_400(self, client, monkeypatch):
        c, db = client
        _, hdrs = self._setup(c, db, monkeypatch, "h4")
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": []}, headers=hdrs)
        assert r.status_code == 400, r.text

    def test_over_cap_400(self, client, monkeypatch):
        c, db = client
        _, hdrs = self._setup(c, db, monkeypatch, "h5")
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": list(range(1, MAX_BATCH + 2))}, headers=hdrs)
        assert r.status_code == 400, r.text
        assert "MAX_BATCH" in r.json()["detail"]

    def test_duplicate_ids_400(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h6")
        task_id = _make_task(db, tid)
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [task_id, task_id]}, headers=hdrs)
        assert r.status_code == 400, r.text
        assert _status_of(db, task_id) == "WAITING_HUMAN"

    def test_cross_tenant_404_and_zero_write(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h7")
        # 第二个租户直接落库：bootstrap_platform_admin 是单次系统初始化，
        # 不能在同一隔离库里二次调用（helpers 会 500「系统初始化不可用」）。
        foreign_tenant = Tenant(code="h7x", name="租户H7X")
        db.add(foreign_tenant)
        db.commit()
        foreign = _make_task(db, foreign_tenant.id)
        mine = _make_task(db, tid)

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [mine, foreign]}, headers=hdrs)
        assert r.status_code == 404, r.text
        assert _status_of(db, mine) == "WAITING_HUMAN"
        assert _status_of(db, foreign) == "WAITING_HUMAN"
        assert _audits(db) == []

    def test_wrong_state_409_with_blocked_payload(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h8")
        waiting = _make_task(db, tid)
        approved = _make_task(db, tid, status="APPROVED")

        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [waiting, approved]}, headers=hdrs)
        assert r.status_code == 409, r.text
        detail = r.json()["detail"]
        assert detail["error_code"] == "BATCH_NOT_WAITING_HUMAN"
        assert detail["blocked"] == {str(approved): "APPROVED"}
        assert _status_of(db, waiting) == "WAITING_HUMAN"
        assert _audits(db) == []

    def test_blank_reason_400(self, client, monkeypatch):
        c, db = client
        tid, hdrs = self._setup(c, db, monkeypatch, "h9")
        task_id = _make_task(db, tid)
        r = c.post("/api/agent/executions/batch/reject",
                   json={"execution_ids": [task_id], "reason": "  "}, headers=hdrs)
        assert r.status_code == 400, r.text
        assert _status_of(db, task_id) == "WAITING_HUMAN"

    def test_requires_authentication(self, client, monkeypatch):
        c, db = client
        tid, _ = self._setup(c, db, monkeypatch, "h10")
        task_id = _make_task(db, tid)
        r = c.post("/api/agent/executions/batch/approve",
                   json={"execution_ids": [task_id]})
        assert r.status_code in (401, 403), r.text
        assert _status_of(db, task_id) == "WAITING_HUMAN"


# ---------------------------------------------------------------------------
# C. 语义不放松
# ---------------------------------------------------------------------------
class TestBatchNoRelaxationContract:

    def test_already_decided_batch_409_not_silent_ok(self, client, monkeypatch):
        """已决策任务再次批处理 → 409：不静默幂等放行（批处理不是撤销通道）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "nr1", "租户NR1")
        # C-5.7：审批者须具 legacy admin/manager 回退角色。
        _make_user(db, "nr1user", [tid], role="manager")
        task_id = _make_task(db, tid)
        hdrs = auth(login(c, "nr1user"))

        first = c.post("/api/agent/executions/batch/approve",
                       json={"execution_ids": [task_id]}, headers=hdrs)
        assert first.status_code == 200
        second = c.post("/api/agent/executions/batch/approve",
                        json={"execution_ids": [task_id]}, headers=hdrs)
        assert second.status_code == 409, second.text

    def test_batch_does_not_touch_business_data(self, client, monkeypatch):
        """批处理只改 AgentTask 状态 + 写审计：不得产生其他实体写入。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "nr2", "租户NR2")
        ids = [_make_task(db, tid) for _ in range(2)]

        before = db.query(AuditLog).count()
        BatchHumanGate(db, tid).decide(ids, action="approve", user=_actor_user(db, tid, "frank"))
        after = db.query(AuditLog).count()

        assert after - before == 2  # 仅两条人工决策审计
