"""Wave2 C-5.3 — MCP Tool Composition HTTP 契约测试（D-11 裁决落地）。

锁定 routers/mcp.py composition 端点 + CompositionExecutor 的契约：

1. 执行（POST /compositions/execute）：两步 $ref 结果传递 roundtrip /
   单步退化 / 空步骤 400 / 重复工具 400 / 未知工具 404 / 静态参数预校验
   400（类型错配 + 未知属性，零执行）/ required 松弛（缺失 required 由
   executor 在 ref 解析后权威校验 → 步骤失败而非预校验 400）；
2. 顺序契约：步骤顺序须为声明依赖图的线性扩展（违则 409 零执行；
   依赖在前则放行）；
3. 失败中止：首步 $ref 不可解析 → 中止且后续步骤零执行；中段 $ref
   不可解析 → 已执行步骤落库、失败步无行；DB 已登记但无 executable
   定义的工具 → 400 零执行（fail closed，不泄露 500）；per-tool 权限
   缺失 → 步骤失败中止（executor 内门禁不变）；依赖被禁用 → 步骤失败
   并落库 ToolDependencyError（C-5.2 门禁链在 composition 内保留）；
4. 幂等重放：全缓存重放零新行（result 坐标不回放）；已有失败步骤的
   composition 重放只返回缓存失败摘要（终态不复活）；execution_id
   复用形态不同 → 409；中断态重放返回缓存部分结局（不补跑）；
5. 回放（GET /compositions/{id}）：步骤坐标 roundtrip（不返回
   result body）；未知/跨租户 → 404（不泄露存在性）；
6. 租户隔离：跨租户步骤工具 404；RBAC：composition 端点 mcp.read
   门禁（缺权 403，per-tool 权限在 executor 内强制执行）。

夹具范式与 tests/test_mcp_tool_dependency_contract.py 一致：内存 SQLite
+ StaticPool + monkeypatch seed.SessionLocal，绝不触碰真实库。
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
from auth import hash_password
from database import Base, get_db
from governance_helpers import auth, bootstrap_platform_admin, create_tenant, login
from models import (
    LegacyUserMembership,
    Membership,
    Organization,
    Role,
    TenantUser,
    User,
)
from mcp_runtime import ToolRegistry
from mcp_runtime.models import MCPExecution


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


# --------------------------------------------------------------------------- #
# 测试装置（镜像 test_mcp_tool_dependency_contract.py：显式绑定 + 租户自定义角色授权）
# --------------------------------------------------------------------------- #

def _make_user(db, username: str, tenant_ids: list[int]) -> User:
    """建用户并同批落 membership（避开 before_flush 守卫抢 id）。"""
    user = User(username=username, name=username, role="member",
                title="契约测试", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


def _get_or_create_org(db, tenant_id: int) -> Organization:
    org = (db.query(Organization)
           .filter(Organization.tenant_id == tenant_id)
           .first())
    if org is None:
        org = Organization(tenant_id=tenant_id, code=f"org-{tenant_id}",
                           name=f"组织{tenant_id}")
        db.add(org)
        db.flush()
    return org


def _bind_principal(db, user: User, tenant_id: int, *,
                    permissions: list[str]) -> TenantUser:
    """显式绑定身份桥 + 经租户自定义角色授予权限（测试装置，禁按名/数字猜）。"""
    rbac_service.ensure_system_rbac(db)
    org = _get_or_create_org(db, tenant_id)
    role_code = f"comp-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="编排契约测试")
        db.add(tu)
        db.flush()

    m = (db.query(LegacyUserMembership)
         .filter(LegacyUserMembership.user_id == user.id,
                 LegacyUserMembership.tenant_id == tenant_id)
         .first())
    assert m is not None
    m.tenant_user_id = tu.id
    m.bridge_bound_at = "2026-01-01 00:00"
    m.bridge_bound_by = user.id

    role = (db.query(Role)
            .filter(Role.is_system.is_(False),
                    Role.tenant_id == tenant_id,
                    Role.code == role_code)
            .first())
    if role is None:
        role = rbac_service.create_role(db, tenant_id, role_code, "编排契约角色")
    for code in permissions:
        try:
            rbac_service.assign_permission_to_role(db, role.id, code)
        except rbac_service.RbacError:
            pass  # 权限已存在，幂等跳过

    mem = (db.query(Membership)
           .filter(Membership.tenant_id == tenant_id,
                   Membership.user_id == tu.id)
           .first())
    if mem is None:
        db.add(Membership(tenant_id=tenant_id, organization_id=org.id,
                          user_id=tu.id, role_code=role_code))
    else:
        mem.role_code = role_code
    db.commit()
    return tu


# 预定义工具的真实参数 schema（executor 参数校验用的是预定义定义，
# DB 行参数仅镜像登记；此处与 mcp_runtime/tools.py 保持一致）。
_TOOL_SCHEMAS = {
    "get_task_package": {
        "type": "object",
        "properties": {"task_id": {"type": "string", "description": "任务包ID"}},
        "required": ["task_id"],
        "additionalProperties": False,
    },
    "get_project_context": {
        "type": "object",
        "properties": {"project_id": {"type": "integer", "description": "项目ID"}},
        "required": ["project_id"],
        "additionalProperties": False,
    },
}


def _make_tool(db, tenant_id: int, tool_name: str, *,
               permission_required: str = "tender.read",
               enabled: bool = True) -> None:
    """经服务层登记工具（测试装置；工具登记治理面不在本 router 范围）。"""
    ToolRegistry(db, tenant_id).register_tool(
        tool_name=tool_name,
        display_name=f"工具{tool_name}",
        description="编排契约测试工具",
        parameters=_TOOL_SCHEMAS.get(tool_name, {
            "type": "object",
            "properties": {"task_id": {"type": "string", "description": "任务包ID"}},
            "required": ["task_id"],
            "additionalProperties": False,
        }),
        permission_required=permission_required,
        enabled=enabled,
    )


def _setup(c, db, tok, *, permissions, code, name, username):
    tid = create_tenant(c, tok, code, name)
    user = _make_user(db, username, [tid])
    _bind_principal(db, user, tid, permissions=permissions)
    h = {**auth(login(c, username)), "X-Tenant-ID": str(tid)}
    return tid, h


_ALL_PERMS = ["mcp.read", "tender.read", "project.read"]


def _exec_setup(c, db, tok, code, name, username, *, permissions=None):
    """登记两个预定义只读工具（composition 唯一可执行面）。"""
    tid, h = _setup(c, db, tok, permissions=permissions or _ALL_PERMS,
                    code=code, name=name, username=username)
    _make_tool(db, tid, "get_task_package", permission_required="tender.read")
    _make_tool(db, tid, "get_project_context", permission_required="project.read")
    return tid, h


def _rows(db, comp_id: str):
    return (db.query(MCPExecution)
            .filter(MCPExecution.execution_id.like(f"{comp_id}:%"))
            .order_by(MCPExecution.id.asc())
            .all())


# --------------------------------------------------------------------------- #
# 1. 执行契约（happy path + fail closed 校验，400/404 均零执行）
# --------------------------------------------------------------------------- #

class TestCompositionExecution:

    def test_two_step_ref_roundtrip(self, client, monkeypatch):
        """两步 $ref 传递 roundtrip：引用值真实透传进第二步；per-step
        execution_id 确定性派生（{comp_id}:{i}:{tool}）且落库为 canonical
        审计（无新表）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "comp1", "编排租户1", "comp1_user")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-rt-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.tenant_id"}}},
            ],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["replayed"] is False
        assert body["total"] == 2
        assert body["aborted_at"] is None
        assert body["error"] is None

        s0, s1 = body["steps"]
        assert s0["tool"] == "get_task_package"
        assert s0["success"] is True
        assert s0["from_cache"] is False
        assert s0["result"]["task_id"] == "T-1"
        assert s0["result"]["tenant_id"] == tid
        assert s0["execution_id"] == "comp-rt-1:0:get_task_package"
        assert s1["tool"] == "get_project_context"
        assert s1["execution_id"] == "comp-rt-1:1:get_project_context"
        # $ref 已解析并作为 project_id 真实传入第二步
        assert s1["result"]["project_id"] == tid

        rows = _rows(db, "comp-rt-1")
        assert [x.execution_id for x in rows] == [
            "comp-rt-1:0:get_task_package",
            "comp-rt-1:1:get_project_context",
        ]
        assert all(x.status == "success" and x.success for x in rows)
        assert rows[0].tool_version == "1.0.0"  # 版本解析照旧落库

    def test_single_step_degenerates(self, client, monkeypatch):
        """单步 composition 退化为普通执行（零编排开销语义）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "comp2", "编排租户2", "comp2_user")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [{"tool": "get_task_package", "params": {"task_id": "T-9"}}],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["total"] == 1
        assert body["aborted_at"] is None
        assert body["steps"][0]["result"]["task_id"] == "T-9"
        assert body["execution_id"].startswith("comp-")  # 自动生成 id 前缀

    def test_empty_steps_400(self, client, monkeypatch):
        """空步骤列表 → 400（不伪造空成功）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "comp3", "编排租户3", "comp3_user")

        r = c.post("/api/mcp/compositions/execute", headers=h,
                   json={"steps": []})
        assert r.status_code == 400, r.text
        assert "at least one step" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

    def test_duplicate_tool_400_zero_execution(self, client, monkeypatch):
        """重复工具名 → 400（步骤按工具名寻址，名称必须唯一）；零执行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "comp4", "编排租户4", "comp4_user")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_task_package", "params": {"task_id": "T-2"}},
            ],
        })
        assert r.status_code == 400, r.text
        assert "duplicate tool" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

    def test_unknown_tool_404_zero_execution(self, client, monkeypatch):
        """未登记/禁用工具 → 404（不泄露存在性）；零执行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "comp5", "编排租户5", "comp5_user")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [{"tool": "ghost_tool", "params": {}}],
        })
        assert r.status_code == 404, r.text
        assert "ghost_tool" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

    def test_static_param_prevalidation_400_zero_execution(self, client, monkeypatch):
        """静态参数在任何执行前预校验：类型错配 / 未知属性均 400 且零执行
        （$ref 值除外——其由 executor 在解析后权威校验）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "comp6", "编排租户6", "comp6_user")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [
                {"tool": "get_project_context",
                 "params": {"project_id": "not-an-int"}},
            ],
        })
        assert r.status_code == 400, r.text
        assert "get_project_context" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [
                {"tool": "get_task_package",
                 "params": {"task_id": "T-1", "bogus": 1}},
            ],
        })
        assert r.status_code == 400, r.text
        assert db.query(MCPExecution).count() == 0

    def test_order_violation_409_zero_execution(self, client, monkeypatch):
        """顺序违反声明依赖图 → 409 且零执行（直接边校验即线性扩展完备
        判定：依赖必须出现在更早步骤）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "comp7", "编排租户7", "comp7_user")
        ToolRegistry(db, tid).add_dependency("get_project_context",
                                             "get_task_package")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [
                {"tool": "get_project_context", "params": {"project_id": 1}},
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
            ],
        })
        assert r.status_code == 409, r.text
        assert "violates declared dependency" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

    def test_order_satisfied_dependency_first(self, client, monkeypatch):
        """依赖在更早步骤 → 放行（线性扩展检查无误杀）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "comp8", "编排租户8", "comp8_user")
        ToolRegistry(db, tid).add_dependency("get_project_context",
                                             "get_task_package")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.tenant_id"}}},
            ],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["total"] == 2


# --------------------------------------------------------------------------- #
# 2. 失败中止（首败即止；后续步骤不执行；已执行步骤落库可审）
# --------------------------------------------------------------------------- #

class TestCompositionAbort:

    def test_first_step_unresolvable_ref_skips_later(self, client, monkeypatch):
        """首步 $ref 无先前步骤可引 → 该步失败并中止；后续步骤零执行
        （连审计行都不产生——未经 execute_tool）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compab1", "中止租户1", "comp_ab1")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-ref0-1",
            "steps": [
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.tenant_id"}}},
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
            ],
        })
        assert r.status_code == 200, r.text  # 运行时失败进 body 不进 HTTP 错误
        body = r.json()
        assert body["success"] is False
        assert body["aborted_at"] == 0
        assert body["total"] == 1
        assert "$ref" in body["steps"][0]["error"]
        assert "get_task_package" in body["steps"][0]["error"]
        assert db.query(MCPExecution).count() == 0

    def test_mid_step_unresolvable_ref_aborts(self, client, monkeypatch):
        """中段 $ref 键缺失 → 中止于该步；先前成功步骤已落库，失败步
        （ref 未解析）无行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compab2", "中止租户2", "comp_ab2")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-ref1-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.data.missing"}}},
            ],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is False
        assert body["aborted_at"] == 1
        assert body["total"] == 2
        assert body["steps"][0]["success"] is True
        assert body["steps"][1]["success"] is False
        assert "missing" in body["steps"][1]["error"]

        rows = _rows(db, "comp-ref1-1")
        assert [x.execution_id for x in rows] == [
            "comp-ref1-1:0:get_task_package"]
        assert rows[0].status == "success"

    def test_registered_tool_without_definition_400(self, client, monkeypatch):
        """DB 已登记但无 executable 定义（Phase C-1 占位缺口）→ 400 零执行
        （fail closed，禁把内部 ToolExecutionError 泄露成 500）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "compab3", "中止租户3", "comp_ab3")
        _make_tool(db, tid, "placeholder_tool")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [{"tool": "placeholder_tool", "params": {"task_id": "T-1"}}],
        })
        assert r.status_code == 400, r.text
        assert "no executable definition" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0

    def test_missing_required_fails_at_execution(self, client, monkeypatch):
        """required 松弛语义：静态预校验不拦缺失 required（可能由 $ref
        供给）；无 ref 时由 executor 权威校验 → 步骤失败并落库。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compab4", "中止租户4", "comp_ab4")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-req-1",
            "steps": [{"tool": "get_project_context", "params": {}}],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is False
        assert body["aborted_at"] == 0
        assert "required" in body["steps"][0]["error"].lower()

        rows = _rows(db, "comp-req-1")
        assert len(rows) == 1
        assert rows[0].status == "failed"

    def test_step_permission_missing_aborts(self, client, monkeypatch):
        """per-tool 权限缺失（executor 内门禁）→ 该步失败并中止；先前
        成功步骤保留，权限拒绝步无审计行（拒绝先于落库）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compab5", "中止租户5", "comp_ab5",
                              permissions=["mcp.read", "tender.read"])

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-perm-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context", "params": {"project_id": 7}},
            ],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is False
        assert body["aborted_at"] == 1
        assert body["steps"][0]["success"] is True
        assert body["steps"][1]["success"] is False
        assert "project.read" in body["steps"][1]["error"]

        rows = _rows(db, "comp-perm-1")
        assert [x.execution_id for x in rows] == [
            "comp-perm-1:0:get_task_package"]

    def test_dependency_disabled_step_fails_abort(self, client, monkeypatch):
        """C-5.2 可用性门禁在 composition 内保留：依赖被禁用 → 步骤失败
        并落库 ToolDependencyError（fail closed）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _exec_setup(c, db, tok, "compab6", "中止租户6", "comp_ab6")
        _make_tool(db, tid, "gate_dep")
        ToolRegistry(db, tid).add_dependency("get_task_package", "gate_dep")
        ToolRegistry(db, tid).disable_tool("gate_dep")

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-gate-1",
            "steps": [{"tool": "get_task_package", "params": {"task_id": "T-1"}}],
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is False
        assert body["aborted_at"] == 0
        assert "gate_dep" in body["steps"][0]["error"]

        row = db.query(MCPExecution).filter(
            MCPExecution.execution_id == "comp-gate-1:0:get_task_package").one()
        assert row.status == "failed"
        assert row.success is False
        assert row.error_code == "ToolDependencyError"


# --------------------------------------------------------------------------- #
# 3. 幂等重放（per-step id 确定性派生；失败终态不复活；形态冲突 409）
# --------------------------------------------------------------------------- #

class TestCompositionIdempotency:

    def _two_steps(self, comp_id: str):
        return {
            "execution_id": comp_id,
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.tenant_id"}}},
            ],
        }

    def test_replay_returns_cached_no_new_rows(self, client, monkeypatch):
        """同 execution_id + 同形态重放 → 全缓存（from_cache），零新行；
        重放只回坐标（result=None），不回放 result body。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compid1", "幂等租户1", "comp_id1")
        body = self._two_steps("comp-idem-1")

        r1 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r1.status_code == 200
        assert r1.json()["success"] is True
        rows_before = _rows(db, "comp-idem-1")
        assert len(rows_before) == 2

        r2 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r2.status_code == 200, r.text
        b2 = r2.json()
        assert b2["replayed"] is True
        assert b2["success"] is True
        assert b2["aborted_at"] is None
        assert b2["total"] == 2
        assert all(s["from_cache"] for s in b2["steps"])
        assert all(s["result"] is None for s in b2["steps"])
        assert len(_rows(db, "comp-idem-1")) == 2  # 零新行

    def test_failed_composition_replay_is_terminal(self, client, monkeypatch):
        """$ref 解析出错误类型 → executor 参数校验失败并落库 failed 行；
        重放只返回缓存失败摘要（终态不复活），零新行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compid2", "幂等租户2", "comp_id2")
        body = {
            "execution_id": "comp-term-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                # task_id 是字符串，project_id 须 integer → 执行期校验失败
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.task_id"}}},
            ],
        }

        r1 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["success"] is False
        assert b1["aborted_at"] == 1
        assert "Invalid parameters" in b1["steps"][1]["error"]

        rows = _rows(db, "comp-term-1")
        assert len(rows) == 2
        assert rows[1].status == "failed"

        r2 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r2.status_code == 200, r.text
        b2 = r2.json()
        assert b2["replayed"] is True
        assert b2["success"] is False
        assert b2["aborted_at"] == 1
        assert "terminal" in b2["error"]
        assert "never resurrected" in b2["error"]
        assert len(_rows(db, "comp-term-1")) == 2  # 零新行

    def test_execution_id_reuse_shape_conflict_409(self, client, monkeypatch):
        """execution_id 复用但步骤形态不同 → 409（禁静默混编两个
        composition）：步骤数不同 / 工具顺序不同均冲突。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compid3", "幂等租户3", "comp_id3")
        body = self._two_steps("comp-reuse-1")
        assert c.post("/api/mcp/compositions/execute", headers=h,
                      json=body).status_code == 200

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-reuse-1",
            "steps": [{"tool": "get_task_package", "params": {"task_id": "T-1"}}],
        })
        assert r.status_code == 409, r.text
        assert "different composition shape" in r.json()["detail"]

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-reuse-1",
            "steps": [
                {"tool": "get_project_context", "params": {"project_id": 3}},
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
            ],
        })
        assert r.status_code == 409, r.text

    def test_interrupted_composition_replay_partial(self, client, monkeypatch):
        """中断态（成功步落库、失败步无行）重放 → 返回缓存部分结局，
        不补跑剩余步骤；重试须新 execution_id。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compid4", "幂等租户4", "comp_id4")
        body = {
            "execution_id": "comp-int-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.data.missing"}}},
            ],
        }

        r1 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["success"] is False
        assert b1["aborted_at"] == 1
        assert len(_rows(db, "comp-int-1")) == 1

        r2 = c.post("/api/mcp/compositions/execute", headers=h, json=body)
        assert r2.status_code == 200, r.text
        b2 = r2.json()
        assert b2["replayed"] is True
        assert b2["success"] is False
        assert b2["aborted_at"] == 1
        assert b2["total"] == 1
        assert "interrupted" in b2["error"]
        assert "fresh execution_id" in b2["error"]
        assert len(_rows(db, "comp-int-1")) == 1  # 未补跑


# --------------------------------------------------------------------------- #
# 4. 只读回放面（GET /compositions/{id}：坐标 roundtrip，禁 result body）
# --------------------------------------------------------------------------- #

class TestCompositionReadBack:

    def test_readback_roundtrip_coordinates_only(self, client, monkeypatch):
        """成功 composition 回放：步骤坐标 roundtrip；result 恒 None
        （与 audit 端点同款纪律，不回放 body）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "comprb1", "回放租户1", "comp_rb1")
        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "execution_id": "comp-rb-1",
            "steps": [
                {"tool": "get_task_package", "params": {"task_id": "T-1"}},
                {"tool": "get_project_context",
                 "params": {"project_id": {"$ref": "get_task_package.tenant_id"}}},
            ],
        })
        assert r.json()["success"] is True

        r = c.get("/api/mcp/compositions/comp-rb-1", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["execution_id"] == "comp-rb-1"
        assert body["success"] is True
        assert body["total"] == 2
        assert body["aborted_at"] is None
        assert body["replayed"] is True
        assert [s["tool"] for s in body["steps"]] == [
            "get_task_package", "get_project_context"]
        assert [s["execution_id"] for s in body["steps"]] == [
            "comp-rb-1:0:get_task_package",
            "comp-rb-1:1:get_project_context",
        ]
        assert all(s["result"] is None for s in body["steps"])

    def test_readback_unknown_and_cross_tenant_404(self, client, monkeypatch):
        """未知 id / 跨租户 id → 404（不泄露存在性）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a, h_a = _exec_setup(c, db, tok, "comprb2", "回放租户2", "comp_rb2")
        _tid_b, h_b = _exec_setup(c, db, tok, "comprb3", "回放租户3", "comp_rb3")

        r = c.post("/api/mcp/compositions/execute", headers=h_a, json={
            "execution_id": "comp-rb-x",
            "steps": [{"tool": "get_task_package", "params": {"task_id": "T-1"}}],
        })
        assert r.json()["success"] is True

        r = c.get("/api/mcp/compositions/comp-rb-x", headers=h_b)
        assert r.status_code == 404, r.text
        r = c.get("/api/mcp/compositions/comp-nope", headers=h_a)
        assert r.status_code == 404, r.text
        # 属主租户仍可读
        assert c.get("/api/mcp/compositions/comp-rb-x",
                     headers=h_a).status_code == 200
        assert tid_a  # 租户 A 坐标（防误用）


# --------------------------------------------------------------------------- #
# 5. 租户隔离 + RBAC
# --------------------------------------------------------------------------- #

class TestCompositionIsolation:

    def test_cross_tenant_step_tool_404(self, client, monkeypatch):
        """步骤工具须在本租户登记：他租户工具名 → 404（registry 租户域）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a, _h_a = _exec_setup(c, db, tok, "compiso1", "隔离租户A", "comp_iso_a")
        _tid_b, h_b = _exec_setup(c, db, tok, "compiso2", "隔离租户B", "comp_iso_b")
        _make_tool(db, tid_a, "a_only_tool")

        r = c.post("/api/mcp/compositions/execute", headers=h_b, json={
            "steps": [{"tool": "a_only_tool", "params": {"task_id": "T-1"}}],
        })
        assert r.status_code == 404, r.text
        assert db.query(MCPExecution).count() == 0

    def test_composition_requires_mcp_read_403(self, client, monkeypatch):
        """composition 端点 mcp.read 门禁：缺权 403（per-tool 权限在
        executor 内强制执行，两层分离）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _exec_setup(c, db, tok, "compiso3", "隔离租户3", "comp_iso_c",
                              permissions=["tender.read", "project.read"])

        r = c.post("/api/mcp/compositions/execute", headers=h, json={
            "steps": [{"tool": "get_task_package", "params": {"task_id": "T-1"}}],
        })
        assert r.status_code == 403, r.text
        assert "mcp.read" in r.json()["detail"]
        assert db.query(MCPExecution).count() == 0
