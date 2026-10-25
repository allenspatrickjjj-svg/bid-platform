"""V1.0-48 / Phase 10.3 — 投标流程模板测试。

覆盖：
- 模板声明：阶段顺序对齐 roadmap（立项 → 解析 → 选型 → 报价 → 出稿 → 复核）、
  动作 / 条件必须已在装配层注册、节点 id 唯一；
- 工具绑定一致性：`tool_binding` 必须来自 Agent Tool Registry（9.1/9.2）的
  已声明工具，且 risk 与工具定义一致 —— 本阶段只声明不执行；
- 服务端权威实例化：未知模板 404、只允许覆盖 workflow_id/name、
  越界 / 类型错误 400、节点结构不可被调用方注入；
- 六阶段动作的真实确定性行为：立项必填校验、解析切分、选型稳定排序、
  报价到分、出稿汇总、复核闸门、交付闸门；
- fail-closed：任一阶段失败则下游 BLOCKED，整体 not succeeded；
- 条件跳过：`review_required=false` 时复核跳过且交付仍按规则放行；
- 模板不落库：实例化 / 运行前后业务表行数不变。

隔离：独立内存 SQLite engine + StaticPool + monkeypatch，绝不触碰真实 bid_platform.db。
"""
from __future__ import annotations

import inspect
import json

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

import bid_workflow
import main as app_main
import workflow_runtime
from ai.agent.bid_tools import BID_TOOL_NAMES, bid_tool_definitions
from database import Base, get_db
from workflow import (
    WorkflowDefinition,
    WorkflowEngine,
    WorkflowExecutionContext,
    WorkflowNode,
    WorkflowNodeStatus,
)


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #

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
    yield c, db, tmp_engine
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _auth(c, username="admin"):
    r = c.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _defn(definition: dict) -> WorkflowDefinition:
    return WorkflowDefinition(
        definition["workflow_id"],
        definition["name"],
        tuple(WorkflowNode(
            node["node_id"], node["action"],
            tuple(node["depends_on"]), node["condition"])
            for node in definition["nodes"]),
    )


def _ctx(payload: dict) -> WorkflowExecutionContext:
    return WorkflowExecutionContext(
        tenant_id=1, user_id=1, task_id="task-bid", input=payload)


def _run(definition: dict, payload: dict):
    return WorkflowEngine(workflow_runtime.build_registry()).execute(
        _defn(definition), _ctx(payload))


def _run_single(action: str, payload: dict):
    """只跑一个节点，便于精确断言单阶段行为。"""
    definition = {
        "workflow_id": f"wf-{action}",
        "name": action,
        "nodes": [{"node_id": "n1", "action": action,
                   "depends_on": [], "condition": None}],
    }
    return _run(definition, payload).get("n1")


GOOD_PROJECT = {"project_id": 7, "project_name": "某市政务云", "owner": "张伟",
                "budget": 1200000}
GOOD_INPUT = {
    "project": dict(GOOD_PROJECT),
    "tender_text": "1. 需提供三年运维服务\n2. 需支持国产化适配\n\n- 提供等保三级证明",
    "candidates": [{"name": "方案A", "score": 88},
                   {"name": "方案B", "score": 95},
                   {"name": "方案C", "score": 88}],
    "top_n": 2,
    "items": [{"name": "服务器", "quantity": 10, "unit_cost": 20000,
               "unit_price": 26000}],
    "review_checklist": {"技术方案完整": True, "报价合规": True},
}


# --------------------------------------------------------------------------- #
# 1. 模板声明
# --------------------------------------------------------------------------- #

class TestTemplateDeclaration:

    def test_standard_template_follows_roadmap_stage_order(self):
        template = bid_workflow.get_template(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        assert [node["node_id"] for node in template["nodes"]] == [
            "bid.initiate", "bid.parse", "bid.select", "bid.quote",
            "bid.draft", "bid.review", "bid.deliver"]
        assert [node["label"] for node in template["nodes"]] == [
            "立项", "解析", "选型", "报价", "出稿", "复核", "定稿交付"]

    @pytest.mark.parametrize("template_id", [bid_workflow.BID_STANDARD_TEMPLATE_ID,
                                             bid_workflow.BID_LEAN_TEMPLATE_ID])
    def test_every_template_action_and_condition_is_registered(self, template_id):
        template = bid_workflow.get_template(template_id)
        for node in template["nodes"]:
            assert node["action"] in workflow_runtime.action_names()
            if node["condition"]:
                assert node["condition"] in workflow_runtime.condition_names()

    @pytest.mark.parametrize("template_id", [bid_workflow.BID_STANDARD_TEMPLATE_ID,
                                             bid_workflow.BID_LEAN_TEMPLATE_ID])
    def test_node_ids_are_unique_and_dependencies_resolve(self, template_id):
        definition = bid_workflow.instantiate(template_id)
        ids = [node["node_id"] for node in definition["nodes"]]
        assert len(ids) == len(set(ids))
        _defn(definition)  # 构造即校验缺失依赖与循环

    def test_review_stage_is_a_gate_guarded_by_condition(self):
        template = bid_workflow.get_template(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        review = next(n for n in template["nodes"] if n["node_id"] == "bid.review")
        assert review["condition"] == "bid.review.enabled"
        assert set(review["depends_on"]) == {"bid.parse", "bid.select",
                                            "bid.quote", "bid.draft"}

    def test_catalog_lists_two_templates(self):
        templates = bid_workflow.list_templates()
        assert {item["template_id"] for item in templates} == {
            bid_workflow.BID_STANDARD_TEMPLATE_ID,
            bid_workflow.BID_LEAN_TEMPLATE_ID}

    def test_catalog_returns_defensive_copies(self):
        first = bid_workflow.list_templates()[0]
        first["nodes"][0]["action"] = "tampered"
        first["name"] = "tampered"
        second = bid_workflow.list_templates()[0]
        assert second["nodes"][0]["action"] != "tampered"
        assert second["name"] != "tampered"

    def test_module_has_no_data_layer_dependency(self):
        source = inspect.getsource(bid_workflow)
        for token in ("sqlalchemy", "import requests", "import httpx", "Session",
                      "os.environ"):
            assert token not in source


# --------------------------------------------------------------------------- #
# 2. 工具绑定：只声明 + 一致性校验（执行留待 10.4）
# --------------------------------------------------------------------------- #

class TestToolBindings:

    @pytest.mark.parametrize("template_id", [bid_workflow.BID_STANDARD_TEMPLATE_ID,
                                             bid_workflow.BID_LEAN_TEMPLATE_ID])
    def test_bindings_come_from_agent_tool_catalog(self, template_id):
        bindings = bid_workflow.template_tool_bindings(template_id)
        assert bindings, "模板应至少声明一个工具绑定"
        assert set(bindings) <= BID_TOOL_NAMES

    def test_binding_risk_matches_tool_definition(self):
        definitions = {item.name: item for item in bid_tool_definitions()}
        for template in bid_workflow.list_templates():
            for node in template["nodes"]:
                binding = node["tool_binding"]
                if not binding:
                    assert node["tool_risk"] is None
                    continue
                assert node["tool_risk"] == definitions[binding].risk.value

    def test_write_tool_binding_is_flagged_for_confirmation(self):
        # 出稿阶段绑定的是写工具，必须显式标为 write，供前端提示人工确认。
        standard = bid_workflow.get_template(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        draft = next(n for n in standard["nodes"] if n["node_id"] == "bid.draft")
        assert draft["tool_binding"] == "bid.task.create"
        assert draft["tool_risk"] == "write"

    def test_bindings_are_not_executed_by_the_engine(self):
        # 编排层不 import 工具实现；绑定只是元数据。
        assert "bid_tools" not in inspect.getsource(bid_workflow)
        assert "bid_tools" not in inspect.getsource(workflow_runtime)


# --------------------------------------------------------------------------- #
# 3. 服务端权威实例化
# --------------------------------------------------------------------------- #

class TestInstantiate:

    def test_unknown_template_is_rejected(self):
        with pytest.raises(bid_workflow.BidWorkflowTemplateNotFoundError):
            bid_workflow.instantiate("bid.unknown")

    def test_defaults_use_template_id_and_name(self):
        definition = bid_workflow.instantiate(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        assert definition["workflow_id"] == bid_workflow.BID_STANDARD_TEMPLATE_ID
        assert definition["name"] == "标准投标流程"

    def test_overrides_only_apply_to_id_and_name(self):
        blueprint = bid_workflow.instantiate(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        customized = bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID,
            workflow_id="wf-custom", name="自定义名称")
        assert customized["workflow_id"] == "wf-custom"
        assert customized["name"] == "自定义名称"
        assert customized["nodes"] == blueprint["nodes"]

    def test_oversized_id_is_rejected(self):
        with pytest.raises(bid_workflow.BidWorkflowTemplateError):
            bid_workflow.instantiate(
                bid_workflow.BID_STANDARD_TEMPLATE_ID,
                workflow_id="x" * (bid_workflow.MAX_WORKFLOW_ID_CHARS + 1))

    def test_non_string_name_is_rejected(self):
        with pytest.raises(bid_workflow.BidWorkflowTemplateError):
            bid_workflow.instantiate(
                bid_workflow.BID_STANDARD_TEMPLATE_ID, name=123)

    def test_instantiated_definition_has_no_stage_metadata(self):
        # 送进引擎的定义体只含引擎字段，元数据不污染执行面。
        definition = bid_workflow.instantiate(bid_workflow.BID_STANDARD_TEMPLATE_ID)
        for node in definition["nodes"]:
            assert set(node) == {"node_id", "action", "depends_on", "condition"}


# --------------------------------------------------------------------------- #
# 4. 六阶段动作的真实行为
# --------------------------------------------------------------------------- #

class TestInitiateStage:

    def test_valid_project_passes(self):
        result = _run_single("bid.stage.initiate", {"project": dict(GOOD_PROJECT)})
        assert result.status is WorkflowNodeStatus.COMPLETED
        assert result.output["ok"] is True
        assert result.output["owner"] == "张伟"

    @pytest.mark.parametrize("missing", ["project_id", "project_name", "owner"])
    def test_missing_required_field_fails(self, missing):
        project = dict(GOOD_PROJECT)
        project.pop(missing)
        result = _run_single("bid.stage.initiate", {"project": project})
        assert result.status is WorkflowNodeStatus.FAILED

    def test_negative_budget_fails(self):
        project = dict(GOOD_PROJECT, budget=-1)
        result = _run_single("bid.stage.initiate", {"project": project})
        assert result.status is WorkflowNodeStatus.FAILED

    def test_missing_project_object_fails(self):
        assert _run_single("bid.stage.initiate", {}).status is WorkflowNodeStatus.FAILED


class TestParseStage:

    def test_items_are_extracted_and_numbering_stripped(self):
        result = _run_single("bid.stage.parse", {
            "tender_text": "1. 需提供三年运维服务\n2. 需支持国产化适配\n\n- 提供等保三级证明"})
        assert result.status is WorkflowNodeStatus.COMPLETED
        assert result.output["items"] == [
            "需提供三年运维服务", "需支持国产化适配", "提供等保三级证明"]
        assert result.output["item_count"] == 3

    @pytest.mark.parametrize("text", ["", "   ", None, 123])
    def test_empty_or_invalid_text_fails(self, text):
        assert _run_single("bid.stage.parse", {
            "tender_text": text}).status is WorkflowNodeStatus.FAILED

    def test_parse_is_deterministic(self):
        payload = {"tender_text": "1. 甲\n2. 乙\n3. 丙"}
        assert _run_single("bid.stage.parse", payload).output == \
            _run_single("bid.stage.parse", payload).output


class TestSelectStage:

    def test_top_n_is_sorted_by_score_then_name(self):
        result = _run_single("bid.stage.select", {
            "candidates": [{"name": "方案A", "score": 88},
                           {"name": "方案B", "score": 95},
                           {"name": "方案C", "score": 88}],
            "top_n": 2})
        assert result.output["selected_names"] == ["方案B", "方案A"]
        assert result.output["considered"] == 3

    def test_tie_is_broken_deterministically_by_name(self):
        payload = {"candidates": [{"name": "乙", "score": 90},
                                  {"name": "甲", "score": 90}], "top_n": 2}
        assert _run_single("bid.stage.select", payload).output["selected_names"] == \
            ["乙", "甲"]

    def test_empty_candidates_fail(self):
        assert _run_single("bid.stage.select", {"candidates": []}).status \
            is WorkflowNodeStatus.FAILED

    @pytest.mark.parametrize("top_n", [0, -3, "2", True, 1.5])
    def test_invalid_top_n_fails(self, top_n):
        result = _run_single("bid.stage.select", {
            "candidates": [{"name": "甲", "score": 1}], "top_n": top_n})
        assert result.status is WorkflowNodeStatus.FAILED

    def test_missing_name_fails(self):
        assert _run_single("bid.stage.select", {
            "candidates": [{"score": 90}]}).status is WorkflowNodeStatus.FAILED


class TestQuoteStage:

    def test_amounts_are_rounded_to_cents(self):
        result = _run_single("bid.stage.quote", {
            "items": [{"name": "小额项", "quantity": 3, "unit_cost": 0.005}]})
        assert result.status is WorkflowNodeStatus.COMPLETED
        assert result.output["estimated_cost"] == 0.02
        assert result.output["current_quote"] == 0.02

    def test_totals_and_margin(self):
        result = _run_single("bid.stage.quote", {"items": [
            {"name": "服务器", "quantity": 10, "unit_cost": 20000, "unit_price": 26000},
            {"name": "许可", "quantity": 5, "unit_cost": 1000, "unit_price": 1500}]})
        assert result.output["estimated_cost"] == 205000.0
        assert result.output["current_quote"] == 267500.0
        assert result.output["gross_profit"] == 62500.0
        assert result.output["gross_margin"] == 23.36
        assert result.output["currency"] == "CNY"

    @pytest.mark.parametrize("payload", [
        {"items": []},
        {"items": [{"name": "x", "quantity": 0, "unit_cost": 1}]},
        {"items": [{"name": "x", "quantity": 1, "unit_cost": -1}]},
        {"items": [{"name": "x", "quantity": 1}]},
        {"items": [{"name": "x", "quantity": 1, "unit_cost": 1}], "currency": "USD"},
        {"items": ["not-a-dict"]},
    ])
    def test_invalid_items_fail(self, payload):
        assert _run_single("bid.stage.quote", payload).status \
            is WorkflowNodeStatus.FAILED


class TestDraftReviewDeliverStages:

    def test_draft_summarizes_selection_and_quote(self):
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), GOOD_INPUT)
        draft = result.get("bid.draft")
        assert draft.status is WorkflowNodeStatus.COMPLETED
        assert draft.output["summary"]["selected_count"] == 2
        assert draft.output["summary"]["quote_total"] == 260000.0
        assert len(draft.output["outline"]) >= 5

    def test_draft_appends_extra_sections(self):
        definition = {
            "workflow_id": "wf-draft", "name": "draft",
            "nodes": [{"node_id": "n1", "action": "bid.stage.draft",
                       "depends_on": [], "condition": None}],
        }
        result = _run(definition, {"sections": ["附加章节"]}).get("n1")
        assert result.output["outline"][-1] == "附加章节"

    def test_review_fails_without_upstream_stages(self):
        definition = {
            "workflow_id": "wf-review", "name": "review",
            "nodes": [{"node_id": "n1", "action": "bid.stage.review",
                       "depends_on": [], "condition": None}],
        }
        assert _run(definition, {}).get("n1").status is WorkflowNodeStatus.FAILED

    def test_review_fails_when_checklist_item_is_false(self):
        payload = dict(GOOD_INPUT, review_checklist={"技术方案完整": True,
                                                     "报价合规": False})
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), payload)
        assert result.get("bid.review").status is WorkflowNodeStatus.FAILED
        assert result.get("bid.deliver").status is WorkflowNodeStatus.BLOCKED
        assert result.succeeded is False

    def test_deliver_fails_when_review_result_absent(self):
        definition = {
            "workflow_id": "wf-deliver", "name": "deliver",
            "nodes": [{"node_id": "n1", "action": "bid.stage.deliver",
                       "depends_on": [], "condition": None}],
        }
        assert _run(definition, {}).get("n1").status is WorkflowNodeStatus.FAILED

    def test_deliver_allows_explicit_review_waiver(self):
        definition = {
            "workflow_id": "wf-deliver", "name": "deliver",
            "nodes": [{"node_id": "n1", "action": "bid.stage.deliver",
                       "depends_on": [], "condition": None}],
        }
        result = _run(definition, {"review_required": False}).get("n1")
        assert result.status is WorkflowNodeStatus.COMPLETED
        assert result.output["review_skipped"] is True


# --------------------------------------------------------------------------- #
# 5. fail-closed 与条件跳过（标准模板端到端）
# --------------------------------------------------------------------------- #

class TestStandardTemplateFailClosed:

    def test_full_input_succeeds(self):
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), GOOD_INPUT)
        assert result.succeeded is True
        assert all(node.status is WorkflowNodeStatus.COMPLETED
                   for node in result.nodes)

    def test_initiate_failure_blocks_entire_chain(self):
        payload = dict(GOOD_INPUT, project={"project_name": "缺 id"})
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), payload)
        assert result.get("bid.initiate").status is WorkflowNodeStatus.FAILED
        for node_id in ("bid.parse", "bid.select", "bid.quote",
                        "bid.draft", "bid.review", "bid.deliver"):
            assert result.get(node_id).status is WorkflowNodeStatus.BLOCKED
        assert result.succeeded is False

    def test_quote_failure_blocks_draft_and_review(self):
        payload = dict(GOOD_INPUT, items=[])
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), payload)
        assert result.get("bid.quote").status is WorkflowNodeStatus.FAILED
        for node_id in ("bid.draft", "bid.review", "bid.deliver"):
            assert result.get(node_id).status is WorkflowNodeStatus.BLOCKED

    def test_review_skipped_when_not_required_and_deliver_proceeds(self):
        payload = dict(GOOD_INPUT, review_required=False)
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_STANDARD_TEMPLATE_ID), payload)
        assert result.get("bid.review").status is WorkflowNodeStatus.SKIPPED
        deliver = result.get("bid.deliver")
        assert deliver.status is WorkflowNodeStatus.COMPLETED
        assert deliver.output["review_skipped"] is True
        assert result.succeeded is True

    def test_lean_template_stops_at_draft(self):
        result = _run(bid_workflow.instantiate(
            bid_workflow.BID_LEAN_TEMPLATE_ID), GOOD_INPUT)
        assert result.succeeded is True
        assert [node.node_id for node in result.nodes][-1] == "bid.draft"


# --------------------------------------------------------------------------- #
# 6. HTTP 面：模板目录与实例化
# --------------------------------------------------------------------------- #

class TestTemplateHTTP:

    def test_requires_authentication(self, client):
        c, _db, _engine = client
        assert c.get("/api/workflow/templates").status_code == 401

    def test_instantiate_requires_authentication(self, client):
        c, _db, _engine = client
        assert c.post("/api/workflow/templates/bid.standard/instantiate").status_code == 401

    def test_templates_endpoint_returns_catalog(self, client):
        c, _db, _engine = client
        r = c.get("/api/workflow/templates", headers=_auth(c))
        assert r.status_code == 200, r.text
        body = r.json()
        ids = {item["template_id"] for item in body["templates"]}
        assert ids == {"bid.standard", "bid.lean"}
        standard = next(t for t in body["templates"]
                        if t["template_id"] == "bid.standard")
        assert standard["node_count"] == 7
        assert standard["stage_count"] == 7

    def test_catalog_exposes_bid_stage_actions(self, client):
        c, _db, _engine = client
        r = c.get("/api/workflow/catalog", headers=_auth(c))
        names = {item["name"] for item in r.json()["actions"]}
        assert {"bid.stage.initiate", "bid.stage.parse", "bid.stage.select",
                "bid.stage.quote", "bid.stage.draft", "bid.stage.review",
                "bid.stage.deliver"} <= names
        conds = {item["name"] for item in r.json()["conditions"]}
        assert "bid.review.enabled" in conds

    def test_instantiate_unknown_template_returns_404(self, client):
        c, _db, _engine = client
        r = c.post("/api/workflow/templates/bid.ghost/instantiate", headers=_auth(c))
        assert r.status_code == 404

    def test_instantiate_rejects_oversized_name_with_400(self, client):
        c, _db, _engine = client
        r = c.post("/api/workflow/templates/bid.standard/instantiate",
                   headers=_auth(c), json={"name": "x" * 500})
        assert r.status_code == 400

    def test_instantiate_returns_definition_layers_and_order(self, client):
        c, _db, _engine = client
        r = c.post("/api/workflow/templates/bid.standard/instantiate",
                   headers=_auth(c), json={"workflow_id": "wf-http", "name": "HTTP 流程"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["workflow_id"] == "wf-http"
        assert body["name"] == "HTTP 流程"
        assert body["layers"] == [["bid.initiate"], ["bid.parse"], ["bid.select"],
                                 ["bid.quote"], ["bid.draft"], ["bid.review"],
                                 ["bid.deliver"]]
        assert body["order"][0] == "bid.initiate"
        assert body["definition"]["nodes"][0]["node_id"] == "bid.initiate"

    def test_instantiated_definition_passes_server_validate(self, client):
        c, _db, _engine = client
        headers = _auth(c)
        definition = c.post("/api/workflow/templates/bid.standard/instantiate",
                            headers=headers, json={}).json()["definition"]
        r = c.post("/api/workflow/validate", headers=headers, json=definition)
        assert r.status_code == 200, r.text
        assert r.json()["valid"] is True

    def test_template_runs_end_to_end_via_http(self, client):
        c, _db, _engine = client
        headers = _auth(c)
        definition = c.post("/api/workflow/templates/bid.standard/instantiate",
                            headers=headers, json={}).json()["definition"]
        r = c.post("/api/workflow/run", headers=headers,
                   json={**definition, "input": GOOD_INPUT})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["succeeded"] is True
        statuses = {node["node_id"]: node["status"] for node in body["nodes"]}
        assert set(statuses.values()) == {"completed"}
        deliver = next(n for n in body["nodes"] if n["node_id"] == "bid.deliver")
        assert json.loads(deliver["output"]["json"])["gate_passed"] is True

    def test_template_failure_is_reported_not_500(self, client):
        c, _db, _engine = client
        headers = _auth(c)
        definition = c.post("/api/workflow/templates/bid.standard/instantiate",
                            headers=headers, json={}).json()["definition"]
        payload = dict(GOOD_INPUT,
                       review_checklist={"技术方案完整": False})
        r = c.post("/api/workflow/run", headers=headers,
                   json={**definition, "input": payload})
        assert r.status_code == 200
        body = r.json()
        assert body["succeeded"] is False
        statuses = {node["node_id"]: node["status"] for node in body["nodes"]}
        assert statuses["bid.review"] == "failed"
        assert statuses["bid.deliver"] == "blocked"


# --------------------------------------------------------------------------- #
# 7. 不落库
# --------------------------------------------------------------------------- #

class TestNoPersistence:

    def test_instantiate_and_run_do_not_write_business_tables(self, client):
        c, db, _engine = client
        headers = _auth(c)

        def counts():
            tables = Base.metadata.sorted_tables
            return {table.name: db.execute(
                select(func.count()).select_from(table)).scalar()
                for table in tables}

        before = counts()
        definition = c.post("/api/workflow/templates/bid.standard/instantiate",
                            headers=headers, json={}).json()["definition"]
        assert c.post("/api/workflow/run", headers=headers,
                      json={**definition, "input": GOOD_INPUT}).status_code == 200
        assert c.get("/api/workflow/templates", headers=headers).status_code == 200
        after = counts()
        # Phase 10.4-G1：run 会创建一行 run 级 AITaskPackage（真实 Task Scope，预期 +1）；
        # 除此之外**其余全部业务表**行数必须零变化（确定性模板仍无副作用）。
        assert after.pop("ai_task_packages", 0) == before.pop("ai_task_packages", 0) + 1
        # Phase 46：run 按治理要求写 1 条 AuditLog（审计表，非业务状态）。
        # 这不是放宽「无副作用」契约：其余业务表仍必须零变化（下一行断言）。
        assert after.pop("audit_logs", 0) == before.pop("audit_logs", 0) + 1
        assert after == before
