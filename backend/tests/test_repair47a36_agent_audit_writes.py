"""REPAIR-47A-36 — Agent 治理生产路径审计写入点补齐。

覆盖：
- AgentGovernanceManager._log_state_transition → AGENT_STATE_CHANGE（agent:<id> scope）
- AgentGovernanceManager.update_policy → POLICY_UPDATED（previous 为变更前快照）
- PolicyEnforcementEngine.log_validation_result → POLICY_VALIDATION_PASSED / FAILED
- 审计写入失败时异常上抛且不落审计行（fail closed）
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_governance.agent_governance import AgentGovernanceManager
from agent_governance.policy_engine import PolicyEnforcementEngine
from models import AIExecutionEvent, Base, Tenant


@pytest.fixture()
def db():
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    S = sessionmaker(bind=tmp_engine)
    s = S()
    t = Tenant(code="ag36", name="AG36", status="active")
    s.add(t)
    s.commit()
    tid = t.id
    s.close()
    yield S, tid
    tmp_engine.dispose()


def _events(S, tenant_id):
    s = S()
    try:
        return (s.query(AIExecutionEvent)
                .filter(AIExecutionEvent.tenant_id == tenant_id)
                .order_by(AIExecutionEvent.id).all())
    finally:
        s.close()


def test_log_state_transition_persists_audit_event(db):
    S, tid = db
    s = S()
    try:
        mgr = AgentGovernanceManager(s, tid)
        mgr._log_state_transition("agent-x", "CREATED", "ACTIVE",
                                  "approved by operator", "admin")
    finally:
        s.close()
    rows = _events(S, tid)
    assert len(rows) == 1
    row = rows[0]
    assert row.event_type == "AGENT_STATE_CHANGE"
    assert row.execution_id == "agent:agent-x"
    assert row.actor == "admin"
    assert "approved by operator" in row.details_json
    assert "CREATED" in row.details_json and "ACTIVE" in row.details_json
    assert row.integrity_hash


def test_update_policy_records_changed_fields_with_previous_snapshot(db):
    S, tid = db
    s = S()
    try:
        mgr = AgentGovernanceManager(s, tid)
        mgr.update_policy("agent-y", {"max_node_count": 99, "unknown_key": 1},
                          "operator")
    finally:
        s.close()
    rows = _events(S, tid)
    assert len(rows) == 1
    row = rows[0]
    assert row.event_type == "POLICY_UPDATED"
    detail = row.details_json
    assert "max_node_count" in detail
    assert "unknown_key" not in detail
    assert '"previous": {"max_node_count": 50}' in detail
    assert '"new": {"max_node_count": 99}' in detail


def test_log_validation_result_writes_passed_and_failed(db):
    S, tid = db
    s = S()
    try:
        engine = PolicyEnforcementEngine(s, tid)
        engine.log_validation_result("exec-1", {
            "allowed": True, "agent_id": "7",
            "checks": {"policy": "pass"},
            "constraints": {"tool_count": 1},
        })
        engine.log_validation_result("exec-2", {
            "allowed": False, "agent_id": "7",
            "policy_violations": ["tool calls exceed limit"],
        })
    finally:
        s.close()
    rows = _events(S, tid)
    assert [r.event_type for r in rows] == [
        "POLICY_VALIDATION_PASSED", "POLICY_VALIDATION_FAILED"]
    assert rows[0].execution_id == "exec-1"
    assert rows[0].actor == "system"
    assert "checks" in rows[0].details_json
    assert rows[1].execution_id == "exec-2"
    assert "tool calls exceed limit" in rows[1].details_json


def test_audit_failure_is_not_swallowed(db, monkeypatch):
    S, tid = db
    from ai.execution_persistence import ExecutionPersistenceService

    def boom(self, payload):
        raise RuntimeError("audit storage unavailable")

    monkeypatch.setattr(ExecutionPersistenceService, "persist_audit_event", boom)
    s = S()
    try:
        mgr = AgentGovernanceManager(s, tid)
        with pytest.raises(RuntimeError):
            mgr._log_state_transition("agent-z", "CREATED", "ACTIVE", "r", "admin")
    finally:
        s.close()
    assert _events(S, tid) == []
