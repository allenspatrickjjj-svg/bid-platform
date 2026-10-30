"""Wave2 C-5.2 — MCP Tool 依赖图 HTTP 契约测试（D-10 裁决落地）。

锁定 routers/mcp.py 依赖图端点 + executor 可用性门禁的契约：

1. 声明（POST /dependencies）：成功 / 自依赖 409 / 重复 409 / 环 409 /
   未知工具 404 / 未知依赖目标 404；
2. 查询（GET）：直接依赖列表 / 传递闭包可用性视图 / 拓扑序（依赖在前）；
3. 移除（DELETE）：成功 / 边不存在 404；
4. RBAC：读 mcp.read、写 mcp.manage 分离（缺权 403）；
5. 租户隔离：他租户工具 404（不泄露存在性），边不跨租户可见；
6. executor 可用性门禁（fail closed）：依赖被禁用 → 执行拒绝并落库
   （error_code=ToolDependencyError）；传递闭包生效；恢复可用后可执行；
   幂等重放不受依赖状态变化影响（门禁置于幂等之后——D-10 裁决位置）；
7. 纵深防御：绕过声明校验直接落环边 → topological_order ValueError。

夹具范式与 tests/test_mcp_http_contract.py 一致：内存 SQLite + StaticPool
+ monkeypatch seed.SessionLocal，绝不触碰真实库。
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
from mcp_runtime.models import MCPExecution, MCPToolDependency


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
# 测试装置（镜像 test_mcp_http_contract.py：显式绑定 + 租户自定义角色授权）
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
    role_code = f"dep-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="依赖图契约测试")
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
        role = rbac_service.create_role(db, tenant_id, role_code, "依赖图契约角色")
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


def _make_tool(db, tenant_id: int, tool_name: str, *,
               permission_required: str = "tender.read",
               enabled: bool = True) -> None:
    """经服务层登记工具（测试装置；工具登记治理面不在本 router 范围）。"""
    ToolRegistry(db, tenant_id).register_tool(
        tool_name=tool_name,
        display_name=f"工具{tool_name}",
        description="依赖图契约测试工具",
        parameters={
            "type": "object",
            "properties": {"task_id": {"type": "string", "description": "任务包ID"}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
        permission_required=permission_required,
        enabled=enabled,
    )


def _setup(c, db, tok, *, permissions, code, name, username):
    tid = create_tenant(c, tok, code, name)
    user = _make_user(db, username, [tid])
    _bind_principal(db, user, tid, permissions=permissions)
    h = {**auth(login(c, username)), "X-Tenant-ID": str(tid)}
    return tid, h


# --------------------------------------------------------------------------- #
# 1. 声明契约（fail closed：自依赖/重复/环 409，未知 404）
# --------------------------------------------------------------------------- #

class TestDependencyDeclaration:

    def test_declare_and_list_roundtrip(self, client, monkeypatch):
        """声明成功 → 直接依赖列表可见；闭包含该依赖。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec1", name="依赖租户1", username="dep_dec1")
        _make_tool(db, tid, "alpha_tool")
        _make_tool(db, tid, "beta_tool")

        r = c.post("/api/mcp/tools/alpha_tool/dependencies", headers=h,
                   json={"depends_on": "beta_tool"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["tool_name"] == "alpha_tool"
        assert body["depends_on"] == "beta_tool"
        assert body["created_at"] is not None

        r = c.get("/api/mcp/tools/alpha_tool/dependencies", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 1
        assert r.json()["dependencies"][0]["depends_on"] == "beta_tool"

        r = c.get("/api/mcp/tools/alpha_tool/dependencies/closure", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["closure"] == ["beta_tool"]
        assert r.json()["available"] is True
        assert r.json()["unavailable"] == []

    def test_declare_self_dependency_409(self, client, monkeypatch):
        """自依赖 → 409（禁环第一形态）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec2", name="依赖租户2", username="dep_dec2")
        _make_tool(db, tid, "solo_tool")

        r = c.post("/api/mcp/tools/solo_tool/dependencies", headers=h,
                   json={"depends_on": "solo_tool"})
        assert r.status_code == 409, r.text
        assert "itself" in r.json()["detail"]

    def test_declare_duplicate_409(self, client, monkeypatch):
        """重复声明同一边 → 409。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec3", name="依赖租户3", username="dep_dec3")
        _make_tool(db, tid, "dup_a")
        _make_tool(db, tid, "dup_b")

        r = c.post("/api/mcp/tools/dup_a/dependencies", headers=h,
                   json={"depends_on": "dup_b"})
        assert r.status_code == 200, r.text
        r = c.post("/api/mcp/tools/dup_a/dependencies", headers=h,
                   json={"depends_on": "dup_b"})
        assert r.status_code == 409, r.text
        assert "already declared" in r.json()["detail"]

    def test_declare_cycle_409(self, client, monkeypatch):
        """A→B→C 后再 C→A → 409（全图环检测，fail closed）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec4", name="依赖租户4", username="dep_dec4")
        for name in ("cyc_a", "cyc_b", "cyc_c"):
            _make_tool(db, tid, name)

        assert c.post("/api/mcp/tools/cyc_a/dependencies", headers=h,
                      json={"depends_on": "cyc_b"}).status_code == 200
        assert c.post("/api/mcp/tools/cyc_b/dependencies", headers=h,
                      json={"depends_on": "cyc_c"}).status_code == 200

        r = c.post("/api/mcp/tools/cyc_c/dependencies", headers=h,
                   json={"depends_on": "cyc_a"})
        assert r.status_code == 409, r.text
        assert "Circular" in r.json()["detail"]

    def test_declare_unknown_tool_404(self, client, monkeypatch):
        """未知工具 → 404（不泄露存在性）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec5", name="依赖租户5", username="dep_dec5")
        _make_tool(db, tid, "known_tool")

        r = c.post("/api/mcp/tools/ghost_tool/dependencies", headers=h,
                   json={"depends_on": "known_tool"})
        assert r.status_code == 404, r.text

    def test_declare_unknown_dependency_target_404(self, client, monkeypatch):
        """依赖目标未登记 → 404。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdec6", name="依赖租户6", username="dep_dec6")
        _make_tool(db, tid, "known_tool")

        r = c.post("/api/mcp/tools/known_tool/dependencies", headers=h,
                   json={"depends_on": "ghost_dep"})
        assert r.status_code == 404, r.text

    def test_declare_requires_mcp_manage_403(self, client, monkeypatch):
        """仅有 mcp.read → 声明 403（读写分离）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read"],
                        code="depdec7", name="依赖租户7", username="dep_dec7")
        _make_tool(db, tid, "ro_a")
        _make_tool(db, tid, "ro_b")

        r = c.post("/api/mcp/tools/ro_a/dependencies", headers=h,
                   json={"depends_on": "ro_b"})
        assert r.status_code == 403, r.text
        assert "mcp.manage" in r.json()["detail"]


# --------------------------------------------------------------------------- #
# 2. 移除契约
# --------------------------------------------------------------------------- #

class TestDependencyRemoval:

    def test_remove_edge_then_list_empty(self, client, monkeypatch):
        """移除成功 → 列表空 + 闭包空。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="deprem1", name="移除租户1", username="dep_rem1")
        _make_tool(db, tid, "rm_a")
        _make_tool(db, tid, "rm_b")
        assert c.post("/api/mcp/tools/rm_a/dependencies", headers=h,
                      json={"depends_on": "rm_b"}).status_code == 200

        r = c.delete("/api/mcp/tools/rm_a/dependencies/rm_b", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["removed"] is True

        r = c.get("/api/mcp/tools/rm_a/dependencies", headers=h)
        assert r.json()["total"] == 0
        r = c.get("/api/mcp/tools/rm_a/dependencies/closure", headers=h)
        assert r.json()["closure"] == []

    def test_remove_nonexistent_edge_404(self, client, monkeypatch):
        """移除不存在的边 → 404。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="deprem2", name="移除租户2", username="dep_rem2")
        _make_tool(db, tid, "rm_c")
        _make_tool(db, tid, "rm_d")

        r = c.delete("/api/mcp/tools/rm_c/dependencies/rm_d", headers=h)
        assert r.status_code == 404, r.text

    def test_remove_requires_mcp_manage_403(self, client, monkeypatch):
        """仅有 mcp.read → 移除 403。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read"],
                        code="deprem3", name="移除租户3", username="dep_rem3")
        _make_tool(db, tid, "rm_e")
        _make_tool(db, tid, "rm_f")

        r = c.delete("/api/mcp/tools/rm_e/dependencies/rm_f", headers=h)
        assert r.status_code == 403, r.text


# --------------------------------------------------------------------------- #
# 3. 租户隔离
# --------------------------------------------------------------------------- #

class TestDependencyTenantIsolation:

    def test_cross_tenant_tools_invisible_404(self, client, monkeypatch):
        """他租户工具 → 404；本租户边不跨租户泄露。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a, h_a = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                            code="depiso1", name="隔离租户A", username="dep_iso_a")
        tid_b, h_b = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                            code="depiso2", name="隔离租户B", username="dep_iso_b")
        _make_tool(db, tid_a, "iso_a1")
        _make_tool(db, tid_a, "iso_a2")
        _make_tool(db, tid_b, "iso_b1")
        assert c.post("/api/mcp/tools/iso_a1/dependencies", headers=h_a,
                      json={"depends_on": "iso_a2"}).status_code == 200

        # B 租户看不到 A 的工具（列表/闭包 404，不泄露存在性）
        r = c.get("/api/mcp/tools/iso_a1/dependencies", headers=h_b)
        assert r.status_code == 404, r.text
        r = c.get("/api/mcp/tools/iso_a1/dependencies/closure", headers=h_b)
        assert r.status_code == 404, r.text
        # B 租户不能把边声明到 A 的工具上
        r = c.post("/api/mcp/tools/iso_a1/dependencies", headers=h_b,
                   json={"depends_on": "iso_b1"})
        assert r.status_code == 404, r.text
        # A 的边仍然只在 A 可见
        r = c.get("/api/mcp/tools/iso_a1/dependencies", headers=h_a)
        assert r.json()["total"] == 1

    def test_closure_view_requires_mcp_read_403(self, client, monkeypatch):
        """无 mcp.read → 读端点 403。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=[],
                        code="depiso3", name="隔离租户3", username="dep_iso_c")
        _make_tool(db, tid, "iso_c1")

        r = c.get("/api/mcp/tools/iso_c1/dependencies", headers=h)
        assert r.status_code == 403, r.text
        assert "mcp.read" in r.json()["detail"]


# --------------------------------------------------------------------------- #
# 4. 拓扑序计划面
# --------------------------------------------------------------------------- #

class TestTopologicalOrder:

    def test_topological_dependencies_first(self, client, monkeypatch):
        """菱形图 a→b, a→c, b→d, c→d：拓扑序依赖在前且确定性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="deptopo1", name="拓扑租户1", username="dep_topo1")
        for name in ("topo_a", "topo_b", "topo_c", "topo_d"):
            _make_tool(db, tid, name)
        for tool, dep in (("topo_a", "topo_b"), ("topo_a", "topo_c"),
                          ("topo_b", "topo_d"), ("topo_c", "topo_d")):
            assert c.post(f"/api/mcp/tools/{tool}/dependencies", headers=h,
                          json={"depends_on": dep}).status_code == 200

        r = c.get("/api/mcp/graph/topological", headers=h)
        assert r.status_code == 200, r.text
        order = r.json()["order"]
        assert r.json()["total"] == 4
        assert order == ["topo_d", "topo_b", "topo_c", "topo_a"]

    def test_topological_empty_graph(self, client, monkeypatch):
        """空图 → 空序（不伪造）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = _setup(c, db, tok, permissions=["mcp.read"],
                         code="deptopo2", name="拓扑租户2", username="dep_topo2")

        r = c.get("/api/mcp/graph/topological", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["order"] == []
        assert r.json()["total"] == 0


# --------------------------------------------------------------------------- #
# 5. Executor 可用性门禁（fail closed + 落库可审 + 幂等语义）
# --------------------------------------------------------------------------- #

class TestExecutorDependencyGate:

    def _exec_setup(self, c, db, tok, code, name, username):
        tid, h = _setup(c, db, tok,
                        permissions=["mcp.read", "mcp.manage", "tender.read"],
                        code=code, name=name, username=username)
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")
        return tid, h

    def test_execute_blocked_when_dependency_disabled(self, client, monkeypatch):
        """依赖被禁用 → 执行拒绝：HTTP 200 success=False + 落库 failed 行
        （error_code=ToolDependencyError，审计可追）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._exec_setup(c, db, tok, "depgate1", "门禁租户1", "dep_gate1")
        _make_tool(db, tid, "gate_dep")
        assert c.post("/api/mcp/tools/get_task_package/dependencies", headers=h,
                      json={"depends_on": "gate_dep"}).status_code == 200
        ToolRegistry(db, tid).disable_tool("gate_dep")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-1",
        })
        assert r.status_code == 200, r.text
        assert r.json()["success"] is False
        assert "gate_dep" in r.json()["error"]

        row = db.query(MCPExecution).filter(
            MCPExecution.execution_id == "exec-gate-1").one()
        assert row.status == "failed"
        assert row.success is False
        assert row.error_code == "ToolDependencyError"
        assert "gate_dep" in (row.error_message or "")
        assert row.tool_version == "1.0.0"  # 版本解析不受门禁影响

    def test_execute_allowed_after_dependency_reenabled(self, client, monkeypatch):
        """依赖恢复启用 → 同一工具可正常执行（门禁是状态判定，非永久拉黑）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._exec_setup(c, db, tok, "depgate2", "门禁租户2", "dep_gate2")
        _make_tool(db, tid, "gate_dep2")
        assert c.post("/api/mcp/tools/get_task_package/dependencies", headers=h,
                      json={"depends_on": "gate_dep2"}).status_code == 200
        ToolRegistry(db, tid).disable_tool("gate_dep2")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-2a"})
        assert r.json()["success"] is False

        ToolRegistry(db, tid).enable_tool("gate_dep2")
        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-2b"})
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True

    def test_execute_transitive_closure_gate(self, client, monkeypatch):
        """传递闭包生效：a→b→c，禁用 c → a 也不可执行（闭包含 c）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._exec_setup(c, db, tok, "depgate3", "门禁租户3", "dep_gate3")
        _make_tool(db, tid, "chain_b")
        _make_tool(db, tid, "chain_c")
        assert c.post("/api/mcp/tools/get_task_package/dependencies", headers=h,
                      json={"depends_on": "chain_b"}).status_code == 200
        assert c.post("/api/mcp/tools/chain_b/dependencies", headers=h,
                      json={"depends_on": "chain_c"}).status_code == 200

        # 闭包视图：c 在闭包中且当前可用
        r = c.get("/api/mcp/tools/get_task_package/dependencies/closure",
                  headers=h)
        assert r.json()["closure"] == ["chain_b", "chain_c"]

        ToolRegistry(db, tid).disable_tool("chain_c")
        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-3"})
        assert r.status_code == 200, r.text
        assert r.json()["success"] is False
        assert "chain_c" in r.json()["error"]

        # 闭包视图同步反映不可用
        r = c.get("/api/mcp/tools/get_task_package/dependencies/closure",
                  headers=h)
        assert r.json()["available"] is False
        assert r.json()["unavailable"] == ["chain_c"]

    def test_idempotent_replay_not_blocked_by_dependency_change(self, client, monkeypatch):
        """幂等重放优先于门禁（D-10 裁决位置）：先成功执行，再禁用依赖，
        同 execution_id 重放仍返回缓存成功，不重复执行、不新增失败行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._exec_setup(c, db, tok, "depgate4", "门禁租户4", "dep_gate4")
        _make_tool(db, tid, "gate_dep4")
        assert c.post("/api/mcp/tools/get_task_package/dependencies", headers=h,
                      json={"depends_on": "gate_dep4"}).status_code == 200

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-4"})
        assert r.json()["success"] is True

        ToolRegistry(db, tid).disable_tool("gate_dep4")
        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-4"})
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True
        assert r.json()["from_cache"] is True

        rows = db.query(MCPExecution).filter(
            MCPExecution.execution_id == "exec-gate-4").all()
        assert len(rows) == 1
        assert rows[0].status == "success"

    def test_tool_without_dependencies_unaffected(self, client, monkeypatch):
        """无依赖工具执行路径零影响（回归防护）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._exec_setup(c, db, tok, "depgate5", "门禁租户5", "dep_gate5")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-gate-5"})
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True


# --------------------------------------------------------------------------- #
# 6. 纵深防御：绕过声明校验的环 → topological_order fail closed
# --------------------------------------------------------------------------- #

class TestDependencyGraphDefenseInDepth:

    def test_topological_order_rejects_corrupted_cycle(self, client, monkeypatch):
        """直接落环边（绕过声明校验）→ topological_order ValueError
        （遍历/拓扑均不能死循环或静默通过）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                        code="depdef1", name="防御租户1", username="dep_def1")
        _make_tool(db, tid, "def_x")
        _make_tool(db, tid, "def_y")

        registry = ToolRegistry(db, tid)
        x = registry._tool_row("def_x")
        y = registry._tool_row("def_y")
        db.add(MCPToolDependency(tenant_id=tid, mcp_tool_id=x.id,
                                 depends_on_tool_id=y.id))
        db.add(MCPToolDependency(tenant_id=tid, mcp_tool_id=y.id,
                                 depends_on_tool_id=x.id))
        db.commit()

        with pytest.raises(ValueError, match="Circular"):
            registry.topological_order()

        # 闭包遍历面对环不死循环：visited 集合防重入，遍历必须终止。
        # 环图中 def_x 传递依赖自身（x→y→x），闭包含双方——语义正确，
        # 且执行门禁对该闭包逐项检查可用性，不会静默放行。
        closure = registry.get_dependency_closure("def_x")
        assert closure == ["def_x", "def_y"]
