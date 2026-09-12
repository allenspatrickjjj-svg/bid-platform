"""Phase 10.4-D 收尾 — 把 resolve_principal 注入 Workflow 身份上下文（注入式）。

验证点：
1. workflow_runtime 装配层**不** import 任何数据层（models / database / identity_bridge
   / alembic），仅依赖 PrincipalResolver 协议（依赖倒置）。
2. 注入 fake resolver 时，identity.resolve_principal 动作返回解析出的 principal。
3. 未注入 resolver（None）时返回 principal_resolver_not_configured（fail-closed 占位）。
4. resolver 返回 None（未绑定）时返回 no_bound_tenant_user（fail-closed，不抛异常）。
5. 真实 DbPrincipalResolver 在隔离内存库上：已绑定返回 {id,status}，未绑定返回 None。
"""
from __future__ import annotations

import pathlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from identity_bridge import DbPrincipalResolver
from models import LegacyUserMembership, Tenant, TenantUser, User
from workflow import (
    WorkflowDefinition,
    WorkflowEngine,
    WorkflowExecutionContext,
    WorkflowNode,
    WorkflowNodeStatus,
)
from workflow_runtime import PrincipalResolver, build_registry


# --------------------------------------------------------------------------- #
# 1. 装配层零数据层耦合
# --------------------------------------------------------------------------- #

def test_workflow_runtime_does_not_import_data_layer():
    src = pathlib.Path(__file__).resolve().parent.parent / "workflow_runtime.py"
    text = src.read_text(encoding="utf-8")
    banned = (
        "from models", "import models",
        "from database", "import database",
        "from identity_bridge", "import identity_bridge",
        "from alembic", "import alembic",
    )
    for token in banned:
        assert token not in text, f"workflow_runtime 不得 import 数据层，命中 {token!r}"
    import workflow_runtime
    assert not hasattr(workflow_runtime, "DbPrincipalResolver")
    assert not hasattr(workflow_runtime, "resolve_principal")


# --------------------------------------------------------------------------- #
# 2~4. 注入式动作行为（不触碰数据库）
# --------------------------------------------------------------------------- #

class FakeResolver:
    def __init__(self, value):
        self._value = value

    def resolve(self, user_id: int, tenant_id: int):
        return self._value


def _single_node_def(action: str) -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="w1", name="t",
        nodes=(WorkflowNode(node_id="n", action=action),),
    )


def _run(action: str, resolver=None) -> "WorkflowNodeStatus":
    registry = build_registry(resolver)
    engine = WorkflowEngine(registry)
    ctx = WorkflowExecutionContext(tenant_id=1, user_id=2, task_id="t")
    return engine.execute(_single_node_def(action), ctx).get("n")


def test_resolve_principal_action_is_registered():
    registry = build_registry()
    # 未注册会抛 WorkflowRegistrationError；此处不抛即通过
    assert callable(registry.action("identity.resolve_principal"))


def test_resolve_principal_via_injected_resolver():
    node = _run("identity.resolve_principal",
                FakeResolver({"id": 7, "status": "active"}))
    assert node.status == WorkflowNodeStatus.COMPLETED
    assert node.output == {
        "resolved": True,
        "principal_id": 7,
        "principal_status": "active",
    }


def test_resolve_principal_no_resolver_configured():
    node = _run("identity.resolve_principal", None)
    assert node.status == WorkflowNodeStatus.COMPLETED
    assert node.output == {
        "resolved": False,
        "reason": "principal_resolver_not_configured",
    }


def test_resolve_principal_unbound():
    node = _run("identity.resolve_principal", FakeResolver(None))
    assert node.status == WorkflowNodeStatus.COMPLETED
    assert node.output == {
        "resolved": False,
        "reason": "no_bound_tenant_user",
    }


def test_db_principal_resolver_bound_and_unbound():
    # 隔离内存库：按当前 models 建表（含 104c002 的 bridge_bound_at/by），
    # 绝不触碰 conftest 初始化的真实 bid_platform.db。使用高位 id 避免与
    # init_db 默认种子（低 id）冲突。
    tmp_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=tmp_engine)
    Session = sessionmaker(bind=tmp_engine)
    db = Session()
    try:
        db.add_all([
            Tenant(id=9001, code="t1", name="T1"),
            User(id=9002, username="u2", password_hash="x", role="member"),
            User(id=9003, username="u3", password_hash="x", role="member"),
            TenantUser(id=9109, tenant_id=9001, username="tu9",
                       password_hash="x", status="active"),
            LegacyUserMembership(
                id=9001, user_id=9002, tenant_id=9001, role_code="member",
                tenant_user_id=9109),
            LegacyUserMembership(
                id=9002, user_id=9003, tenant_id=9001, role_code="member"),
        ])
        db.commit()

        resolver = DbPrincipalResolver(db)
        assert isinstance(resolver, PrincipalResolver)  # 结构满足协议
        assert resolver.resolve(9002, 9001) == {"id": 9109, "status": "active"}
        assert resolver.resolve(9003, 9001) is None  # 未绑定 → None
    finally:
        db.close()
