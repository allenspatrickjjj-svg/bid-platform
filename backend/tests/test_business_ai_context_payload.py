"""BUSINESS-AI-CONTEXT-PAYLOAD-FIX-001 — selection.match_assist 业务载荷离线验收。

零真实网络 / 零生产库：PLATFORM_AI 走 hermetic AIService（FakeHttpTransport），
全部数据造于内存 SQLite。覆盖任务 G4 清单：
 1. 有效 CONFIRMED 选型：实际业务字段进入最终提示词（而非仅类别元数据）。
 2. 候选商品、需求、匹配结果与源数据一致。
 3. 缺少（未确认）选型版本 → 拒绝，不降级为伪造上下文。
 4. 缺少必要载荷（CONFIRMED 但无候选/需求）→ 空载荷诚实下发，不虚构匹配结果。
 5. 非当前租户的数据不能进入提示词。
 6. 未确认版本不能绕过 Readiness 门禁。
 7. Context Manifest 与实际提示词载荷一致（digest 覆盖载荷，TOCTOU）。
 8. AIJob 状态流转、错误处理与既有能力路由行为不回归。
 9. 其他 task type 的 manifest 形态不受影响（回归护栏）。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import ai.service as ai_service_module
import business_ai_context as ctx
import main as app_main
import rbac as rbac_service
import seed as seed_mod
import selection_service
from auth import hash_password
from business_ai_launcher import _build_user_prompt
from database import Base, get_db
from ai.adapters.openai_compat import OpenAICompatibleAdapter
from ai.adapters.runtime import ProviderAdapterRuntime
from ai.adapters.secrets import EnvSecretResolver
from ai.adapters.transport import TransportResponse
from ai.entities import AdapterType
from ai.model_registry import ModelRegistry
from ai.provider_registry import ProviderRegistry
from ai.service import AIService
from helpers import FakeHttpTransport, make_model, make_provider, openai_body
from models import (
    AIJob, CanonicalProduct, LegacyUserMembership, Membership, Organization,
    Role, SelectionRequirement, Solution, TenantUser, Tender, User,
)
from tenant import create_tenant


# ----------------------------------------------------------------------
# fixtures（hermetic AIService：product_match capability 已配置）
# ----------------------------------------------------------------------

@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    routing = {
        "default_strategy": "balanced",
        "default_execution_mode": "internal_model",
        "capabilities": {
            "module_rewrite": {"primary": "svcprov/svc-model",
                               "required_capabilities": ["json_mode"], "degraded": "simulated"},
            "strategy_suggest": {"primary": "svcprov/svc-model",
                                 "required_capabilities": ["json_mode"], "degraded": "simulated"},
            "product_match": {"primary": "svcprov/svc-model",
                              "required_capabilities": ["json_mode"], "degraded": "simulated"},
        },
        "fallback_chain": ["svcprov/svc-model"],
    }
    providers = ProviderRegistry()
    models = ModelRegistry(providers)
    providers.register(make_provider(
        "svcprov", adapter=AdapterType.OPENAI_COMPAT,
        base_url="https://api.svc.example/v1",
        api_key_ref="env:TEST_AI_API_KEY", enabled=True,
        capabilities=("chat", "json_mode")))
    models.register(make_model(
        "svc-model", "svcprov", capabilities=("chat", "json_mode"), quality_tier="standard"))
    transport = FakeHttpTransport(response=TransportResponse(
        status_code=200, text='{"ok":true}', json_body=openai_body(content='{"ok":true}')))
    runtime = ProviderAdapterRuntime()
    runtime.register(AdapterType.OPENAI_COMPAT, OpenAICompatibleAdapter(transport, EnvSecretResolver()))
    svc = AIService(providers, models, routing, adapter_runtime=runtime,
                    secret_resolver=EnvSecretResolver())
    monkeypatch.setenv("TEST_AI_API_KEY", "sk-test")
    monkeypatch.setattr(ai_service_module, "_service", svc)
    with TestClient(app_main.app) as client:
        yield client, db, svc
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _setup_actor(env, perms=("tender.read", "tender.write")):
    client, db, _ = env
    auth = client.post("/api/auth/login", json={"username": "admin", "password": "123456"}).json()
    tenant = create_tenant(db, "cpf", "CPF")
    principal = TenantUser(tenant_id=tenant.id, username="cpf#u", name="U",
                           password_hash=hash_password("pw"), status="active")
    db.add(principal); db.commit(); db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(user_id=user.id, tenant_id=tenant.id,
                                tenant_user_id=principal.id, role_code="member"))
    role = Role(tenant_id=tenant.id, code="cpf-ops", name="CPF ops", is_system=False)
    db.add(role); db.commit(); db.refresh(role)
    for code in set(perms) | {"tender.read"}:
        rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code="cpf-org", name="CPF org")
    db.add(org); db.commit(); db.refresh(org)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role.code))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}"}
    return client, db, tenant, headers, principal


# ----------------------------------------------------------------------
# 造数辅助（经 domain service authority 入口；版本数据须在 CONFIRMED 前录入）
# ----------------------------------------------------------------------

def _mk_tender(db, tenant_id, code="C-1"):
    t = Tender(tenant_id=tenant_id, code=code, title=f"招标{code}",
               tenderer="招标人", bid_deadline="2030-01-01")
    db.add(t); db.commit(); db.refresh(t)
    return t


def _mk_canonical_product(db, tenant_id, *, name, brand, model, manufacturer):
    p = CanonicalProduct(tenant_id=tenant_id, name=name, brand=brand, model=model,
                         manufacturer=manufacturer, status="active",
                         created_by="seed", created_at="2026-01-01 00:00")
    db.add(p); db.commit(); db.refresh(p)
    return p


def _mk_selection_with_data(db, tenant_id, tender, *, confirmed=True, second_candidate=False,
                            product_name="节点服务器A", brand="华为",
                            model="2288H V6", manufacturer="华为"):
    """CONFIRMED（或未确认）选型版本 + 1 候选 + 1 HARD 需求 + 1 确定性匹配。"""
    sel = selection_service.ensure_selection(db, tenant_id, tender.id, created_by="human")
    v = selection_service.create_version(db, tenant_id, sel.id, created_by="human")
    p1 = _mk_canonical_product(db, tenant_id, name=product_name, brand=brand,
                               model=model, manufacturer=manufacturer)
    c1 = selection_service.add_candidate(db, tenant_id, v.id, p1.id, created_by="human")
    req = selection_service.add_requirement(
        db, tenant_id, v.id, normalized_requirement="内存容量不低于 16GB",
        required_value="16", unit="GB", operator=">=", enforcement="HARD",
        category="technical", provenance="analysis-item:1")
    m1 = selection_service.upsert_match(db, tenant_id, v.id, req.id, c1.id,
                                        actual_value="32", comparison_operator=">=", unit="GB")
    extra = {}
    if second_candidate:
        p2 = _mk_canonical_product(db, tenant_id, name="节点服务器B", brand="浪潮",
                                   model="NF5280", manufacturer="浪潮")
        c2 = selection_service.add_candidate(db, tenant_id, v.id, p2.id, created_by="human")
        m2 = selection_service.upsert_match(db, tenant_id, v.id, req.id, c2.id,
                                            actual_value="8", comparison_operator=">=", unit="GB")
        extra = {"c2": c2, "m2": m2}
    if confirmed:
        v.status = "CONFIRMED"
        db.commit(); db.refresh(v)
    return {"selection": sel, "version": v, "candidate": c1, "requirement": req,
            "match": m1, **extra}


def _manifest(db, tenant_id, refs):
    return ctx.build_context_manifest(db, tenant_id, "selection.match_assist",
                                      "PLATFORM_AI", refs)


# ----------------------------------------------------------------------
# 1 / 2 / 7 — 有效 CONFIRMED 选型：实际业务字段进提示词且与源数据一致
# ----------------------------------------------------------------------

class TestPayloadCarriesRealBusinessData:
    def test_confirmed_selection_manifest_has_payload(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        m = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})

        assert m["readiness"] == "READY"
        assert "payload" in m, "CONFIRMED 选型必须携带业务载荷"
        pl = m["payload"]
        assert pl["selection_version"]["id"] == fx["version"].id
        assert pl["selection_version"]["status"] == "CONFIRMED"
        assert len(pl["requirements"]) == 1
        assert len(pl["candidates"]) == 1
        assert len(pl["matches"]) == 1

    def test_payload_fields_match_source_data(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        m = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})
        pl = m["payload"]

        req, cand, match = pl["requirements"][0], pl["candidates"][0], pl["matches"][0]
        # 需求：与源数据一致
        assert req["id"] == fx["requirement"].id
        assert req["normalized_requirement"] == "内存容量不低于 16GB"
        assert req["required_value"] == fx["requirement"].required_value
        assert req["enforcement"] == "HARD"
        assert req["operator"] == ">="
        # 候选：与 canonical 产品快照一致
        assert cand["id"] == fx["candidate"].id
        assert cand["product_name"] == "节点服务器A"
        assert cand["brand"] == "华为"
        assert cand["model"] == "2288H V6"
        assert cand["canonical_product_id"] == fx["candidate"].canonical_product_id
        # 匹配：compliance_status 与库中确定性求值结果一致
        assert match["id"] == fx["match"].id
        assert match["compliance_status"] == fx["match"].compliance_status
        assert match["actual_value"] == fx["match"].actual_value
        assert match["requirement_id"] == fx["requirement"].id
        assert match["candidate_id"] == fx["candidate"].id

    def test_prompt_contains_actual_business_fields(self, env):
        """关键回归（修复目标）：提示词必须含实际业务数据，而非仅类别元数据。"""
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        m = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})

        prompt = _build_user_prompt(m, "生成匹配推荐")
        # 实际业务字段（上一轮缺失导致 INSUFFICIENT_CONTEXT 的数据）
        assert "内存容量不低于 16GB" in prompt          # 需求文本
        assert "节点服务器A" in prompt                   # 候选商品名
        assert "2288H V6" in prompt                      # 候选型号
        assert fx["match"].compliance_status in prompt   # 合规状态
        assert "32" in prompt                            # 实测值
        # 授权范围元数据仍在（向后兼容）
        assert "CONFIRMED_PRODUCT_SELECTION" in prompt
        assert "授权上下文范围" in prompt

    def test_manifest_and_prompt_payload_are_consistent(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        m = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})

        prompt = _build_user_prompt(m, "生成匹配推荐")
        embedded = prompt.split("已授权业务数据载荷", 1)[1].split("\n", 1)[1]
        assert json.loads(embedded) == m["payload"], "提示词载荷必须与 Manifest 一致"

    def test_candidate_ids_filter_narrows_payload(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True, second_candidate=True)
        vid = fx["version"].id
        m_all = _manifest(db, tenant.id, {"selection_version_id": vid})
        assert len(m_all["payload"]["candidates"]) == 2
        assert len(m_all["payload"]["matches"]) == 2

        m_one = _manifest(db, tenant.id,
                          {"selection_version_id": vid, "candidate_ids": [fx["candidate"].id]})
        assert [c["id"] for c in m_one["payload"]["candidates"]] == [fx["candidate"].id]
        assert [x["candidate_id"] for x in m_one["payload"]["matches"]] == [fx["candidate"].id]


# ----------------------------------------------------------------------
# 3 / 6 — 未确认版本：拒绝 / 不绕过 Readiness 门禁
# ----------------------------------------------------------------------

class TestUnconfirmedVersionFailsClosed:
    def test_draft_version_no_payload_and_blocked(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=False)  # DRAFT
        m = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})

        assert m["readiness"] == "BLOCKED"
        assert "payload" not in m, "未确认版本不得携带载荷"
        assert m["missing_required"], "必须记录缺失的正式输入"
        prompt = _build_user_prompt(m, "生成匹配推荐")
        assert "已授权业务数据载荷" not in prompt

    def test_superseded_target_not_formal(self, env):
        """目标版本被更新 CONFIRMED 取代后 → 不再是 current CONFIRMED。"""
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        v_old = fx["version"]
        # 直接造一个更新的 CONFIRMED 版本（模拟 supersede 后的 current）
        sel = fx["selection"]
        v_new = selection_service.create_version(db, tenant.id, sel.id, created_by="human")
        v_new.status = "CONFIRMED"
        db.commit(); db.refresh(v_new)

        m = _manifest(db, tenant.id, {"selection_version_id": v_old.id})
        assert m["readiness"] == "BLOCKED"
        assert "payload" not in m

    def test_launch_blocked_for_unconfirmed_version(self, env):
        client, db, tenant, headers, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=False)
        r = client.post(
            f"/api/business-ai/execute?tenant_id={tenant.id}", headers=headers,
            json={"task_type": "selection.match_assist", "execution_mode": "PLATFORM_AI",
                  "business_refs": {"selection_version_id": fx["version"].id},
                  "idempotency_key": "cpf-blocked-1"})
        assert r.status_code == 422, r.text   # Readiness=BLOCKED → DENY（fail closed）


# ----------------------------------------------------------------------
# 4 — 缺少必要载荷：诚实空集，不虚构
# ----------------------------------------------------------------------

class TestEmptyPayloadIsHonest:
    def test_confirmed_without_candidates_empty_payload(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        sel = selection_service.ensure_selection(db, tenant.id, t.id, created_by="human")
        v = selection_service.create_version(db, tenant.id, sel.id, created_by="human")
        v.status = "CONFIRMED"
        db.commit(); db.refresh(v)

        m = _manifest(db, tenant.id, {"selection_version_id": v.id})
        assert m["readiness"] == "READY"   # 正式输入（CONFIRMED 版本）存在
        pl = m["payload"]
        assert pl["candidates"] == [] and pl["requirements"] == [] and pl["matches"] == []
        prompt = _build_user_prompt(m, "生成匹配推荐")
        embedded = json.loads(prompt.split("已授权业务数据载荷", 1)[1].split("\n", 1)[1])
        assert embedded["candidates"] == []      # 不虚构任何商品/匹配

    def test_candidate_ids_narrowed_to_nothing_yields_empty(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        m = _manifest(db, tenant.id,
                      {"selection_version_id": fx["version"].id, "candidate_ids": [99999]})
        assert m["payload"]["candidates"] == []
        assert m["payload"]["matches"] == []

    def test_truncation_is_flagged_not_silent(self, env, monkeypatch):
        """超限截断必须显式标记（不得把部分数据冒充完整上下文）。"""
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        v = fx["version"]
        for i in range(2):  # 共 3 条需求；限额临时降到 2
            db.add(SelectionRequirement(tenant_id=tenant.id, selection_version_id=v.id,
                                        normalized_requirement=f"追加需求{i}",
                                        required_value="1", enforcement="HARD"))
        db.commit()
        monkeypatch.setattr(ctx, "_PAYLOAD_MAX_REQUIREMENTS", 2)
        m = _manifest(db, tenant.id, {"selection_version_id": v.id})
        assert len(m["payload"]["requirements"]) == 2
        assert m["payload"]["truncated"]["requirements"] is True
        assert m["payload"]["truncated"]["candidates"] is False
        assert m["payload"]["truncated"]["matches"] is False
        # 未超限时不得误标（恢复限额）
        monkeypatch.setattr(ctx, "_PAYLOAD_MAX_REQUIREMENTS", 50)
        m2 = _manifest(db, tenant.id, {"selection_version_id": v.id})
        assert len(m2["payload"]["requirements"]) == 3
        assert m2["payload"]["truncated"]["requirements"] is False


# ----------------------------------------------------------------------
# 5 — 跨租户隔离：非当前租户数据不进载荷
# ----------------------------------------------------------------------

class TestCrossTenantIsolation:
    def test_other_tenant_data_not_in_payload(self, env):
        _, db, tenant_a, _, _ = _setup_actor(env)
        t_a = _mk_tender(db, tenant_a.id, code="A-1")
        fx_a = _mk_selection_with_data(db, tenant_a.id, t_a, confirmed=True)

        # 另一租户的同构数据（可识别名称，用于证明零泄漏）
        tenant_b = create_tenant(db, "cpf-b", "CPF-B")
        t_b = _mk_tender(db, tenant_b.id, code="B-1")
        _mk_selection_with_data(db, tenant_b.id, t_b, confirmed=True,
                                product_name="他租户秘密商品X", brand="秘密",
                                model="SECRET-1", manufacturer="秘密")

        m = _manifest(db, tenant_a.id, {"selection_version_id": fx_a["version"].id})
        pl = m["payload"]
        # 仅含本租户候选（id 与名称双重校验）
        assert [c["id"] for c in pl["candidates"]] == [fx_a["candidate"].id]
        assert [c["product_name"] for c in pl["candidates"]] == ["节点服务器A"]
        assert "tenant_id" not in pl["candidates"][0]
        blob = json.dumps(pl, ensure_ascii=False)
        assert "他租户秘密商品X" not in blob
        assert "SECRET-1" not in blob
        prompt = _build_user_prompt(m, "生成匹配推荐")
        assert "他租户秘密商品X" not in prompt
        assert "SECRET-1" not in prompt


# ----------------------------------------------------------------------
# 7 — digest 覆盖载荷（TOCTOU）
# ----------------------------------------------------------------------

class TestDigestCoversPayload:
    def test_same_data_same_digest(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        d1 = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})["manifest_digest"]
        d2 = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})["manifest_digest"]
        assert d1 == d2

    def test_data_change_changes_digest(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        vid = fx["version"].id
        d1 = _manifest(db, tenant.id, {"selection_version_id": vid})["manifest_digest"]
        # 模拟 preview→execute 之间业务数据变化（测试内直改 ORM，非生产库）
        fx["match"].compliance_status = "PARTIAL"
        fx["match"].deviation = "复核后调整为部分合规"
        db.commit()
        d2 = _manifest(db, tenant.id, {"selection_version_id": vid})["manifest_digest"]
        assert d1 != d2, "载荷变化必须反映到 digest（TOCTOU fail closed）"


# ----------------------------------------------------------------------
# 载荷最小化：不含敏感/无关字段
# ----------------------------------------------------------------------

class TestPayloadMinimality:
    def test_payload_has_no_sensitive_or_identity_fields(self, env):
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)
        pl = _manifest(db, tenant.id, {"selection_version_id": fx["version"].id})["payload"]

        for c in pl["candidates"]:
            assert "created_by" not in c
        for r in pl["requirements"]:
            assert "tenant_id" not in r
        blob = json.dumps(pl, ensure_ascii=False).lower()
        for bad in ("api_key", "secret", "password", "token", "sk-"):
            assert bad not in blob

    def test_non_selection_task_manifest_shape_unchanged(self, env):
        """回归护栏：其他 task type 的 manifest 不带 payload 键。"""
        _, db, tenant, _, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        sol = Solution(tenant_id=tenant.id, tender_id=t.id, name="S", current_version=1)
        db.add(sol); db.commit(); db.refresh(sol)
        m = ctx.build_context_manifest(db, tenant.id, "solution.generate_section",
                                       "PLATFORM_AI", {"tender_id": t.id, "solution_id": sol.id})
        assert "payload" not in m
        assert m["readiness"] == "READY"


# ----------------------------------------------------------------------
# 8 — launcher 端到端（离线）：载荷经 svc.generate 的 user_prompt 下发
# ----------------------------------------------------------------------

class TestLauncherPromptReceivesPayload:
    def test_execute_passes_payload_to_generate(self, env, monkeypatch):
        client, db, svc = env
        _, _, tenant, headers, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=True)

        captured = {}
        orig_generate = svc.generate

        def spy(capability, **kwargs):
            captured["capability"] = capability
            captured.update(kwargs)
            return orig_generate(capability, **kwargs)

        monkeypatch.setattr(svc, "generate", spy)
        r = client.post(
            f"/api/business-ai/execute?tenant_id={tenant.id}", headers=headers,
            json={"task_type": "selection.match_assist", "execution_mode": "PLATFORM_AI",
                  "business_refs": {"selection_version_id": fx["version"].id},
                  "instruction": "请生成匹配推荐结论",
                  "idempotency_key": "cpf-exec-1"})
        assert r.status_code == 200, r.text

        # 真实（hermetic）执行链路被调用，且 user_prompt 携带实际业务数据
        assert captured["capability"] == "product_match"
        up = captured["user_prompt"]
        assert "内存容量不低于 16GB" in up
        assert "节点服务器A" in up
        assert fx["match"].compliance_status in up
        assert "已授权业务数据载荷" in up
        # system prompt 仍为服务端受控（不含载荷/密钥）
        assert "2288H V6" not in captured["system_prompt"]

        # AIJob 生命周期不回归：awaiting_review + 结果落库
        job = db.query(AIJob).order_by(AIJob.id.desc()).first()
        assert job.job_type == "selection.match_assist"
        assert job.capability == "product_match"
        assert job.status == "awaiting_review"
        assert job.result_json

    def test_execute_blocked_when_context_blocked(self, env, monkeypatch):
        client, db, svc = env
        _, _, tenant, headers, _ = _setup_actor(env)
        t = _mk_tender(db, tenant.id)
        fx = _mk_selection_with_data(db, tenant.id, t, confirmed=False)  # DRAFT

        called = {"n": 0}

        def spy(capability, **kwargs):
            called["n"] += 1
            raise AssertionError("BLOCKED 上下文不得触发生成调用")

        monkeypatch.setattr(svc, "generate", spy)
        r = client.post(
            f"/api/business-ai/execute?tenant_id={tenant.id}", headers=headers,
            json={"task_type": "selection.match_assist", "execution_mode": "PLATFORM_AI",
                  "business_refs": {"selection_version_id": fx["version"].id},
                  "idempotency_key": "cpf-exec-2"})
        assert r.status_code == 422
        assert called["n"] == 0
