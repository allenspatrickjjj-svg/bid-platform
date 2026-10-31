"""Wave2 C-5.8 — Tool Version Permission 分级契约测试（D-17 裁决落地）。

锁定「同一工具的不同版本可要求不同权限」这一不变量的可执行证据：

A. 服务层（ToolRegistry）
   - 版本级权限为 NULL = **显式继承**工具级权限（非跳过检查）；
   - 版本级权限给定 → 覆盖工具级，并成为执行期生效权限；
   - 登记期 fail closed：未知 / 空白 / 非字符串权限码一律拒绝，
     且**不产生版本行**（防「登记成功但永久 403」的静默失效）；
   - 生效权限解析按「本次执行将记录的版本」（latest 非弃用）对齐；
     latest 被弃用 → 回退到次新版本的权限语义。
B. HTTP 层
   - POST versions 携带 permission_required → 200 且原样回显；
   - 未知权限码 → **400**（不得被 ValueError 分支误映射为 409 重复版本）；
   - 重复版本 → 409 语义不变；
   - GET versions / marketplace 投影新增字段（additive，null = 继承）；
   - 登记仍受 mcp.manage 约束（缺权 403）。
C. 执行期（ToolExecutor，经 POST /api/mcp/execute）
   - 用户持工具级权限但缺版本级权限 → 403（版本级优先，收紧成立）；
   - 补授版本级权限后同一工具可执行（非永久锁死）；
   - 无版本行（存量工具）→ 工具级权限照旧生效（向后兼容）；
   - 执行行记录的 tool_version 与权限判定所用版本同一坐标。

夹具范式与 tests/test_mcp_tool_dependency_contract.py 一致：内存 SQLite +
StaticPool + monkeypatch seed.SessionLocal，绝不触碰真实库。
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
from mcp_runtime.tools import UnknownPermissionError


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
# 测试装置（镜像 test_mcp_tool_dependency_contract.py）
# --------------------------------------------------------------------------- #

def _make_user(db, username: str, tenant_ids: list[int]) -> User:
    user = User(username=username, name=username, role="member",
                title="契约测试", password_hash=hash_password("123456"))
    db.add(user)
    for tid in tenant_ids:
        db.add(LegacyUserMembership(user=user, tenant_id=tid, role_code="member"))
    db.commit()
    return user


def _get_or_create_org(db, tenant_id: int) -> Organization:
    org = db.query(Organization).filter(Organization.tenant_id == tenant_id).first()
    if org is None:
        org = Organization(tenant_id=tenant_id, code=f"org-{tenant_id}",
                           name=f"组织{tenant_id}")
        db.add(org)
        db.flush()
    return org


def _bind_principal(db, user: User, tenant_id: int, *,
                    permissions: list[str]) -> TenantUser:
    """显式绑定身份桥 + 经租户自定义角色授予权限（禁按名/数字猜）。"""
    rbac_service.ensure_system_rbac(db)
    org = _get_or_create_org(db, tenant_id)
    role_code = f"ver-{user.username}"

    tu = (db.query(TenantUser)
          .filter(TenantUser.tenant_id == tenant_id,
                  TenantUser.username == f"{user.username}#t{tenant_id}")
          .first())
    if tu is None:
        tu = TenantUser(tenant_id=tenant_id,
                        username=f"{user.username}#t{tenant_id}",
                        name=user.username, password_hash=hash_password("123456"),
                        status="active", title="版本权限契约测试")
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
        role = rbac_service.create_role(db, tenant_id, role_code, "版本权限契约角色")
    for code in permissions:
        try:
            rbac_service.assign_permission_to_role(db, role.id, code)
        except rbac_service.RbacError:
            pass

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
    ToolRegistry(db, tenant_id).register_tool(
        tool_name=tool_name,
        display_name=f"工具{tool_name}",
        description="版本权限契约测试工具",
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
    tu = _bind_principal(db, user, tid, permissions=permissions)
    h = {**auth(login(c, username)), "X-Tenant-ID": str(tid)}
    return tid, h, tu, user


# --------------------------------------------------------------------------- #
# A. 服务层
# --------------------------------------------------------------------------- #
class TestVersionPermissionService:

    def test_null_version_permission_inherits_tool_level(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp1", "租户VP1")
        _make_tool(db, tid, "vp_tool", permission_required="tender.read")
        registry = ToolRegistry(db, tid)

        row = registry.register_version("vp_tool", "1.0.0", "baseline")

        tool = registry.get_tool("vp_tool")
        assert row.permission_required is None
        assert registry.effective_permission(tool, row) == "tender.read"
        assert registry.resolve_effective_permission("vp_tool") == "tender.read"

    def test_version_permission_overrides_tool_level(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp2", "租户VP2")
        _make_tool(db, tid, "vp_tool", permission_required="tender.read")
        registry = ToolRegistry(db, tid)

        registry.register_version("vp_tool", "1.0.0", "baseline")
        row = registry.register_version("vp_tool", "2.0.0", "stricter",
                                        permission_required="mcp.manage")

        tool = registry.get_tool("vp_tool")
        assert row.permission_required == "mcp.manage"
        assert registry.effective_permission(tool, row) == "mcp.manage"
        # latest 解析与执行期记录坐标一致
        assert registry.resolve_effective_permission("vp_tool") == "mcp.manage"

    def test_unknown_permission_code_rejected_without_row(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp3", "租户VP3")
        _make_tool(db, tid, "vp_tool")
        registry = ToolRegistry(db, tid)

        with pytest.raises(UnknownPermissionError) as exc:
            registry.register_version("vp_tool", "9.9.9", "typo",
                                      permission_required="no.such.permission")
        assert "no.such.permission" in str(exc.value)
        # fail closed：不得留下版本行（否则「登记成功但永久 403」）
        assert registry.list_versions("vp_tool") == []

    def test_blank_permission_code_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp4", "租户VP4")
        _make_tool(db, tid, "vp_tool")
        with pytest.raises(UnknownPermissionError):
            ToolRegistry(db, tid).register_version(
                "vp_tool", "1.0.1", "blank", permission_required="   ")
        assert ToolRegistry(db, tid).list_versions("vp_tool") == []

    def test_non_string_permission_rejected(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp5", "租户VP5")
        _make_tool(db, tid, "vp_tool")
        with pytest.raises(UnknownPermissionError):
            ToolRegistry(db, tid).register_version(
                "vp_tool", "1.0.2", "int", permission_required=123)  # type: ignore[arg-type]

    def test_effective_permission_without_version_row(self, client, monkeypatch):
        """无版本行（存量工具）→ 工具级权限兜底。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp6", "租户VP6")
        _make_tool(db, tid, "vp_tool", permission_required="mcp.read")
        registry = ToolRegistry(db, tid)

        tool = registry.get_tool("vp_tool")
        assert registry.effective_permission(tool, None) == "mcp.read"
        assert registry.resolve_effective_permission("vp_tool") == "mcp.read"

    def test_resolve_by_explicit_version_label(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp7", "租户VP7")
        _make_tool(db, tid, "vp_tool", permission_required="tender.read")
        registry = ToolRegistry(db, tid)
        registry.register_version("vp_tool", "1.0.0", "baseline")
        registry.register_version("vp_tool", "2.0.0", "strict",
                                  permission_required="mcp.manage")

        assert registry.resolve_effective_permission("vp_tool", "1.0.0") == "tender.read"
        assert registry.resolve_effective_permission("vp_tool", "2.0.0") == "mcp.manage"
        assert registry.resolve_effective_permission("vp_tool") == "mcp.manage"

    def test_resolve_unknown_tool_or_version_returns_none(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp8", "租户VP8")
        _make_tool(db, tid, "vp_tool")
        registry = ToolRegistry(db, tid)
        registry.register_version("vp_tool", "1.0.0", "baseline")

        assert registry.resolve_effective_permission("no_such_tool") is None
        assert registry.resolve_effective_permission("vp_tool", "9.9.9") is None

    def test_deprecated_latest_version_falls_back(self, client, monkeypatch):
        """latest 弃用 → 回退到次新版本；该版本权限为 NULL 时继承工具级。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid = create_tenant(c, tok, "vp9", "租户VP9")
        _make_tool(db, tid, "vp_tool", permission_required="tender.read")
        registry = ToolRegistry(db, tid)
        registry.register_version("vp_tool", "1.0.0", "baseline")
        registry.register_version("vp_tool", "2.0.0", "strict",
                                  permission_required="mcp.manage")
        registry.deprecate_version("vp_tool", "2.0.0")

        assert registry.resolve_effective_permission("vp_tool") == "tender.read"


# --------------------------------------------------------------------------- #
# B. HTTP 层
# --------------------------------------------------------------------------- #
class TestVersionPermissionHTTP:

    def test_post_version_with_permission_echoes_field(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                              code="vh1", name="租户VH1", username="vh1user")
        _make_tool(db, tid, "vh_tool", permission_required="mcp.read")

        r = c.post("/api/mcp/tools/vh_tool/versions", headers=h, json={
            "version": "2.0.0", "changelog": "strict",
            "permission_required": "mcp.manage"})
        assert r.status_code == 200, r.text
        assert r.json()["permission_required"] == "mcp.manage"

    def test_post_version_unknown_permission_400_not_409(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                              code="vh2", name="租户VH2", username="vh2user")
        _make_tool(db, tid, "vh_tool")

        r = c.post("/api/mcp/tools/vh_tool/versions", headers=h, json={
            "version": "3.0.0", "permission_required": "ghost.permission"})
        assert r.status_code == 400, r.text
        assert "ghost.permission" in r.json()["detail"]
        # 未落行
        assert ToolRegistry(db, tid).list_versions("vh_tool") == []

    def test_post_duplicate_version_still_409(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                              code="vh3", name="租户VH3", username="vh3user")
        _make_tool(db, tid, "vh_tool")

        first = c.post("/api/mcp/tools/vh_tool/versions", headers=h,
                       json={"version": "1.0.0"})
        assert first.status_code == 200, first.text
        second = c.post("/api/mcp/tools/vh_tool/versions", headers=h,
                        json={"version": "1.0.0"})
        assert second.status_code == 409, second.text

    def test_get_versions_projection_includes_permissions(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                              code="vh4", name="租户VH4", username="vh4user")
        _make_tool(db, tid, "vh_tool", permission_required="mcp.read")
        registry = ToolRegistry(db, tid)
        registry.register_version("vh_tool", "1.0.0", "baseline")
        registry.register_version("vh_tool", "2.0.0", "strict",
                                  permission_required="mcp.manage")

        r = c.get("/api/mcp/tools/vh_tool/versions", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["latest_version"] == "2.0.0"
        assert body["effective_permission"] == "mcp.manage"
        by_version = {v["version"]: v["permission_required"] for v in body["versions"]}
        assert by_version == {"1.0.0": None, "2.0.0": "mcp.manage"}

    def test_marketplace_projection_includes_effective_permission(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read", "mcp.manage"],
                              code="vh5", name="租户VH5", username="vh5user")
        _make_tool(db, tid, "vh_tool", permission_required="mcp.read")
        ToolRegistry(db, tid).register_version("vh_tool", "2.0.0", "strict",
                                               permission_required="mcp.manage")

        r = c.get("/api/mcp/marketplace", headers=h)
        assert r.status_code == 200, r.text
        entry = next(t for t in r.json()["tools"] if t["tool_name"] == "vh_tool")
        assert entry["permission_required"] == "mcp.read"
        assert entry["effective_permission"] == "mcp.manage"
        assert entry["latest_version_permission"] == "mcp.manage"

    def test_register_version_requires_mcp_manage(self, client, monkeypatch):
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(c, db, tok, permissions=["mcp.read"],
                              code="vh6", name="租户VH6", username="vh6user")
        _make_tool(db, tid, "vh_tool")

        r = c.post("/api/mcp/tools/vh_tool/versions", headers=h,
                   json={"version": "1.0.0"})
        assert r.status_code == 403, r.text


# --------------------------------------------------------------------------- #
# C. 执行期
# --------------------------------------------------------------------------- #
class TestVersionPermissionExecution:

    def test_version_permission_tightens_execution(self, client, monkeypatch):
        """用户持工具级权限、缺版本级权限 → 403（版本级优先，收紧成立）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(
            c, db, tok,
            permissions=["mcp.read", "tender.read"],
            code="ve1", name="租户VE1", username="ve1user")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")
        ToolRegistry(db, tid).register_version("get_task_package", "2.0.0",
                                               "strict",
                                               permission_required="mcp.manage")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package",
            "params": {"task_id": "T-1"},
            "execution_id": "exec-ve1"})
        assert r.status_code == 403, r.text
        assert "mcp.manage" in r.json()["detail"]
        # 被拒执行不产生成功执行行
        assert db.query(MCPExecution).filter(
            MCPExecution.tenant_id == tid,
            MCPExecution.success.is_(True)).count() == 0

    def test_granting_version_permission_restores_execution(self, client, monkeypatch):
        """补授版本级权限后同一工具可执行（非永久锁死）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, tu, user = _setup(
            c, db, tok,
            permissions=["mcp.read", "tender.read"],
            code="ve2", name="租户VE2", username="ve2user")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")
        ToolRegistry(db, tid).register_version("get_task_package", "2.0.0",
                                               "strict",
                                               permission_required="mcp.manage")

        denied = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-ve2a"})
        assert denied.status_code == 403, denied.text

        # 显式补授（测试装置：租户自定义角色 + mcp.manage）
        _bind_principal(db, user, tid,
                        permissions=["mcp.read", "tender.read", "mcp.manage"])
        allowed = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-ve2b"})
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["success"] is True

    def test_tool_level_permission_still_governs_without_version_permission(
            self, client, monkeypatch):
        """版本级为 NULL → 工具级生效（向后兼容，零行为变化）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(
            c, db, tok,
            permissions=["mcp.read", "tender.read"],
            code="ve3", name="租户VE3", username="ve3user")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")
        ToolRegistry(db, tid).register_version("get_task_package", "1.1.0",
                                               "no stricter permission")

        ok = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-ve3"})
        assert ok.status_code == 200, ok.text
        assert ok.json()["success"] is True

    def test_execution_records_same_version_coordinate(self, client, monkeypatch):
        """执行行记录的 tool_version = 权限判定所用版本（同一坐标）。"""
        c, db = client
        tok = bootstrap_platform_admin(c, monkeypatch)
        tid, h, _, _ = _setup(
            c, db, tok,
            permissions=["mcp.read", "tender.read", "mcp.manage"],
            code="ve4", name="租户VE4", username="ve4user")
        _make_tool(db, tid, "get_task_package", permission_required="tender.read")
        ToolRegistry(db, tid).register_version("get_task_package", "2.5.0",
                                               "strict",
                                               permission_required="mcp.manage")

        r = c.post("/api/mcp/execute", headers=h, json={
            "tool_name": "get_task_package", "params": {"task_id": "T-1"},
            "execution_id": "exec-ve4"})
        assert r.status_code == 200, r.text

        row = (db.query(MCPExecution)
               .filter(MCPExecution.tenant_id == tid,
                       MCPExecution.execution_id == "exec-ve4")
               .first())
        assert row is not None
        assert row.tool_version == "2.5.0"
        assert ToolRegistry(db, tid).resolve_effective_permission(
            "get_task_package", row.tool_version) == "mcp.manage"
