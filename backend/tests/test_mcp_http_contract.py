"""Wave2 C-5.1 — MCP Runtime HTTP 契约测试（D-09 repair-and-mount）。

routers/mcp.py 原为孤儿模块（从未挂载），且租户推导存在歧义：无排序取首个
LegacyUserMembership + 独立 ``next(get_db())`` 会话 + MCPAuthContext.user_id
直传 legacy User.id（会在 rbac 的 TenantUser 主键查询中数字碰撞——身份体系
最高风险）。Architecture Controller 裁决 D-09：修复后挂载。本文件锁定修复后
的 HTTP 面契约（缺陷原所在）：

1. 租户推导（CTL-2 / D-06 同款依赖语义，镜像
   tests/test_agent_execution_tenant_contract.py）：
   多成员无头 403 / 非成员 404 / 成员带头 200 / 单一无头 200；
2. 身份桥（D-09 修复核心）：成员关系未绑定 TenantUser → 403 fail closed
   （原实现会把 legacy User.id 当 TenantUser 主键用）；
3. RBAC 最小授权：mcp.read（发现/审计/调用）与 mcp.manage（版本定义写）分离；
4. 版本化：登记 → 重复 409 / 未知工具 404 / 弃用从 latest 解析排除 /
   未知版本 404；
5. marketplace 租户隔离（disabled 工具打标保留可发现性）；
6. execute 端到端：成功落库（success/tool_version/token_count）+ 幂等重放
   + 版本记录 + 未知工具 404 + 缺工具自身权限 403（executor ``_authorize``
   潜伏缺陷修复路径）+ 参数校验失败落库；
7. audit 面：仅坐标/统计（无 result_summary/error_message 正文）+ 租户域隔离。

夹具范式与 tests/test_agent_execution_tenant_contract.py 一致：内存 SQLite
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
# 测试装置（与 tests/human_principal.py 同范式：显式绑定 + 租户自定义角色授权）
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
    role_code = f"mcp-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="MCP 契约测试")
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
        role = rbac_service.create_role(db, tenant_id, role_code, "MCP 契约角色")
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


def _setup_tenant(c, tok: str, code: str, name: str) -> int:
    """建租户。admin token 由调用方经 bootstrap_platform_admin 一次性获取后
    复用——系统 bootstrap 是一次性的（重复调用返回「系统初始化不可用」）。"""
    return create_tenant(c, tok, code, name)


def _headers(c, username: str, tenant_id: int | None = None) -> dict:
    h = auth(login(c, username))
    if tenant_id is not None:
        h["X-Tenant-ID"] = str(tenant_id)
    return h


def _make_tool(db, tenant_id: int, tool_name: str, *,
               permission_required: str = "tender.read",
               enabled: bool = True) -> None:
    """经服务层登记工具（测试装置；工具登记治理面不在本 router 范围）。"""
    ToolRegistry(db, tenant_id).register_tool(
        tool_name=tool_name,
        display_name=f"工具{tool_name}",
        description="契约测试工具",
        parameters={
            "type": "object",
            "properties": {"task_id": {"type": "string", "description": "任务包ID"}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
        permission_required=permission_required,
        enabled=enabled,
    )


# --------------------------------------------------------------------------- #
# 1. 租户推导契约（CTL-2 / D-06 依赖语义 —— 原 get_auth_context 缺陷所在）
# --------------------------------------------------------------------------- #

class TestMcpTenantContract:

    def test_multi_member_without_header_fails_closed_403(self, client, monkeypatch):
        """多成员用户未指定租户 → 403：歧义不猜（原 .first() 缺陷的行为反转）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpct2a", "租户MCPA")
        tid2 = _setup_tenant(c, tok, "mcpct2b", "租户MCPB")
        _make_user(db, "mcp_multi", [tid1, tid2])

        r = c.get("/api/mcp/tools", headers=auth(login(c, "mcp_multi")))
        assert r.status_code == 403, r.text
        assert "租户" in r.json()["detail"]

    def test_non_member_tenant_header_denied_404(self, client, monkeypatch):
        """指定非成员租户 → 404：不泄露租户存在性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpct2c", "租户MCPC")
        tid2 = _setup_tenant(c, tok, "mcpct2d", "租户MCPD")
        _make_user(db, "mcp_member1", [tid1])

        r = c.get("/api/mcp/tools",
                  headers={**auth(login(c, "mcp_member1")), "X-Tenant-ID": str(tid2)})
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == "租户或资源不存在"

    def test_unbound_principal_fails_closed_403(self, client, monkeypatch):
        """成员关系未绑定身份桥 → 403（D-09 修复核心：绝不直传 legacy User.id）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpct2e", "租户MCPE")
        _make_user(db, "mcp_unbound", [tid1])  # 建成员关系但不绑定 TenantUser

        r = c.get("/api/mcp/tools",
                  headers={**auth(login(c, "mcp_unbound")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 403, r.text
        assert "未绑定身份主体" in r.json()["detail"]

    def test_member_tenant_header_resolves_200(self, client, monkeypatch):
        """指定成员租户 + 已绑定 + 已授权 → 200：显式选择已授权租户可正常解析。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpct2f", "租户MCPF")
        user = _make_user(db, "mcp_member2", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read"])
        _make_tool(db, tid1, "alpha_tool")

        r = c.get("/api/mcp/tools",
                  headers={**auth(login(c, "mcp_member2")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 200, r.text
        names = [t["tool_name"] for t in r.json()["tools"]]
        assert names == ["alpha_tool"]
        assert r.json()["total"] == 1

    def test_single_member_without_header_resolves_200(self, client, monkeypatch):
        """单一成员用户未指定 → 200：无歧义时保持可用（不破坏既有前端调用）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpct2g", "租户MCPG")
        user = _make_user(db, "mcp_single", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read"])

        r = c.get("/api/mcp/tools", headers=auth(login(c, "mcp_single")))
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0


# --------------------------------------------------------------------------- #
# 2. RBAC 最小授权契约（mcp.read / mcp.manage 分离）
# --------------------------------------------------------------------------- #

class TestMcpRbacContract:

    def test_tools_require_mcp_read(self, client, monkeypatch):
        """已绑定但无 mcp.read → 403：发现/审计/调用面统一门禁。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpctrb1", "租户RB1")
        user = _make_user(db, "mcp_noread", [tid1])
        _bind_principal(db, user, tid1, permissions=[])  # 绑定但零权限

        r = c.get("/api/mcp/tools",
                  headers={**auth(login(c, "mcp_noread")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 403, r.text
        assert "mcp.read" in r.json()["detail"]

    def test_version_write_requires_mcp_manage(self, client, monkeypatch):
        """有 mcp.read 无 mcp.manage → 版本登记 403（职责分离，最小授权）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpctrb2", "租户RB2")
        user = _make_user(db, "mcp_readonly", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read"])
        _make_tool(db, tid1, "alpha_tool")

        r = c.post("/api/mcp/tools/alpha_tool/versions",
                   json={"version": "1.0.0", "changelog": "init"},
                   headers={**auth(login(c, "mcp_readonly")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 403, r.text
        assert "mcp.manage" in r.json()["detail"]

    def test_mcp_manage_grants_version_write(self, client, monkeypatch):
        """mcp.manage → 版本登记 200（治理面可用）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpctrb3", "租户RB3")
        user = _make_user(db, "mcp_manager", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read", "mcp.manage"])
        _make_tool(db, tid1, "alpha_tool")

        r = c.post("/api/mcp/tools/alpha_tool/versions",
                   json={"version": "1.0.0", "changelog": "init"},
                   headers={**auth(login(c, "mcp_manager")), "X-Tenant-ID": str(tid1)})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["version"] == "1.0.0"
        assert body["changelog"] == "init"
        assert body["deprecated"] is False
        assert isinstance(body["id"], int)


# --------------------------------------------------------------------------- #
# 3. 版本化契约（C-5.1：不可变版本 / 409 / 404 / 弃用语义）
# --------------------------------------------------------------------------- #

class TestMcpVersioningContract:

    def test_register_duplicate_409_and_unknown_tool_404(self, client, monkeypatch):
        """重复版本 → 409（不可变语义）；未知工具 → 404。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpver1", "租户VER1")
        user = _make_user(db, "mcp_ver1", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read", "mcp.manage"])
        _make_tool(db, tid1, "alpha_tool")
        h = {**auth(login(c, "mcp_ver1")), "X-Tenant-ID": str(tid1)}

        r = c.post("/api/mcp/tools/alpha_tool/versions",
                   json={"version": "1.0.0", "changelog": "init"}, headers=h)
        assert r.status_code == 200, r.text

        r = c.post("/api/mcp/tools/alpha_tool/versions",
                   json={"version": "1.0.0", "changelog": "dup"}, headers=h)
        assert r.status_code == 409, r.text
        assert "already registered" in r.json()["detail"]

        r = c.post("/api/mcp/tools/ghost_tool/versions",
                   json={"version": "1.0.0"}, headers=h)
        assert r.status_code == 404, r.text

    def test_versions_history_and_deprecate_excludes_from_latest(self, client, monkeypatch):
        """版本历史 + 弃用仅从 latest 解析排除（不硬阻断执行）+ 未知版本 404。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid1 = _setup_tenant(c, tok, "mcpver2", "租户VER2")
        user = _make_user(db, "mcp_ver2", [tid1])
        _bind_principal(db, user, tid1, permissions=["mcp.read", "mcp.manage"])
        _make_tool(db, tid1, "alpha_tool")
        h = {**auth(login(c, "mcp_ver2")), "X-Tenant-ID": str(tid1)}

        assert c.post("/api/mcp/tools/alpha_tool/versions",
                      json={"version": "1.0.0", "changelog": "init"},
                      headers=h).status_code == 200
        assert c.post("/api/mcp/tools/alpha_tool/versions",
                      json={"version": "1.1.0", "changelog": "feature"},
                      headers=h).status_code == 200

        r = c.get("/api/mcp/tools/alpha_tool/versions", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["latest_version"] == "1.1.0"
        assert body["total"] == 2
        assert [v["version"] for v in body["versions"]] == ["1.1.0", "1.0.0"]

        r = c.post("/api/mcp/tools/alpha_tool/versions/1.1.0/deprecate", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["deprecated"] is True

        r = c.get("/api/mcp/tools/alpha_tool/versions", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["latest_version"] == "1.0.0"  # 弃用版从 latest 排除
        assert body["versions"][0]["deprecated"] is True
        assert body["versions"][1]["deprecated"] is False

        r = c.post("/api/mcp/tools/alpha_tool/versions/9.9.9/deprecate", headers=h)
        assert r.status_code == 404, r.text
        r = c.post("/api/mcp/tools/ghost_tool/versions/1.0.0/deprecate", headers=h)
        assert r.status_code == 404, r.text


# --------------------------------------------------------------------------- #
# 4. marketplace 租户隔离契约
# --------------------------------------------------------------------------- #

class TestMcpMarketplaceContract:

    def test_marketplace_never_leaks_other_tenant_tools(self, client, monkeypatch):
        """marketplace 严格租户隔离；disabled 工具打标保留可发现性。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a = _setup_tenant(c, tok, "mcpmpa", "租户MPA")
        tid_b = _setup_tenant(c, tok, "mcpmpb", "租户MPB")
        user_a = _make_user(db, "mcp_mpa", [tid_a])
        _bind_principal(db, user_a, tid_a, permissions=["mcp.read"])
        user_b = _make_user(db, "mcp_mpb", [tid_b])
        _bind_principal(db, user_b, tid_b, permissions=["mcp.read"])

        _make_tool(db, tid_a, "alpha_tool")
        _make_tool(db, tid_a, "gamma_tool", enabled=False)  # disabled 仍可发现
        _make_tool(db, tid_b, "beta_tool")

        r = c.get("/api/mcp/marketplace",
                  headers={**auth(login(c, "mcp_mpa")), "X-Tenant-ID": str(tid_a)})
        assert r.status_code == 200, r.text
        entries = {t["tool_name"]: t for t in r.json()["tools"]}
        assert set(entries) == {"alpha_tool", "gamma_tool"}
        assert entries["alpha_tool"]["enabled"] is True
        assert entries["alpha_tool"]["latest_version"] is None  # 无版本行
        assert entries["alpha_tool"]["version_count"] == 0
        assert entries["gamma_tool"]["enabled"] is False  # disabled 打标

        r = c.get("/api/mcp/marketplace",
                  headers={**auth(login(c, "mcp_mpb")), "X-Tenant-ID": str(tid_b)})
        assert r.status_code == 200, r.text
        assert [t["tool_name"] for t in r.json()["tools"]] == ["beta_tool"]


# --------------------------------------------------------------------------- #
# 5. execute 端到端契约（executor ``_authorize`` 潜伏缺陷修复路径）
# --------------------------------------------------------------------------- #

class TestMcpExecuteContract:

    def _setup(self, c, db, tok, *, permissions, code, name, username):
        tid = _setup_tenant(c, tok, code, name)
        user = _make_user(db, username, [tid])
        _bind_principal(db, user, tid, permissions=permissions)
        h = {**auth(login(c, username)), "X-Tenant-ID": str(tid)}
        return tid, h

    def test_execute_success_records_version_and_idempotent_replay(self, client, monkeypatch):
        """端到端：成功落库（success/tool_version/token_count）+ 幂等重放不重复执行。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._setup(c, db, tok,
                             permissions=["mcp.read", "tender.read"],
                             code="mcpe2e1", name="租户E2E1", username="mcp_e2e1")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-e2e-1",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["execution_id"] == "exec-e2e-1"

        rows = db.query(MCPExecution).filter(MCPExecution.tenant_id == tid).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.status == "success"
        assert row.success is True
        assert row.execution_id == "exec-e2e-1"
        assert row.tool_version == "1.0.0"  # 无版本行 → 隐式基线
        assert row.token_count is None  # 工具未上报 token 用量 → 不虚构

        # 幂等重放：同 execution_id 不重复执行（DB 行数不变，from_cache 标记）
        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-e2e-1",
        })
        assert r.status_code == 200, r.text
        replay = r.json()
        assert replay["success"] is True
        assert replay["from_cache"] is True
        assert db.query(MCPExecution).filter(
            MCPExecution.tenant_id == tid).count() == 1

        # 登记新版本后，执行记录当时版本（C-5.1 审计语义）
        ToolRegistry(db, tid).register_version("get_task_package", "2.0.0", "v2")
        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-e2e-2",
        })
        assert r.status_code == 200, r.text
        row2 = db.query(MCPExecution).filter(
            MCPExecution.execution_id == "exec-e2e-2").one()
        assert row2.tool_version == "2.0.0"
        assert db.query(MCPExecution).filter(
            MCPExecution.tenant_id == tid).count() == 2

    def test_execute_unknown_tool_404(self, client, monkeypatch):
        """未知/未登记工具 → 404。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        _tid, h = self._setup(c, db, tok,
                              permissions=["mcp.read"],
                              code="mcpe2e2", name="租户E2E2", username="mcp_e2e2")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "ghost_tool", "params": {},
        })
        assert r.status_code == 404, r.text

    def test_execute_without_tool_permission_403(self, client, monkeypatch):
        """有 mcp.read 但缺工具自身 permission_required → 403（executor 复核）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._setup(c, db, tok,
                             permissions=["mcp.read"],
                             code="mcpe2e3", name="租户E2E3", username="mcp_e2e3")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-denied-1",
        })
        assert r.status_code == 403, r.text
        assert "tender.read" in r.json()["detail"]
        # 鉴权失败不落执行行
        assert db.query(MCPExecution).filter(
            MCPExecution.tenant_id == tid).count() == 0

    def test_execute_invalid_params_logs_failed_execution(self, client, monkeypatch):
        """参数校验失败：HTTP 200 + success=False，落库 failed 行（审计可追）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h = self._setup(c, db, tok,
                             permissions=["mcp.read", "tender.read"],
                             code="mcpe2e4", name="租户E2E4", username="mcp_e2e4")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": 123},  # schema 要求 string
            "execution_id": "exec-bad-1",
        })
        assert r.status_code == 200, r.text
        assert r.json()["success"] is False

        row = db.query(MCPExecution).filter(
            MCPExecution.execution_id == "exec-bad-1").one()
        assert row.status == "failed"
        assert row.success is False
        # executor _log_failed_execution 以 ToolExecutionError 包装校验错误
        assert row.error_code == "ToolExecutionError"
        assert row.tool_version == "1.0.0"


# --------------------------------------------------------------------------- #
# 6. audit 面契约（仅坐标/统计 + 租户域隔离）
# --------------------------------------------------------------------------- #

class TestMcpAuditContract:

    _AUDIT_KEYS = {
        "execution_id", "status", "success", "tool_version", "token_count",
        "duration_ms", "started_at", "completed_at", "error_code",
    }

    def test_audit_surface_is_tenant_scoped_without_result_bodies(self, client, monkeypatch):
        """audit 面：同工具名的执行记录租户域隔离；响应仅坐标/统计无正文。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid_a = _setup_tenant(c, tok, "mcp-audit-a", "审计租户A")
        tid_b = _setup_tenant(c, tok, "mcp-audit-b", "审计租户B")
        user_a = _make_user(db, "mcp_audit_a", [tid_a])
        _bind_principal(db, user_a, tid_a, permissions=["mcp.read", "tender.read"])
        user_b = _make_user(db, "mcp_audit_b", [tid_b])
        _bind_principal(db, user_b, tid_b, permissions=["mcp.read"])
        # 两个租户登记同名工具（跨租户同名不碰撞，隔离由 tenant_id 保证）
        _make_tool(db, tid_a, "get_task_package", permission_required="tender.read")
        _make_tool(db, tid_b, "get_task_package", permission_required="tender.read")

        h_a = {**auth(login(c, "mcp_audit_a")), "X-Tenant-ID": str(tid_a)}
        r = c.post("/api/mcp/execute", headers=h_a, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-A"},
            "execution_id": "exec-audit-a",
        })
        assert r.status_code == 200, r.text

        r = c.get("/api/mcp/tools/get_task_package/audit", headers=h_a)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["tool_name"] == "get_task_package"
        assert body["total"] == 1
        entry = body["executions"][0]
        assert set(entry.keys()) == self._AUDIT_KEYS
        assert entry["execution_id"] == "exec-audit-a"
        assert entry["status"] == "success"
        assert entry["success"] is True
        assert entry["tool_version"] == "1.0.0"

        # 租户 B 同名工具：看不到租户 A 的执行记录（tenant 域隔离）
        h_b = {**auth(login(c, "mcp_audit_b")), "X-Tenant-ID": str(tid_b)}
        r = c.get("/api/mcp/tools/get_task_package/audit", headers=h_b)
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0
        assert r.json()["executions"] == []

        # 未登记工具 → 404
        r = c.get("/api/mcp/tools/ghost_tool/audit", headers=h_a)
        assert r.status_code == 404, r.text
