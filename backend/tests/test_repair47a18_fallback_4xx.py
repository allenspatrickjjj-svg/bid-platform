"""REPAIR-47A-18 —— 兜底 4xx 降级与异常回显收口。

## 本轮普查（AST，全 backend 非测试代码）

筛「``except Exception`` / 裸 ``except`` 处理器体内抛 4xx 且 detail 回显异常串」
的函数，命中 **14 处**：

    context_intelligence/api.py:91, 204     400  f"Failed to resolve/get ..."
    routers/agent_execution.py:787          400  f"Failed to build context: ..."
    routers/ai.py:627, 669                  400  （**他人未提交 WIP 文件，本轮不动**）
    routers/external_dispatch.py:399        400  str(exc)
    routers/knowledge_flywheel.py:36, 66    400  f"... failed: {e}"
    routers/knowledge_quality.py:44         400  f"Retrieval evaluation failed: ..."
    routers/mcp.py:231                      400  str(exc)
    routers/price_eval.py:143/169/193       400  str(exc)
    routers/v11.py:422                      404  str(exc)（get_tender）

## 为什么是缺陷

1. **语义错误**：``except Exception`` 把未预期缺陷（``TypeError`` / 数据库异常 /
   编程错误）报成"客户端错误"。调用方据此不会重试、不会报障。
2. **信息泄露**：``str(exc)`` 可能带出 SQL、表名、DSN、文件路径——与
   ``api_errors`` 的 500 脱敏红线同源，但走的是 4xx 通道，绕过了既有守卫
   （47A-17 的扫描只筛 500）。
3. **吞掉授权语义**：如 ``price_eval.curve_api`` 的 ``_authz`` 在 try 内，
   ``HTTPException(403)`` 被 ``except Exception`` 捕获后改写成 400——授权拒绝
   降级成参数错误。

## 修法（不改变已声明的业务语义）

- 已显式声明的域异常分支**原样保留**（如 ``ValueError → 404``、``PriceRuleError
  → 400``、``ResultPipelineError → 400``、``MCPError → 400``）——这是对外契约，
  不得因脱敏而收紧。
- 只把**兜底分支**改成「脱敏 500」或「委托 ``domain_error``」：
  业务校验仍 400、资源不存在仍 404、授权仍 403，未知异常一律 500
  （``api_errors`` 会给 5xx 显式 ``retryable: false``）。

## 隔离纪律（``tests/test_test_isolation.py`` 硬约束）

内存 SQLite + ``StaticPool`` + ``dependency_overrides[get_db]``；引擎变量名必须是
``tmp_engine``；``seed.SessionLocal`` 必须 monkeypatch。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rbac as rbac_service
import seed as seed_mod
import tenant as tenant_service
from auth import hash_password
from database import Base, get_db
from models import (
    LegacyUserMembership, Membership, Organization, Role, TenantUser, User,
)
from safe_errors import PUBLIC_INTERNAL_ERROR

import main as app_main

BACKEND = Path(__file__).resolve().parent.parent
SKIP_PARTS = {"__pycache__", "tests", "alembic", ".git", "node_modules"}

#: 允许保留「兜底 4xx + 回显」的位置。新增条目等于承认又开了一处，
#: 必须在此写明理由。
ALLOWED_BROAD_FALLBACK = {
    "routers/ai.py::approve_review": "该文件被其他会话未提交回改（APPLY-01C 回退），本轮禁止修改其 WIP",
    "routers/ai.py::reject_review": "同上",
}


# ----------------------------------------------------------------------
# §1 静态守卫：禁止新增「except Exception → 4xx + 回显异常串」
# ----------------------------------------------------------------------
def _echoes_exception(arg) -> bool:
    if arg is None:
        return False
    if isinstance(arg, ast.JoinedStr):
        for value in arg.values:
            if not isinstance(value, ast.FormattedValue):
                continue
            inner = value.value
            if isinstance(inner, ast.Call):
                if isinstance(inner.func, ast.Name) and inner.func.id == "str":
                    return True
            if isinstance(inner, ast.Name) and inner.id in ("e", "exc", "err"):
                return True
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) \
            and arg.func.id == "str":
        return True
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
        return _echoes_exception(arg.left) or _echoes_exception(arg.right)
    return False


def _is_broad(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    return isinstance(t, ast.Name) and t.id in ("Exception", "BaseException")


def _status_of(call: ast.Call):
    status = None
    if call.args and isinstance(call.args[0], ast.Constant):
        status = call.args[0].value
    for kw in call.keywords:
        if kw.arg == "status_code" and isinstance(kw.value, ast.Constant):
            status = kw.value.value
    return status


def _detail_of(call: ast.Call):
    detail = call.args[1] if len(call.args) > 1 else None
    for kw in call.keywords:
        if kw.arg == "detail":
            detail = kw.value
    return detail


def _broad_fallback_echoes(tree) -> list[str]:
    """返回 ``函数名:行号`` 列表：兜底 except 里抛 4xx 且回显异常串。"""
    hits = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for handler in ast.walk(fn):
            if not isinstance(handler, ast.ExceptHandler) or not _is_broad(handler):
                continue
            for node in ast.walk(handler):
                if not isinstance(node, ast.Call):
                    continue
                if not ast.unparse(node.func).endswith("HTTPException"):
                    continue
                status = _status_of(node)
                if isinstance(status, int) and 400 <= status < 500 \
                        and _echoes_exception(_detail_of(node)):
                    hits.append(f"{fn.name}:{node.lineno}")
    return hits


def _all_broad_fallback_sites() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in BACKEND.rglob("*.py"):
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        rel = path.relative_to(BACKEND).as_posix()
        for loc in _broad_fallback_echoes(tree):
            name = loc.split(":")[0]
            found[f"{rel}::{name}"] = loc
    return found


class TestNoBroadFallbackEcho:
    def test_no_new_broad_fallback_echo(self):
        found = _all_broad_fallback_sites()
        unexpected = sorted(set(found) - set(ALLOWED_BROAD_FALLBACK))
        assert not unexpected, (
            "以下函数重新出现「兜底 except → 4xx + 回显异常原文」"
            f"（应改为脱敏 500 或委托 domain_error）：{unexpected}")

    def test_allowlist_is_not_stale(self):
        found = _all_broad_fallback_sites()
        stale = sorted(set(ALLOWED_BROAD_FALLBACK) - set(found))
        assert not stale, f"ALLOWED_BROAD_FALLBACK 中以下条目已不存在，请删除：{stale}"

    def test_guard_self_check(self):
        """守卫自检：必须能抓到违规模板，否则零命中不可信。"""
        bad = ast.parse(
            'def f(db):\n'
            '    try:\n'
            '        go()\n'
            '    except Exception as e:\n'
            '        raise HTTPException(400, f"failed: {e}")\n'
        )
        assert _broad_fallback_echoes(bad) == ["f:5"], _broad_fallback_echoes(bad)

    def test_guard_accepts_typed_branches(self):
        """反向自检：显式域异常分支（非兜底）不该被误伤。"""
        good = ast.parse(
            'def f(db):\n'
            '    try:\n'
            '        go()\n'
            '    except PriceRuleError as e:\n'
            '        raise HTTPException(400, str(e))\n'
            '    except Exception as e:\n'
            '        raise internal_error(e, event="x")\n'
        )
        assert _broad_fallback_echoes(good) == []


# ----------------------------------------------------------------------
# §2 夹具（与 test_repair47a12_zero_coverage_gates.py 同构）
# ----------------------------------------------------------------------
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
    monkeypatch.setattr(seed_mod, "SessionLocal", TmpSession)
    seed_mod.ensure_default_users()
    rbac_service.ensure_system_rbac(db)
    app_main.app.dependency_overrides[get_db] = lambda: db
    with TestClient(app_main.app) as c:
        yield c, db
    app_main.app.dependency_overrides.pop(get_db, None)
    db.close()
    tmp_engine.dispose()


def _login(client):
    r = client.post("/api/auth/login",
                    json={"username": "admin", "password": "123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _admin(db):
    return db.query(User).filter(User.username == "admin").first()


def _setup_tenant(db, code, perms, role_code="r47a18"):
    tenant = tenant_service.create_tenant(db, code, f"租户{code}")
    principal = TenantUser(tenant_id=tenant.id, username=f"u-{code}",
                           name="u", password_hash=hash_password("pw"),
                           status="active")
    db.add(principal)
    db.commit()
    db.refresh(principal)

    admin = _admin(db)
    membership = (db.query(LegacyUserMembership)
                  .filter(LegacyUserMembership.user_id == admin.id,
                          LegacyUserMembership.tenant_id == tenant.id)
                  .first())
    if membership is None:
        membership = LegacyUserMembership(user_id=admin.id,
                                          tenant_id=tenant.id,
                                          role_code="member")
        db.add(membership)
    membership.tenant_user_id = principal.id
    db.commit()

    org = Organization(tenant_id=tenant.id, code=f"org-{tenant.id}", name="org")
    db.add(org)
    db.commit()
    db.refresh(org)
    role = Role(tenant_id=tenant.id, code=role_code, name=role_code, is_system=False)
    db.add(role)
    db.commit()
    db.refresh(role)
    for code_ in perms:
        rbac_service.assign_permission_to_role(db, role.id, code_)
    db.add(Membership(tenant_id=tenant.id, organization_id=org.id,
                      user_id=principal.id, role_code=role_code))
    db.commit()
    return tenant


def _assert_sanitized_500(resp):
    assert resp.status_code == 500, f"未知异常应为 500，实得 {resp.status_code}: {resp.text}"
    body = resp.json()
    assert body.get("detail") == PUBLIC_INTERNAL_ERROR, body
    text = resp.text
    for marker in ("DSN", "postgresql://", "SELECT", "Traceback", "boom"):
        assert marker not in text, f"500 响应回显了内部信息 {marker}: {text}"


# ----------------------------------------------------------------------
# §3 context_intelligence：resolve / explain 兜底
# ----------------------------------------------------------------------
class TestContextApiFallback:
    SITE = "context_intelligence.api"

    def _boom_resolver(self, monkeypatch, exc):
        import context_intelligence.api as ctx_api

        class _Resolver:
            def __init__(self, *a, **k):
                pass

            def resolve_project_context(self, *a, **k):
                raise exc

        monkeypatch.setattr(ctx_api, "ContextResolver", _Resolver)
        monkeypatch.setattr(
            ctx_api.ContextPermissionFilter, "validate_project_access",
            lambda *a, **k: None)

    def test_unknown_exception_is_sanitized_500(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "ctx-500", ["project.read"])
        self._boom_resolver(monkeypatch, RuntimeError(
            "boom DSN postgresql://u:p@h/db SELECT * FROM t"))
        r = c.get(f"/api/context/projects/1",
                  headers={**_login(c), "X-Tenant-ID": str(tenant.id)})
        _assert_sanitized_500(r)

    def test_permission_error_is_403_not_400(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "ctx-403", ["project.read"])
        self._boom_resolver(monkeypatch, PermissionError("无权访问该项目上下文"))
        r = c.get("/api/context/projects/1",
                  headers={**_login(c), "X-Tenant-ID": str(tenant.id)})
        assert r.status_code == 403, r.text
        assert "无权访问该项目上下文" in r.text

    def test_business_value_error_keeps_400(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "ctx-400", ["project.read"])
        self._boom_resolver(monkeypatch, ValueError("capabilities 含未知项"))
        r = c.get("/api/context/projects/1",
                  headers={**_login(c), "X-Tenant-ID": str(tenant.id)})
        assert r.status_code == 400, r.text
        assert "capabilities 含未知项" in r.text


# ----------------------------------------------------------------------
# §4 price_eval：curve / export 兜底（含授权不得被吞成 400）
# ----------------------------------------------------------------------
class TestPriceEvalFallback:
    def _hdr(self, c, tenant):
        return {**_login(c), "X-Tenant-ID": str(tenant.id)}

    def test_curve_unknown_exception_is_sanitized_500(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "px-500", ["project.read"])
        import routers.price_eval as pe_api
        monkeypatch.setattr(
            pe_api.px, "compute_curve",
            lambda *a, **k: (_ for _ in ()).throw(
                RuntimeError("boom SELECT * FROM secret")))
        r = c.post("/api/price-eval/curve", json={}, headers=self._hdr(c, tenant))
        _assert_sanitized_500(r)

    def test_curve_price_rule_error_keeps_400(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "px-400", ["project.read"])
        import routers.price_eval as pe_api

        def _raise(*a, **k):
            raise pe_api.pe.PriceRuleError("range_low 必须小于 range_high")

        monkeypatch.setattr(pe_api.px, "compute_curve", _raise)
        r = c.post("/api/price-eval/curve", json={}, headers=self._hdr(c, tenant))
        assert r.status_code == 400, r.text
        assert "range_low 必须小于 range_high" in r.text

    def test_curve_authorization_is_not_downgraded(self, client):
        """``_authz`` 在 try 内：授权拒绝曾被 ``except Exception`` 改成 400。"""
        c, db = client
        tenant = _setup_tenant(db, "px-403", [])       # 零权限
        r = c.post("/api/price-eval/curve", json={}, headers=self._hdr(c, tenant))
        assert r.status_code == 403, f"授权拒绝被降级为 {r.status_code}: {r.text}"

    def test_export_xlsx_unknown_exception_is_sanitized_500(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "px-xlsx", ["project.read"])
        import routers.price_eval as pe_api
        monkeypatch.setattr(
            pe_api.px, "build_xlsx",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom SELECT 1")))
        r = c.post("/api/price-eval/projects/1/export.xlsx", json={},
                   headers=self._hdr(c, tenant))
        _assert_sanitized_500(r)


# ----------------------------------------------------------------------
# §5 knowledge flywheel / quality
# ----------------------------------------------------------------------
class TestKnowledgeFallback:
    """``routers/knowledge_flywheel.py`` / ``routers/knowledge_quality.py`` 是**孤儿模块**。

    实测（本轮）：两者都**无法导入** ——
      - ``knowledge_flywheel.py``：``from auth import require_permission``，
        该符号不存在（``auth.py`` 无此定义）；
      - ``knowledge_quality.py``：``from security import ...``，**根本没有
        ``security`` 模块**。
    且 ``main.py`` 未挂载、全仓无任何导入方 → 本轮对它们的两处兜底修复
    **只能静态成立，无法取得 HTTP 凭证**。这里把这个事实钉成断言，
    避免后续把"改了死代码"当成"修好了线上行为"。
    """

    DEAD = {
        "routers/knowledge_flywheel.py": "auth 无 require_permission",
        "routers/knowledge_quality.py": "无 security 模块",
    }

    @pytest.mark.parametrize("rel", sorted(DEAD))
    def test_module_is_not_importable(self, rel):
        import importlib

        mod_name = rel.removesuffix(".py").replace("/", ".")
        with pytest.raises((ImportError, ModuleNotFoundError)):
            importlib.import_module(mod_name)

    @pytest.mark.parametrize("rel", sorted(DEAD))
    def test_module_is_not_mounted(self, rel):
        """未挂载是"孤儿"的判据；一旦被挂载，本测试变红提醒补 HTTP 覆盖。"""
        src = (BACKEND / "main.py").read_text(encoding="utf-8")
        stem = rel.split("/")[-1].removesuffix(".py")
        assert stem not in src, (
            f"{rel} 已被 main.py 引用：请补真实 HTTP 用例后删除本断言")

    def test_fallback_now_sanitizes_in_source(self):
        """虽然是死代码，兜底也不得再写成 4xx + 回显（守卫的补充说明）。"""
        for rel in self.DEAD:
            src = (BACKEND / rel).read_text(encoding="utf-8")
            assert ("internal_error(" in src or "domain_error(" in src), (
                f"{rel} 的兜底未改为统一映射（脱敏 500）")
            for bad in ('400, detail=f"Feedback failed',
                        '400, detail=f"Experience extraction failed',
                        '400, detail=f"Retrieval evaluation failed'):
                assert bad not in src, f"{rel} 仍保留回显式 400：{bad}"


# ----------------------------------------------------------------------
# §6 mcp execute：作用域 403 / 工具业务 400 / 未知 500
# ----------------------------------------------------------------------
class TestMcpExecuteFallback:
    def _call(self, c, tenant, monkeypatch, exc):
        import routers.mcp as mcp_api

        class _Registry:
            def __init__(self, *a, **k):
                pass

            def get_tool(self, name):
                return {"tool_name": name}

        class _Executor:
            def __init__(self, *a, **k):
                pass

            def execute_tool(self, **kwargs):
                raise exc

        monkeypatch.setattr(mcp_api, "ToolRegistry", _Registry)
        monkeypatch.setattr(mcp_api, "ToolExecutor", _Executor)
        monkeypatch.setattr(mcp_api, "_audit", lambda *a, **k: None)
        return c.post("/api/mcp/execute",
                      json={"tool_name": "get_task_package", "params": {}},
                      headers={**_login(c), "X-Tenant-ID": str(tenant.id)})

    def test_unknown_is_sanitized_500(self, client, monkeypatch):
        c, db = client
        tenant = _setup_tenant(db, "mcp-500", ["mcp.read"])
        r = self._call(c, tenant, monkeypatch, RuntimeError("boom SELECT 1"))
        _assert_sanitized_500(r)

    def test_scope_error_is_403(self, client, monkeypatch):
        from mcp_tools import MCPScopeError
        c, db = client
        tenant = _setup_tenant(db, "mcp-403", ["mcp.read"])
        r = self._call(c, tenant, monkeypatch, MCPScopeError("越权取数"))
        assert r.status_code == 403, r.text

    def test_declared_mcp_error_keeps_400(self, client, monkeypatch):
        from mcp_tools import MCPError
        c, db = client
        tenant = _setup_tenant(db, "mcp-400", ["mcp.read"])
        r = self._call(c, tenant, monkeypatch, MCPError("参数缺少 tender_id"))
        assert r.status_code == 400, r.text
        assert "参数缺少 tender_id" in r.text
