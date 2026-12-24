"""REPAIR-47A-32：审计空实现持久化修复。

本文件锁死两处「名为写审计、实际没写库」的缺陷已被真实修复：

* ``agent_governance/audit_center.py::AgentAuditCenter.record_event``
  此前只 ``self._pending_records.append(record)``；``AgentAuditCenter`` 在
  ``agent_governance/api.py`` 每请求新建一次，记录随请求结束丢弃。
* ``execution_runtime/checkpoint.py::ExecutionCheckpoint._log_checkpoint_to_audit``
  此前函数体是注释 + ``pass``。

修复方式：复用执行域既有的 append-only 审计存储
（``ai_execution_events`` + ``ExecutionPersistenceService.persist_audit_event``，
含 sha256 完整性哈希与元数据脱敏），读路径改为真实查库。

隔离：独立内存 SQLite + StaticPool，绝不触碰 ``backend/bid_platform.db``。
所有断言都以**数据库真实读数**为准，不以「函数返回了对象」为通过条件。
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import audit_guard as guard
from database import Base
from models import AIExecutionEvent, Tenant
from agent_governance.audit_center import (
    AgentAuditCenter,
    AuditEventType,
)
from execution_runtime.checkpoint import ExecutionCheckpoint


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #

@pytest.fixture()
def env():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # 与 application 连接一致地强制外键：否则「无效租户」这类负向控制
    # 在 SQLite 上根本不会报错，测出来的就是假绿。
    from sqlalchemy import event

    @event.listens_for(tmp_engine, "connect")
    def _fk_on(dbapi_connection, connection_record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine, expire_on_commit=False)
    db = Session()
    tenant = Tenant(code=f"t-{uuid.uuid4().hex[:8]}", name="t")
    db.add(tenant)
    db.commit()
    yield db, tenant.id, Session
    db.close()
    tmp_engine.dispose()


def _rows(db, tenant_id=None):
    q = db.query(AIExecutionEvent)
    if tenant_id is not None:
        q = q.filter(AIExecutionEvent.tenant_id == tenant_id)
    return q.order_by(AIExecutionEvent.id).all()


def _details(row):
    return json.loads(row.details_json)


# --------------------------------------------------------------------------- #
# F-1：record_event 必须真正落库
# --------------------------------------------------------------------------- #

class TestRecordEventPersists:

    def test_writes_row_to_database(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)

        center.record_event(
            agent_id="agent-1",
            event_type=AuditEventType.AGENT_CREATED,
            details={"name": "投标助手"},
            actor="admin",
        )

        rows = _rows(db, tid)
        assert len(rows) == 1, "record_event 未写入数据库"
        row = rows[0]
        assert row.event_type == "AGENT_CREATED"
        assert row.tenant_id == tid
        assert row.actor == "admin"
        assert row.execution_id == "agent:agent-1"
        assert _details(row)["agent_id"] == "agent-1"
        assert _details(row)["execution_scoped"] is False
        assert _details(row)["details"] == {"name": "投标助手"}
        assert row.integrity_hash

    def test_returned_record_keeps_persisted_identity(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)

        record = center.record_event(
            agent_id="agent-1",
            event_type=AuditEventType.EXECUTION_STARTED,
            details={},
            execution_id="exec-abc",
        )

        row = _rows(db, tid)[0]
        assert record.audit_id == row.event_id, "返回值与库中主键不一致"
        assert record.timestamp == row.timestamp
        assert row.execution_id == "exec-abc"
        assert _details(row)["execution_scoped"] is True

    def test_no_inmemory_buffer_left(self, env):
        """内存缓冲必须被移除 —— 留着它就是「看起来写了」的假象来源。"""
        db, tid, _ = env
        assert not hasattr(AgentAuditCenter(db, tid), "_pending_records")

    def test_two_calls_two_rows(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        a = center.record_event("agent-1", AuditEventType.TOOL_SELECTED, {"tool": "x"})
        b = center.record_event("agent-1", AuditEventType.TOOL_EXECUTED, {"tool": "x"})

        rows = _rows(db, tid)
        assert len(rows) == 2, "append-only 语义被破坏（两次调用只落一条）"
        assert a.audit_id != b.audit_id
        assert {r.event_id for r in rows} == {a.audit_id, b.audit_id}

    def test_missing_tenant_fails_closed(self, env):
        db, _, _ = env
        with pytest.raises(ValueError):
            AgentAuditCenter(db, None).record_event(
                "agent-1", AuditEventType.AGENT_CREATED, {})
        assert db.query(AIExecutionEvent).count() == 0


# --------------------------------------------------------------------------- #
# 事务语义：commit / 回滚 / 失败
# --------------------------------------------------------------------------- #

class TestTransactionSemantics:

    def test_commit_true_survives_new_session(self, env):
        db, tid, Session = env
        AgentAuditCenter(db, tid).record_event(
            "agent-1", AuditEventType.AGENT_CREATED, {})

        other = Session()
        try:
            assert other.query(AIExecutionEvent).filter(
                AIExecutionEvent.tenant_id == tid).count() == 1
        finally:
            other.close()

    def test_commit_false_rollback_discards(self, env):
        db, tid, _ = env
        AgentAuditCenter(db, tid).record_event(
            "agent-1", AuditEventType.AGENT_CREATED, {}, commit=False)
        db.rollback()
        assert _rows(db, tid) == [], "commit=False 的记录未被回滚"

    def test_commit_false_visible_after_caller_commit(self, env):
        db, tid, Session = env
        AgentAuditCenter(db, tid).record_event(
            "agent-1", AuditEventType.AGENT_CREATED, {}, commit=False)
        db.commit()

        other = Session()
        try:
            assert other.query(AIExecutionEvent).count() == 1
        finally:
            other.close()

    def test_persist_failure_propagates_and_rolls_back(self, env, monkeypatch):
        db, tid, _ = env

        def boom(db_, payload):
            raise RuntimeError("audit backend down")

        monkeypatch.setattr("agent_governance.audit_center._persist_event", boom)

        with pytest.raises(RuntimeError, match="audit backend down"):
            AgentAuditCenter(db, tid).record_event(
                "agent-1", AuditEventType.AGENT_CREATED, {})

        assert _rows(db, tid) == []
        # 会话必须仍可用（commit=True 路径已 rollback）
        db.query(AIExecutionEvent).count()

    def test_invalid_tenant_rejected_by_database(self, env):
        """数据库级负向控制：不存在的租户必须被外键拒绝，且不落半条记录。"""
        from sqlalchemy.exc import IntegrityError

        db, _, _ = env
        with pytest.raises(IntegrityError):
            AgentAuditCenter(db, 999999).record_event(
                "agent-1", AuditEventType.AGENT_CREATED, {})
        db.rollback()
        assert db.query(AIExecutionEvent).count() == 0


# --------------------------------------------------------------------------- #
# 读路径：真实查库 + 租户隔离
# --------------------------------------------------------------------------- #

class TestReadPaths:

    def test_get_execution_audit_is_tenant_isolated(self, env):
        db, tid, _ = env
        other = Tenant(code=f"t-{uuid.uuid4().hex[:8]}", name="other")
        db.add(other)
        db.commit()

        AgentAuditCenter(db, tid).record_event(
            "agent-1", AuditEventType.EXECUTION_STARTED, {}, execution_id="exec-1")
        AgentAuditCenter(db, other.id).record_event(
            "agent-1", AuditEventType.EXECUTION_STARTED, {}, execution_id="exec-1")

        assert len(AgentAuditCenter(db, tid).get_execution_audit("exec-1")) == 1
        assert len(AgentAuditCenter(db, other.id).get_execution_audit("exec-1")) == 1

    def test_get_execution_audit_roundtrips_fields(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        written = center.record_event(
            "agent-1", AuditEventType.HUMAN_APPROVAL,
            {"reason": "ok"}, execution_id="exec-9", actor="reviewer")

        read = center.get_execution_audit("exec-9")
        assert len(read) == 1
        rec = read[0]
        assert rec.audit_id == written.audit_id
        assert rec.timestamp == written.timestamp
        assert rec.event_type == AuditEventType.HUMAN_APPROVAL
        assert rec.agent_id == "agent-1"
        assert rec.actor == "reviewer"
        assert rec.details == {"reason": "ok"}
        assert rec.execution_id == "exec-9"

    def test_get_agent_audit_filters_agent_exactly(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        center.record_event("a", AuditEventType.AGENT_CREATED, {})
        center.record_event("ab", AuditEventType.AGENT_CREATED, {})

        only_a = center.get_agent_audit("a")
        assert [r.agent_id for r in only_a] == ["a"], "agent_id 子串被误匹配"

    def test_get_agent_audit_respects_limit_and_order(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        for i in range(5):
            center.record_event("a", AuditEventType.TOOL_SELECTED, {"i": i})

        got = center.get_agent_audit("a", limit=3)
        assert [r.details["i"] for r in got] == [2, 3, 4], "应取最近 3 条且按写入顺序"

    def test_statistics_come_from_database(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        center.record_event("a", AuditEventType.AGENT_CREATED, {})
        center.record_event("a", AuditEventType.AGENT_CREATED, {})
        center.record_event("a", AuditEventType.TOOL_EXECUTED, {})

        stats = center.get_audit_statistics()
        assert stats["total_records"] == 3
        assert stats["by_event_type"] == {"AGENT_CREATED": 2, "TOOL_EXECUTED": 1}
        assert stats["tenant_id"] == tid

    def test_verify_append_only_true_on_untouched_rows(self, env):
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        center.record_event("a", AuditEventType.AGENT_CREATED, {"k": "v"})
        assert center.verify_append_only() is True

    def test_verify_append_only_detects_tampering(self, env):
        """直接改库必须让完整性校验变红 —— 这是「不可篡改」的唯一实证。"""
        db, tid, _ = env
        center = AgentAuditCenter(db, tid)
        center.record_event("a", AuditEventType.AGENT_CREATED, {"k": "v"})

        db.execute(text(
            "UPDATE ai_execution_events SET details_json = :d WHERE tenant_id = :t"),
            {"d": json.dumps({"agent_id": "a", "execution_scoped": False,
                              "details": {"k": "tampered"}}), "t": tid})
        db.commit()
        db.expire_all()

        assert center.verify_append_only() is False


# --------------------------------------------------------------------------- #
# F-2：checkpoint 审计必须真正落库
# --------------------------------------------------------------------------- #

class TestCheckpointAudit:

    def test_save_checkpoint_persists_audit_event(self, env):
        db, tid, _ = env
        cp = ExecutionCheckpoint(db, tid)

        saved = cp.save_checkpoint(
            execution_id="exec-cp-1",
            graph_id="graph-1",
            completed_nodes=["n1", "n2"],
            pending_nodes=["n3"],
            failed_nodes={"n4": "boom"},
            context_snapshot_id="snap-1",
        )

        rows = _rows(db, tid)
        assert len(rows) == 1, "_log_checkpoint_to_audit 仍未落库"
        row = rows[0]
        assert row.event_type == "CHECKPOINT_SAVED"
        assert row.execution_id == "exec-cp-1"
        assert row.event_id == f"{saved['checkpoint_id']}-saved"
        d = _details(row)
        assert d["checkpoint_id"] == saved["checkpoint_id"]
        assert d["graph_id"] == "graph-1"
        assert d["completed_nodes"] == ["n1", "n2"]
        assert d["pending_nodes"] == ["n3"]
        assert d["failed_node_count"] == 1
        assert d["context_snapshot_id"] == "snap-1"
        assert row.integrity_hash

    def test_two_saves_two_events_no_duplicate(self, env):
        db, tid, _ = env
        cp = ExecutionCheckpoint(db, tid)
        a = cp.save_checkpoint("exec-1", "g", [], [], {})
        b = cp.save_checkpoint("exec-1", "g", [], [], {})

        rows = _rows(db, tid)
        assert len(rows) == 2
        assert len({r.event_id for r in rows}) == 2
        assert a["checkpoint_id"] != b["checkpoint_id"]

    def test_commit_false_joins_caller_transaction(self, env):
        db, tid, _ = env
        ExecutionCheckpoint(db, tid).save_checkpoint(
            "exec-1", "g", [], [], {}, commit=False)
        db.rollback()
        assert _rows(db, tid) == []

    def test_audit_failure_is_not_swallowed(self, env, monkeypatch):
        db, tid, _ = env

        def boom(self, payload):
            raise RuntimeError("audit backend down")

        monkeypatch.setattr(
            "ai.execution_persistence.ExecutionPersistenceService.persist_audit_event",
            boom)

        with pytest.raises(RuntimeError, match="audit backend down"):
            ExecutionCheckpoint(db, tid).save_checkpoint("exec-1", "g", [], [], {})

        assert _rows(db, tid) == []


# --------------------------------------------------------------------------- #
# 守卫回归：两条空实现不得复活
# --------------------------------------------------------------------------- #

class TestGuardRegression:

    def test_no_noop_audit_entry_anywhere(self):
        from pathlib import Path

        backend = Path(__file__).resolve().parent.parent
        import ast

        offenders = []
        for path in sorted(backend.rglob("*.py")):
            rel = path.relative_to(backend)
            if any(x in rel.parts for x in ("tests", "__tests__", "__pycache__")):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for site in guard.audit_entry_without_write(tree):
                if site.kind == "audit_entry_noop":
                    offenders.append(f"{rel}::{site.func}")
        assert offenders == [], f"仍有名为写审计的空实现：{offenders}"
