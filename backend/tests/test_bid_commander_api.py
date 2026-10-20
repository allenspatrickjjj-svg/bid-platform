"""006C-R — Bid Commander dedicated project-scoped API tests.

覆盖：
- 公开 API 计数 = 3（恰好），无第四端点、无 /commands/{id}/execute 通用执行端点。
- 服务端认证 Fail Closed（401）；跨租户 DENY/404 不泄露；独立强制 RBAC/租户/项目作用域。
- Situation 全 12 维度 DEGRADED(source-not-wired)（不伪造 ready）。
- Actions = Attention(12) + Next-Action(13 冻结命令) 完整、来源可溯。
- **抽象层分离（006C-R-C1 核心）**：
  Commander 命令 ID（advisory.reanalyze.v1 = CMD-04）≠ Business AI 任务类型。
  服务端受控映射 advisory.reanalyze.v1 → 既有 analysis.suggest；
  Commander 绝不新建第 9 个 Business AI 任务类型（内置任务恒为 8）。
- 客户端不得指定服务端权威字段（task_type / business_refs / requested_by /
  tenant / actor / formal_target / provider / model / context_builder）→ 422。

§13 追踪：A/B/C/D/E/F/G/H/I/J/K/L/M/N/O/P/Q 见各测试 docstring。

不破坏既有 test_bid_commander.py（纯应用层，本文件仅测 HTTP 暴露层）。
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import ai_task_registry as registry
import main as app_main
import rbac as rbac_service
import seed as seed_mod
from auth import hash_password
from database import Base, get_db
from models import (
    ExternalDispatch,
    ExternalExecutionAttempt,
    LegacyUserMembership,
    Membership,
    Organization,
    Project,
    Role,
    ScoreCard,
    Tender,
    TenderAnalysis,
    TenderAnalysisVersion,
    TenderStrategy,
    TenantUser,
    User,
    BizProject,
)
from tenant import create_tenant

COMMANDER_PREFIX = "/api/projects/{project_id}/bid-commander"

# 命令层：Commander 命令 ID（CMD-04，006B 冻结 13 命令之一）
COMMANDER_ADVISORY_COMMAND = "advisory.reanalyze.v1"
# 能力层：既有 Business AI 任务类型（既有 8 个内置之一，服务端映射目标）
EXPECTED_BUSINESS_TASK = "analysis.suggest"

_EXPECTED_13_COMMANDS = {
    "commander.situation.inspect.v1",
    "commander.attention.list.v1",
    "commander.next-actions.plan.v1",
    "advisory.reanalyze.v1",
    "advisory.human-review.request.v1",
    "inquiry.candidate.materialize.request.v1",
    "automated-bid.observe.v1",
    "automated-bid.retry.request.v1",
    "workflow.observe.v1",
    "reminder.create.request.v1",
    "external-execution.prepare.v1",
    "proposal.external-result-apply.request.v1",
    "commercial.external-result-apply.request.v1",
}

_ROUTER_SRC_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "routers", "bid_commander.py",
)


def _collect_paths(routes):
    """递归收集全部 APIRoute 路径（兼容 _IncludedRouter / original_router 嵌套）。"""
    out = []
    for r in routes:
        if type(r).__name__ == "APIRoute":
            out.append(r.path)
        elif hasattr(r, "original_router"):
            out.extend(_collect_paths(r.original_router.routes))
        elif hasattr(r, "routes"):
            out.extend(_collect_paths(r.routes))
    return out


# ----------------------------------------------------------------------
# 环境 + actor
# ----------------------------------------------------------------------

# 环境变量隔离：普通单元/集成测试绝不访问真实外部 Provider。
# 开发机可能配置了真实 DEEPSEEK_API_KEY / STARSEA_API_KEY / ARK_API_KEY 等，
# 若不显式清除，AI router 会解析出真实 Provider 并发起公网调用，
# 把「capability 未配置 → 422」的诚实拒绝语义错误地变成 401/502。
# 这里由 fixture 明确构造「未配置」状态（只改测试进程 env，不动生产错误语义）。
PROVIDER_ENV_KEYS = (
    "DEEPSEEK_API_KEY",
    "STARSEA_API_KEY",
    "ARK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DOUBAO_API_KEY",
    "MOONSHOT_API_KEY",
    "KIMI_API_KEY",
    "GLM_API_KEY",
    "ZHIPU_API_KEY",
    "QWEN_API_KEY",
    "DASHSCOPE_API_KEY",
    "MINIMAX_API_KEY",
    "BAIDU_API_KEY",
    "AZURE_OPENAI_API_KEY",
)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    # 清除所有真实 Provider 凭据：测试意图是「Provider 未配置」，
    # 必须由 fixture 显式构造该状态，杜绝开发机真实密钥泄漏进测试。
    for key in PROVIDER_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(seed_mod, "SessionLocal", Session)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as client:
        yield client, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    engine.dispose()


def _setup_actor(env, perms=("project.read", "analysis.read", "tender.read")):
    """构造已认证 + 已绑定 Identity Bridge + 已授权的人类主体（复用现有租户）。"""
    client, db = env
    auth = client.post("/api/auth/login", json={"username": "admin", "password": "123456"}).json()
    tenant = create_tenant(db, "bc1", "BC1")
    principal = TenantUser(
        tenant_id=tenant.id, username="bc1#u", name="U",
        password_hash=hash_password("pw"), status="active",
    )
    db.add(principal)
    db.commit()
    db.refresh(principal)
    user = db.query(User).filter_by(username="admin").first()
    db.add(LegacyUserMembership(
        user_id=user.id, tenant_id=tenant.id,
        tenant_user_id=principal.id, role_code="member",
    ))
    role = Role(tenant_id=tenant.id, code="bc1-ops", name="BC1 ops", is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code in set(perms):
        rbac_service.assign_permission_to_role(db, role.id, code)
    org = Organization(tenant_id=tenant.id, code="bc1-org", name="BC1 org")
    db.add(org)
    db.commit()
    db.refresh(org)
    db.add(Membership(
        tenant_id=tenant.id, organization_id=org.id,
        user_id=principal.id, role_code=role.code,
    ))
    db.commit()
    headers = {"Authorization": f"Bearer {auth['token']}", "X-Tenant-ID": str(tenant.id)}
    return client, db, tenant, headers, principal, user


def _make_project(db, tenant_id, name="P1"):
    # canonical 权威收敛（§6）：Commander G-1 以 BizProject / biz_projects 为唯一项目权威。
    p = BizProject(tenant_id=tenant_id, name=name, status="active",
                   code=f"P-{tenant_id}-{name}")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _make_tender(db, tenant_id, project_id=None, code="T-1"):
    """招标必须挂到项目（biz_project_id），供服务端推导权威 tender。"""
    t = Tender(
        tenant_id=tenant_id, biz_project_id=project_id,
        code=code, title=f"招标{code}", bid_deadline="2030-01-01",
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _make_confirmed_analysis(db, tenant_id, tender_id):
    ana = TenderAnalysis(tenant_id=tenant_id, tender_id=tender_id)
    db.add(ana)
    db.commit()
    db.refresh(ana)
    v = TenderAnalysisVersion(
        tenant_id=tenant_id, tender_analysis_id=ana.id, version_no=1,
        status="CONFIRMED", created_by="human", created_at="2026-01-01T00:00:00",
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _setup_advisable(env, perms=("project.read", "analysis.read", "tender.read")):
    """建 项目 + 挂项目招标 + CONFIRMED 分析，返回 (client, db, tenant, headers, p, t)。"""
    client, db, tenant, headers, principal, user = _setup_actor(env, perms=perms)
    p = _make_project(db, tenant.id)
    t = _make_tender(db, tenant.id, project_id=p.id)
    _make_confirmed_analysis(db, tenant.id, t.id)
    return client, db, tenant, headers, p, t


# ----------------------------------------------------------------------
# 公开 API 计数 = 3（恰好）
# ----------------------------------------------------------------------

def test_exactly_three_commander_endpoints(env):
    client, db = env
    paths = {
        p
        for p in _collect_paths(app_main.app.routes)
        if p.startswith("/api/projects/") and "bid-commander" in p
    }
    normalized = {p.replace("{project_id}", "X") for p in paths}
    assert normalized == {
        "/api/projects/X/bid-commander/situation",
        "/api/projects/X/bid-commander/actions",
        "/api/projects/X/bid-commander/advisory-runs",
    }, normalized
    assert len(normalized) == 3


def test_no_generic_command_execute_endpoint(env):
    client, db = env
    for p in _collect_paths(app_main.app.routes):
        assert "commands" not in p or "execute" not in p, f"禁止通用命令执行端点: {p}"


# ----------------------------------------------------------------------
# 服务端认证 Fail Closed（401）
# ----------------------------------------------------------------------

def test_situation_requires_auth(env):
    client, db = env
    assert client.get(COMMANDER_PREFIX.format(project_id=1) + "/situation").status_code == 401


def test_actions_requires_auth(env):
    client, db = env
    assert client.get(COMMANDER_PREFIX.format(project_id=1) + "/actions").status_code == 401


def test_advisory_requires_auth(env):
    client, db = env
    r = client.post(COMMANDER_PREFIX.format(project_id=1) + "/advisory-runs", json={})
    assert r.status_code == 401


# ----------------------------------------------------------------------
# 跨租户 DENY / 404 不泄露
# ----------------------------------------------------------------------

def test_cross_tenant_project_404(env):
    client, db, tenant_a, headers, principal, user = _setup_actor(env)
    tenant_b = create_tenant(db, "bc2", "BC2")
    p_b = _make_project(db, tenant_b.id, "P-B")
    r = client.get(
        COMMANDER_PREFIX.format(project_id=p_b.id) + "/situation", headers=headers
    )
    assert r.status_code == 404  # 不泄露存在性


# ----------------------------------------------------------------------
# 独立强制 RBAC（缺权限 → 403）
# ----------------------------------------------------------------------

def test_situation_requires_project_read(env):
    client, db, tenant, headers, principal, user = _setup_actor(env, perms=("analysis.read",))
    p = _make_project(db, tenant.id)
    r = client.get(COMMANDER_PREFIX.format(project_id=p.id) + "/situation", headers=headers)
    assert r.status_code == 403


# ----------------------------------------------------------------------
# Situation 12 维度：已接线 canonical 权威 / 未接线诚实降级（绝不伪造 ready）
# ----------------------------------------------------------------------

# 006C-R 后：canonical 尚无持久化的维度（保持 DEGRADED 并给出可解释原因）
_NOT_WIRED_DIMENSIONS = {
    "workflow": "no-canonical-workflow-persistence",
    "milestones": "no-canonical-milestone-model",
    "results_readiness": "no-canonical-result-projection-for-project",
}
# 依赖「项目 → 招标」链路的维度
_TENDER_LINKED_DIMENSIONS = {
    "tender_analysis", "scoring", "strategy", "selection",
    "pricing", "bid_assembly", "deadlines",
}


def test_situation_dimensions_wired_to_canonical(env):
    """无招标的项目：项目/AI 维度 AVAILABLE，链路维度 EMPTY，未接线维度 DEGRADED。"""
    client, db, tenant, headers, principal, user = _setup_actor(env)
    p = _make_project(db, tenant.id)
    r = client.get(COMMANDER_PREFIX.format(project_id=p.id) + "/situation", headers=headers)
    assert r.status_code == 200, r.text
    dims = r.json()["dimensions"]
    assert len(dims) == 12, list(dims.keys())

    # 项目本体来自 canonical BizProject
    assert dims["project"]["availability"] == "available", dims["project"]
    assert dims["project"]["payload"]["id"] == p.id
    # AI 执行按租户聚合，payload 显式标注 scope=tenant（不伪装成项目级）
    assert dims["ai_external_execution"]["availability"] == "available"
    assert dims["ai_external_execution"]["payload"]["scope"] == "tenant"

    # 未接线的维度必须仍然降级，且给出可解释原因（绝不伪造 available）
    for name, reason in _NOT_WIRED_DIMENSIONS.items():
        assert dims[name]["availability"] == "degraded", (name, dims[name])
        assert dims[name]["reason"] == reason, (name, dims[name])

    # 尚未关联招标 → EMPTY（是「未录入」而非「故障」），payload 不得伪造数据
    for name in _TENDER_LINKED_DIMENSIONS:
        assert dims[name]["availability"] == "empty", (name, dims[name])
        assert dims[name]["reason"] == "project-not-linked-to-tender", (name, dims[name])


def test_situation_tender_linked_dimensions_become_available(env):
    """挂上招标 + 评分 + 策略后，对应维度必须转为 AVAILABLE 且带真实计数。"""
    client, db, tenant, headers, principal, user = _setup_actor(env)
    p = _make_project(db, tenant.id)
    t = _make_tender(db, tenant.id, project_id=p.id)
    db.add(ScoreCard(tenant_id=tenant.id, tender_id=t.id, name="SC-1", status="draft"))
    db.add(TenderStrategy(tenant_id=tenant.id, tender_id=t.id, name="TS-1", status="approved"))
    db.commit()

    r = client.get(COMMANDER_PREFIX.format(project_id=p.id) + "/situation", headers=headers)
    assert r.status_code == 200, r.text
    dims = r.json()["dimensions"]

    assert dims["tender_analysis"]["availability"] == "available", dims["tender_analysis"]
    assert dims["tender_analysis"]["payload"]["count"] == 1
    assert dims["scoring"]["availability"] == "available"
    assert dims["scoring"]["payload"]["count"] == 1
    assert dims["strategy"]["availability"] == "available"
    assert dims["strategy"]["payload"]["approved_count"] == 1


# ----------------------------------------------------------------------
# Actions = Attention(12) + Next-Action(13 冻结命令)
# ----------------------------------------------------------------------

def test_actions_attention_and_next_actions(env):
    client, db, tenant, headers, principal, user = _setup_actor(env)
    p = _make_project(db, tenant.id)
    r = client.get(COMMANDER_PREFIX.format(project_id=p.id) + "/actions", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    dims = body["situation"]["dimensions"]
    # Attention 由 Situation 派生：每个「非 AVAILABLE」维度恰好一条（保留来源证据）
    non_available = {n for n, s in dims.items() if s["availability"] != "available"}
    assert {a["source"] for a in body["attention"]} == non_available
    assert len(body["attention"]) == len(non_available)
    na_ids = {a["command_id"] for a in body["next_actions"]}
    assert na_ids == _EXPECTED_13_COMMANDS, na_ids
    assert len(body["next_actions"]) == 13
    # CMD-04 仍是 Commander 命令 advisory.reanalyze.v1（未被重命名为 analysis.suggest）
    adv = next(
        a for a in body["next_actions"]
        if a["command_id"] == COMMANDER_ADVISORY_COMMAND
    )
    assert adv["human_gate"] == "ai_advisory"
    assert adv["result_authority"] == "business_ai (advisory)"


# ----------------------------------------------------------------------
# C + D：Business AI 内置任务恒为 8，advisory.reanalyze.v1 不是任务类型
# ----------------------------------------------------------------------

def test_business_ai_registry_has_exactly_8_builtin(env):
    """C：Business AI 内置任务类型恒为 8（Commander 不得新增第 9 个）。"""
    ts = {t.task_type for t in registry.list_task_types()}
    assert len(ts) == 8, sorted(ts)


def test_commander_command_is_not_a_business_ai_task_type(env):
    """D：advisory.reanalyze.v1 是 Commander 命令 ID，未注册为 Business AI 任务类型。"""
    ts = {t.task_type for t in registry.list_task_types()}
    assert COMMANDER_ADVISORY_COMMAND not in ts       # 命令 ≠ 任务类型
    assert EXPECTED_BUSINESS_TASK in ts               # 映射目标是既有任务
    # 注册表不含任何 commander.* 任务类型
    assert not any(t.startswith("commander.") for t in ts), sorted(ts)


# ----------------------------------------------------------------------
# A + B + L + P + Q：服务端映射 + 委派既有 ExternalDispatch 权威
# ----------------------------------------------------------------------

def test_advisory_maps_command_to_existing_task_and_dispatches(env):
    """A/B/L/P/Q：请求 Commander 命令 → 服务端映射 analysis.suggest → 既有权威。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"command_id": COMMANDER_ADVISORY_COMMAND, "execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # A：Commander 命令 = advisory.reanalyze.v1
    assert body["command_id"] == COMMANDER_ADVISORY_COMMAND
    # B：服务端映射 = 既有 analysis.suggest（非第 9 个任务类型）
    assert body["business_task_type"] == EXPECTED_BUSINESS_TASK
    # 权威 tender 由服务端从项目状态推导（不信任客户端）
    assert body["tender_id"] == t.id
    # L：WORKBUDDY 复用既有 ExternalDispatch 权威（非第二套）
    assert body["mode"] == "WORKBUDDY"
    assert body["execution_id"].startswith("external:")
    assert body["created_attempt_id"] is not None
    disp = db.query(ExternalDispatch).filter_by(tenant_id=tenant.id).all()
    att = db.query(ExternalExecutionAttempt).filter_by(tenant_id=tenant.id).all()
    assert len(disp) == 1 and len(att) == 1
    # P：无 Human Accept 绕过；Q：无自动知识沉淀（request-only）
    assert body["human_gate"] == "ai_advisory"
    assert body["side_effect"] == "request-only"
    assert body["result_authority"] == "business_ai (advisory)"


def test_advisory_defaults_to_commander_command(env):
    """A：不显式传 command_id 时，本端点即 CMD-04（advisory.reanalyze.v1）。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["command_id"] == COMMANDER_ADVISORY_COMMAND
    assert r.json()["business_task_type"] == EXPECTED_BUSINESS_TASK


# ----------------------------------------------------------------------
# E + F：客户端不得提交 / 替换 task_type
# ----------------------------------------------------------------------

@pytest.mark.parametrize("task_type", [
    "solution.generate_section",   # E：任意任务类型
    "analysis.suggest",            # F：不得替换/指定映射结果本身
    COMMANDER_ADVISORY_COMMAND,    # F：命令 ID 也不得当 task_type 提交
])
def test_advisory_rejects_client_task_type(env, task_type):
    """E/F：task_type 属服务端权威，客户端提交一律 422 fail closed。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"task_type": task_type, "execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 422, r.text


# ----------------------------------------------------------------------
# G + H + I：客户端不得指定 tenant / actor / formal target 等服务端权威字段
# ----------------------------------------------------------------------

@pytest.mark.parametrize("forbidden_key", [
    "tenant_id",        # G：租户由项目作用域决定
    "actor",            # H：actor 由服务端身份决定
    "requested_by",     # H：actor 由服务端身份决定
    "formal_target",    # I：正式落库目标不由客户端决定
    "business_refs",    # 权威输入由服务端推导
    "provider",         # 不得指定 provider
    "model",            # 不得指定 model
    "context_builder",  # context 由既有 builder 决定
])
def test_advisory_rejects_client_authority_fields(env, forbidden_key):
    """G/H/I：客户端提交服务端权威字段 → 422 fail closed（不静默忽略、不采信）。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY", forbidden_key: "attacker-value"},
    )
    assert r.status_code == 422, r.text
    assert forbidden_key in r.text


# ----------------------------------------------------------------------
# J：不支持的 Commander 命令 fail closed
# ----------------------------------------------------------------------

def test_advisory_rejects_unsupported_commander_command(env):
    """J：非 CMD-04 的 Commander 命令一律 fail closed 422。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"command_id": "commander.situation.inspect.v1", "execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 422, r.text
    assert COMMANDER_ADVISORY_COMMAND in r.text


def test_advisory_rejects_missing_execution_mode(env):
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"command_id": COMMANDER_ADVISORY_COMMAND},
    )
    assert r.status_code == 422


# ----------------------------------------------------------------------
# K：PLATFORM_AI 经既有受治理权威（capability 未配置 → 诚实拒绝，绝不伪造 ExternalDispatch）
# ----------------------------------------------------------------------

def test_advisory_platform_ai_delegates_and_honestly_unavailable(env):
    """K：委派既有 Business AI 权威；PLATFORM_AI 不创建 ExternalDispatch。"""
    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "PLATFORM_AI"},
    )
    # analysis.suggest 的 PLATFORM_AI capability 未配置 → 既有权威诚实拒绝（不伪造）
    assert r.status_code == 422, r.text
    # PLATFORM_AI ≠ fake ExternalDispatch：绝不创建 ExternalDispatch
    assert db.query(ExternalDispatch).filter_by(tenant_id=tenant.id).count() == 0


def test_no_real_network_even_with_provider_keys_present(env, monkeypatch):
    """防护测试：证明 socket 防护可拦截注入凭据导致的真实公网调用。

    设计：在 env fixture（已清除 key）基础上重新注入伪 key，并拦截
    socket 层连接。若 AI router 错误地尝试真实公网调用，socket 防护
    会立即中断（AssertionError），使该调用失败而非静默成功 ——
    这正是「注入凭据会触发真实网络，必须靠 fixture 隔离」的直接证据。
    响应必须体现「执行失败」（502/500/422），且绝不返回伪造成功 200；
    同时绝不在没有 socket 防护时产生真实 ExternalDispatch。
    """
    import socket

    # 注入伪凭据（格式合法但绝不指向真实账户）
    for key in PROVIDER_ENV_KEYS:
        monkeypatch.setenv(key, "test-fake-key-not-real-0000")

    # 拦截一切出站 TCP 连接：真实网络访问会被立即中断
    network_attempted = []

    def _guarded_connect(self, address):  # noqa: ANN001
        host = address[0] if isinstance(address, tuple) else address
        network_attempted.append(host)
        raise AssertionError(
            f"测试禁止真实网络调用，但检测到对 {host!r} 的 TCP 连接尝试")

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)

    client, db, tenant, headers, p, t = _setup_advisable(env)
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "PLATFORM_AI"},
    )
    # 注入了凭据时若代码尝试真实网络，socket 防护会拦截并记录 ——
    # 证明：(a) 无 fixture 隔离时确实会发起外部调用；(b) 防护能有效拦截。
    # 注：经代理时连接目标是代理地址（如 127.0.0.1），而非 Provider 域名，
    # 因此断言「发生了非本进程服务的出站连接」即可证明真实外部调用被触发。
    assert network_attempted, (
        "注入凭据后应检测到真实网络连接尝试（否则说明 Provider 未被解析，"
        "与 env fixture 的隔离前提矛盾）")
    # 网络被拦截 → 执行失败（不伪造 200 成功），且绝不创建 ExternalDispatch
    assert r.status_code != 200, r.text
    assert db.query(ExternalDispatch).filter_by(tenant_id=tenant.id).count() == 0


# ----------------------------------------------------------------------
# M：报告真实能力 —— analysis.suggest 对 WORKBUDDY 的既有支持情况
# ----------------------------------------------------------------------

def test_analysis_suggest_workbuddy_capability_is_existing_and_supported(env):
    """M：analysis.suggest 在既有注册表中已声明支持 WORKBUDDY（非 Commander 新增）。"""
    tt = registry.get_task_type(EXPECTED_BUSINESS_TASK)
    assert "WORKBUDDY" in tt.allowed_execution_modes
    # 既有注册表仍只有 8 个内置任务类型（该支持来自既有注册，非新任务类型）
    assert len({t.task_type for t in registry.list_task_types()}) == 8


# ----------------------------------------------------------------------
# 语义前置条件：无权威 tender → fail closed（不推导、不伪造分析上下文）
# ----------------------------------------------------------------------

def test_advisory_no_authoritative_tender_fail_closed(env):
    """§8：项目下无招标 → 权威输入缺失，404 fail closed。"""
    client, db, tenant, headers, principal, user = _setup_actor(env)
    p = _make_project(db, tenant.id)  # 无 tender
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 404, r.text


def test_advisory_ignores_tender_of_other_tenant(env):
    """§8：不信任客户端 tender 归属；他租户招标挂在本项目也不可达。"""
    client, db, tenant_a, headers, principal, user = _setup_actor(env)
    tenant_b = create_tenant(db, "bc3", "BC3")
    p_a = _make_project(db, tenant_a.id)
    # 他租户招标（即便 biz_project_id 指向本项目，租户不匹配 → 服务端推导取不到）
    _make_tender(db, tenant_b.id, project_id=p_a.id, code="T-OTHER")
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p_a.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 404


# ----------------------------------------------------------------------
# 独立强制 RBAC：advisory 缺 analysis.read → 403
# ----------------------------------------------------------------------

def test_advisory_requires_analysis_read(env):
    client, db, tenant, headers, p, t = _setup_advisable(env, perms=("project.read",))
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 403


def test_advisory_requires_mapped_task_permission(env):
    """Commander 不得成为绕过既有能力权限的后门：缺 analysis.suggest 的 tender.read → 403。"""
    client, db, tenant, headers, p, t = _setup_advisable(
        env, perms=("project.read", "analysis.read")
    )
    r = client.post(
        COMMANDER_PREFIX.format(project_id=p.id) + "/advisory-runs",
        headers=headers,
        json={"execution_mode": "WORKBUDDY"},
    )
    assert r.status_code == 403


# ----------------------------------------------------------------------
# N + O：Commander 源码不直接调 Provider / WorkBuddy
# ----------------------------------------------------------------------

def test_commander_source_has_no_direct_provider_or_workbuddy_call():
    """N/O：Commander 只委托既有 launcher，不直接调 Provider/WorkBuddy、不建第二权威。"""
    with open(_ROUTER_SRC_PATH, encoding="utf-8") as f:
        src = f.read()
    for bad in (
        "AIService(",           # 不直接调平台 AI 服务
        "ExternalDispatch(",    # 不自建 ExternalDispatch 权威
        "create_dispatch(",
        "build_allowed_context(",
        "requests.",
        "httpx.",
        "mcp_client",
    ):
        assert bad not in src, f"Commander 不得直接调用/创建: {bad}"
    # 必须委托既有 business_ai_launcher
    assert "launcher.launch_business_ai(" in src
