"""V1.0-46 / Phase 10.2 — 可视化流程编排 REST（HTTP 面）测试。

覆盖：
- 未登录 401（catalog / validate / run）
- 目录返回可用动作 / 条件与限额
- 服务端权威 DAG 校验：合法分层、循环、缺失依赖、重复 id、未注册动作
- 畸形载荷一律 400（不是 500）
- 成功试运行：状态、依赖结果传递
- 条件跳过（skip）
- 失败 fail closed：失败节点阻断下游（blocked），整体 not succeeded
- 身份不可伪造：请求体 tenant/user 被忽略，取服务端会话与租户成员关系
- 输入 / 节点数超限 400

隔离：独立内存 SQLite engine + StaticPool + monkeypatch，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from database import Base, get_db
import main as app_main
from workflow_runtime import MAX_INPUT_CHARS


@pytest.fixture()
def client(monkeypatch):
    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine)
    db = TmpSession()
    import seed as seed_mod
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    app_main.app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app_main.app)
    yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _definition(**overrides):
    payload = {
        "workflow_id": "wf-demo",
        "name": "演示流程",
        "nodes": [
            {"node_id": "start", "action": "input.echo"},
            {"node_id": "upper", "action": "text.uppercase", "depends_on": ["start"]},
        ],
    }
    payload.update(overrides)
    return payload


def _outputs(body):
    """把 run 响应整理为 {node_id: (status, parsed_output_dict_or_None)}。"""
    result = {}
    for node in body["nodes"]:
        raw = node.get("output") or {}
        parsed = json.loads(raw.get("json", "null")) if raw else None
        result[node["node_id"]] = (node["status"], parsed)
    return result


class TestWorkflowAuth:

    @pytest.mark.parametrize("method,path", [
        ("get", "/api/workflow/catalog"),
        ("post", "/api/workflow/validate"),
        ("post", "/api/workflow/run"),
    ])
    def test_unauth_401(self, client, method, path):
        c, _db = client
        r = c.request(method, path, json=_definition())
        assert r.status_code == 401, r.text


class TestWorkflowCatalog:

    def test_catalog_lists_actions_and_conditions(self, client):
        c, _db = client
        r = c.get("/api/workflow/catalog", headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        actions = {a["name"] for a in body["actions"]}
        conditions = {x["name"] for x in body["conditions"]}
        assert {"input.echo", "text.uppercase", "assert.required"} <= actions
        assert {"always", "input.flag"} <= conditions
        assert body["limits"]["max_nodes"] > 0
        for spec in body["actions"]:
            assert spec["label"] and spec["description"]


class TestWorkflowValidate:

    def test_valid_definition_returns_layers(self, client):
        c, _db = client
        r = c.post("/api/workflow/validate", json=_definition(), headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["valid"] is True
        assert body["layers"] == [["start"], ["upper"]]
        assert body["order"] == ["start", "upper"]
        assert body["node_count"] == 2

    def test_cycle_rejected(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "input.echo", "depends_on": ["b"]},
            {"node_id": "b", "action": "input.echo", "depends_on": ["a"]},
        ])
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "循环" in r.json()["detail"]

    def test_missing_dependency_rejected(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "input.echo", "depends_on": ["ghost"]},
        ])
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_duplicate_node_id_rejected(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "input.echo"},
            {"node_id": "a", "action": "text.length"},
        ])
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_unregistered_action_rejected(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "db.drop_everything"},
        ])
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "未注册" in r.json()["detail"]

    def test_unregistered_condition_rejected(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "input.echo", "condition": "secret.backdoor"},
        ])
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text

    @pytest.mark.parametrize("payload", [
        [],                                  # 顶层不是对象
        {"nodes": "not-a-list"},             # nodes 非数组
        {"nodes": []},                       # 空节点
        {"nodes": ["not-an-object"]},        # 节点非对象
        {"nodes": [{"action": "input.echo"}]},                     # 缺 node_id
        {"nodes": [{"node_id": "a"}]},                             # 缺 action
        {"nodes": [{"node_id": "a", "action": "input.echo",
                    "depends_on": [123]}]},                        # 依赖非字符串
        {"workflow_id": "w", "name": "n", "nodes": [
            {"node_id": "a", "action": "input.echo", "condition": 5}]},   # 条件非字符串
    ])
    def test_malformed_payload_400_not_500(self, client, payload):
        c, _db = client
        r = c.post("/api/workflow/validate", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_too_many_nodes_rejected(self, client):
        c, _db = client
        nodes = [{"node_id": f"n{i}", "action": "input.echo"} for i in range(51)]
        r = c.post("/api/workflow/validate", json=_definition(nodes=nodes), headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_empty_workflow_id_rejected(self, client):
        c, _db = client
        r = c.post("/api/workflow/validate",
                   json=_definition(workflow_id="", name=""), headers=_auth(c))
        assert r.status_code == 400, r.text


class TestWorkflowRun:

    def test_run_success_passes_dependency_results(self, client):
        c, _db = client
        payload = _definition(input={"text": "hello"})
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["succeeded"] is True
        outs = _outputs(body)
        assert outs["start"][0] == "completed"
        assert outs["start"][1] == {"input": {"text": "hello"}}
        assert outs["upper"] == ("completed", {"text": "HELLO"})

    def test_run_condition_skip(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "start", "action": "input.echo"},
            {"node_id": "maybe", "action": "text.length",
             "depends_on": ["start"], "condition": "input.flag"},
        ], input={})
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        assert _outputs(body)["maybe"][0] == "skipped"
        assert body["succeeded"] is True

    def test_run_fail_closed_blocks_downstream(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "gate", "action": "assert.required"},
            {"node_id": "after", "action": "text.length", "depends_on": ["gate"]},
        ], input={"required": ["a", "b"], "fields": {"a": "1"}})
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        outs = _outputs(body)
        assert outs["gate"][0] == "failed"
        assert outs["after"][0] == "blocked"
        assert body["succeeded"] is False
        # 错误信息为受控文案，不泄漏内部堆栈
        assert "Traceback" not in json.dumps(body)

    def test_run_identity_not_spoofable(self, client):
        c, _db = client
        auth = _auth(c)
        me = c.get("/api/auth/me", headers=auth).json()
        payload = _definition(nodes=[
            {"node_id": "who", "action": "context.info"},
        ])
        # 请求体伪造身份字段：必须被忽略
        payload["tenant_id"] = 999
        payload["user_id"] = 999
        payload["input"] = {"tenant_id": 999, "user_id": 999}
        r = c.post("/api/workflow/run", json=payload, headers=auth)
        assert r.status_code == 200, r.text
        info = _outputs(r.json())["who"][1]
        assert info["user_id"] == me["id"]
        assert info["tenant_id"] != 999
        assert info["tenant_id"] > 0

    def test_run_input_not_object_400(self, client):
        c, _db = client
        payload = _definition(input="not-an-object")
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text

    def test_run_oversized_input_rejected(self, client):
        c, _db = client
        payload = _definition(input={"text": "x" * (MAX_INPUT_CHARS + 10)})
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text
        assert "上限" in r.json()["detail"]

    def test_run_invalid_dag_never_executes(self, client):
        c, _db = client
        payload = _definition(nodes=[
            {"node_id": "a", "action": "input.echo", "depends_on": ["b"]},
            {"node_id": "b", "action": "input.echo", "depends_on": ["a"]},
        ])
        r = c.post("/api/workflow/run", json=payload, headers=_auth(c))
        assert r.status_code == 400, r.text
