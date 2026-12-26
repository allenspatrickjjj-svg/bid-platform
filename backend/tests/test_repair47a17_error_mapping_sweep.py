"""REPAIR-47A-17 —— 域异常映射收口与 500 脱敏守卫。

## 本轮普查结果（AST，全 backend 非测试代码）

- **28 处** ``raise HTTPException(status_code=500, detail=f"...{str(e)}")``
  （或位置参数 ``HTTPException(500, str(exc))``）把**服务层异常原文**回显给客户端。
  违反 ``api_errors`` 既定红线：500 不得包含 SQL / DSN / 堆栈 / 路径。
- 其中 **7 个 router 各自复制**了一份 ``_err``：

```python
if isinstance(exc, LookupError): return HTTPException(404, str(exc))
if isinstance(exc, ValueError):  return HTTPException(400, str(exc))
return HTTPException(500, str(exc))
```

``PermissionError`` 继承 ``OSError``、**不是** ``ValueError`` 子类，所以
"无权访问 / 跨租户"这类**确定性授权失败**直接落进兜底分支变成 500。
本仓库服务层大量使用 ``raise PermissionError(...)``（bid_knowledge_service /
context_intelligence.permission / agent_optimization / execution_runtime …），
因此这条路径真实可达，不需要构造特殊输入。

本文件锁定修后契约：域异常按语义映射、兜底 500 恒脱敏、且不得再出现
"手写 500 + 异常字符串"的复制品。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from router_errors import domain_error
from safe_errors import PUBLIC_INTERNAL_ERROR

BACKEND = Path(__file__).resolve().parent.parent
SKIP_PARTS = {"__pycache__", "tests", "alembic", ".git", "node_modules"}


# ----------------------------------------------------------------------
# §1 授权拒绝不得变成 500
# ----------------------------------------------------------------------
class TestAuthorizationMapping:
    def test_permission_error_is_403(self):
        """服务层 PermissionError → 403（修前是 500 + 原文回显）。"""
        e = domain_error(PermissionError("无权创建知识资产"))
        assert isinstance(e, HTTPException)
        assert e.status_code == 403, (
            f"PermissionError 被映射为 {e.status_code}；PermissionError 继承 OSError，"
            "不是 ValueError 子类，必须显式分支到 403")
        assert "无权创建知识资产" in str(e.detail)

    def test_rbac_permission_denied_is_403(self):
        from rbac import PermissionDeniedError
        assert domain_error(PermissionDeniedError("缺少 knowledge.approve")).status_code == 403

    def test_identity_not_bound_is_403(self):
        from identity_bridge import IdentityNotBoundError
        assert domain_error(IdentityNotBoundError("未绑定身份主体")).status_code == 403

    def test_human_principal_required_is_401(self):
        from result_pipeline import HumanPrincipalRequiredError
        assert domain_error(HumanPrincipalRequiredError("需要真人主体")).status_code == 401

    def test_permission_error_does_not_leak_via_500(self):
        e = domain_error(PermissionError("x"))
        assert e.status_code != 500


# ----------------------------------------------------------------------
# §2 资源定位与入参
# ----------------------------------------------------------------------
class TestLookupAndValidation:
    def test_cross_tenant_is_404(self):
        from enterprise import CrossTenantError
        assert domain_error(CrossTenantError("跨租户")).status_code == 404

    def test_knowledge_trace_reference_is_404(self):
        """基类是 Exception（既非 ValueError 也非 LookupError），必须显式映射。"""
        from knowledge_traceability import KnowledgeTraceReferenceError
        assert domain_error(KnowledgeTraceReferenceError("资产不存在/无权限")).status_code == 404

    def test_lookup_error_is_404(self):
        assert domain_error(KeyError("k")).status_code == 404

    def test_value_error_is_400(self):
        assert domain_error(ValueError("非法状态流转")).status_code == 400

    def test_http_exception_passes_through_unchanged(self):
        orig = HTTPException(409, "冲突")
        assert domain_error(orig) is orig


# ----------------------------------------------------------------------
# §3 兜底 500 必须脱敏
# ----------------------------------------------------------------------
class TestInternalIsSanitized:
    @pytest.mark.parametrize("exc", [
        RuntimeError("DSN postgresql://u:p@h/db select * from t"),
        TypeError("unsupported operand"),
        AttributeError("'NoneType' object has no attribute 'id'"),
        ZeroDivisionError("division by zero"),
    ])
    def test_unknown_exception_detail_is_fixed_text(self, exc):
        e = domain_error(exc)
        assert e.status_code == 500
        assert e.detail == PUBLIC_INTERNAL_ERROR, (
            f"500 正文回显了异常原文：{e.detail!r}")
        for marker in ("postgresql://", "select *", "NoneType", "division"):
            assert marker not in str(e.detail)


# ----------------------------------------------------------------------
# §4 静态守卫：不得再有"手写 500 + 异常字符串"
# ----------------------------------------------------------------------
def _is_500_call(node: ast.Call) -> bool:
    fn = ast.unparse(node.func)
    if not fn.endswith("HTTPException"):
        return False
    if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 500:
        return True
    for kw in node.keywords:
        if kw.arg == "status_code":
            v = kw.value
            if isinstance(v, ast.Constant) and v.value == 500:
                return True
            if isinstance(v, ast.Attribute) and "500" in v.attr:
                return True
    return False


def _detail_arg(node: ast.Call):
    for kw in node.keywords:
        if kw.arg == "detail":
            return kw.value
    if len(node.args) >= 2:
        return node.args[1]
    return None


def _echoes_exception(arg) -> bool:
    """detail 是否拼接了异常对象（f"{str(e)}" / f"{e}" / str(exc)）。"""
    if arg is None:
        return False
    if isinstance(arg, ast.JoinedStr):
        for v in arg.values:
            if isinstance(v, ast.FormattedValue):
                src = ast.unparse(v.value)
                if src.startswith("str(") or src in ("e", "exc", "err", "error"):
                    return True
        return False
    src = ast.unparse(arg)
    return src.startswith("str(")


def _leak_sites():
    hits = []
    for p in BACKEND.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        if p.name == "safe_errors.py":     # 返回固定常量 PUBLIC_INTERNAL_ERROR，合规
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_500_call(node):
                if _echoes_exception(_detail_arg(node)):
                    hits.append(f"{p.relative_to(BACKEND)}:{node.lineno}")
    return hits


class TestNoExceptionEchoIn500:
    def test_no_500_echoes_exception_text(self):
        hits = _leak_sites()
        assert not hits, (
            "以下位置在 500 响应里回显异常字符串（违反脱敏红线）：\n  "
            + "\n  ".join(hits))

    def test_scanner_self_check(self):
        """工具自检：扫描器必须能识别出已知违规样例，否则"零命中"没有意义。"""
        sample = ast.parse(
            'def f(exc):\n'
            '    raise HTTPException(status_code=500, detail=f"x: {str(exc)}")\n'
        )
        found = [n for n in ast.walk(sample)
                 if isinstance(n, ast.Call) and _is_500_call(n)
                 and _echoes_exception(_detail_arg(n))]
        assert len(found) == 1, "扫描器未能识别违规样例，零命中结论不可信"


# ----------------------------------------------------------------------
# §4b 静态守卫：禁止重新出现"无 PermissionError 分支的三段式复制"
# ----------------------------------------------------------------------
#: 视为"授权语义已被处理"的调用名。两条合法路径：
#:   1) 本函数自己写了 ``isinstance(exc, PermissionError)`` 分支；
#:   2) 委托 ``authorization_status()`` / ``domain_error()``（统一映射器内部
#:      已按"rbac / identity_bridge / 内置 PermissionError"三条独立分支判定）。
#: 守卫只关心**意图**（授权拒绝不得落进 500），不规定实现形态。
AUTH_DELEGATES = frozenset({"authorization_status", "domain_error"})


def _analyze_mapper_fn(fn):
    """抽取单个函数体内的异常分支特征，供守卫与自检共用。"""
    exc_types, codes, delegates = set(), set(), set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            fname = ast.unparse(node.func)
            if fname == "isinstance" and len(node.args) >= 2:
                for a in node.args[1:]:
                    if isinstance(a, ast.Name):
                        exc_types.add(a.id)
            if fname.rsplit(".", 1)[-1] in AUTH_DELEGATES:
                delegates.add(fname.rsplit(".", 1)[-1])
            if fname.endswith("HTTPException"):
                if node.args and isinstance(node.args[0], ast.Constant):
                    codes.add(node.args[0].value)
                for kw in node.keywords:
                    if kw.arg == "status_code":
                        v = kw.value
                        if isinstance(v, ast.Constant):
                            codes.add(v.value)
                        elif isinstance(v, ast.Attribute):
                            codes.add(v.attr)
    has_500 = any(
        (c == 500) or (isinstance(c, str) and "500" in c) for c in codes
    )
    return exc_types, codes, delegates, has_500


def _is_broken_mapper(fn) -> bool:
    exc_types, _codes, delegates, has_500 = _analyze_mapper_fn(fn)
    three_part = (
        "LookupError" in exc_types
        and "ValueError" in exc_types
        and has_500
    )
    authorized = "PermissionError" in exc_types or bool(delegates & AUTH_DELEGATES)
    return three_part and not authorized


def _broken_mapper_copies():
    """找出形如 LookupError→404 / ValueError→400 / else 500、**却没有**
    任何授权分支（既无 PermissionError 判定，也未委托统一映射器）的函数
    —— 正是本轮修掉的那个复制模板。

    ``router_errors`` 自身不在此列（它按模块精确解析，且含 PermissionError 分支）；
    ``workspace._err`` / ``flywheel._err`` / ``proposal_generation._map_error``
    等域内映射器各有自己的完整分支，若缺授权判定也会被这条守卫抓出。
    """
    hits = []
    for p in BACKEND.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if _is_broken_mapper(fn):
                hits.append(f"{p.relative_to(BACKEND)}:{fn.lineno}:{fn.name}")
    return hits


class TestNoBrokenMapperCopies:
    #: 允许保留手写「404/400/兜底」三段式的**唯一**位置，必须写明为什么不能
    #: 整体委托 ``domain_error``。新增条目等于承认又开了一处复制，必须在此留痕。
    ALLOWED_HAND_WRITTEN = {
        "routers/quality_governance_api.py::_err": (
            "该模块的兜底语义必须保留两个业务码：SQLAlchemyError→503 "
            "QUALITY_REMEDIATION_STORAGE_UNAVAILABLE、其余→500 "
            "QUALITY_GOVERNANCE_ERROR。整体换成 domain_error 会把 503 降级成 500 "
            "并丢掉业务码（违反 REPAIR-47A-17 第 7 条）。已插入 "
            "authorization_status() 前置分支保证授权拒绝不落进 500。"
        ),
    }

    def test_no_three_part_mapper_without_permission_branch(self):
        hits = _broken_mapper_copies()
        assert not hits, (
            "以下函数重新出现了「LookupError→404 / ValueError→400 / else 500」"
            "且没有任何授权分支的复制模板（PermissionError 继承 OSError，"
            "会漏进 500）：\n  " + "\n  ".join(hits))

    def test_no_new_hand_written_mapper_appears(self):
        """普查：三段式手写映射器的数量必须恒等于已登记集合。

        这条比上一条更严——即使新复制品**恰好**加了授权分支（所以上一条不报），
        只要它是一份新的手写 404/400/兜底，仍然要被这条拦下，逼作者要么委托
        ``domain_error``，要么在 ``ALLOWED_HAND_WRITTEN`` 里写明不能委托的理由。
        """
        found = set()
        for p in BACKEND.rglob("*.py"):
            if any(part in SKIP_PARTS for part in p.parts):
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                exc_types, _codes, _delegates, has_500 = _analyze_mapper_fn(fn)
                if ("LookupError" in exc_types and "ValueError" in exc_types
                        and has_500):
                    found.add(f"{p.relative_to(BACKEND).as_posix()}::{fn.name}")
        unexpected = sorted(found - set(self.ALLOWED_HAND_WRITTEN))
        assert not unexpected, (
            "出现了新的手写「LookupError→404 / ValueError→400 / else 500」映射器："
            f"{unexpected}。请改为委托 router_errors.domain_error；确实不能委托"
            "（例如必须保留状态码/业务码）时，在 ALLOWED_HAND_WRITTEN 登记理由。")

    def test_allowlist_is_not_stale(self):
        """反向：登记过但实际已不存在的条目要清理，避免清单变成免死金牌。"""
        found = set()
        for p in BACKEND.rglob("*.py"):
            if any(part in SKIP_PARTS for part in p.parts):
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                exc_types, _codes, _delegates, has_500 = _analyze_mapper_fn(fn)
                if ("LookupError" in exc_types and "ValueError" in exc_types
                        and has_500):
                    found.add(f"{p.relative_to(BACKEND).as_posix()}::{fn.name}")
        stale = sorted(set(self.ALLOWED_HAND_WRITTEN) - found)
        assert not stale, f"ALLOWED_HAND_WRITTEN 中以下条目已不存在，请删除：{stale}"

    def test_guard_self_check(self):
        """守卫自检：必须能抓到违规模板，否则零命中不可信。"""
        bad = ast.parse(
            'def _err(exc):\n'
            '    if isinstance(exc, LookupError):\n'
            '        return HTTPException(404, str(exc))\n'
            '    if isinstance(exc, ValueError):\n'
            '        return HTTPException(400, str(exc))\n'
            '    return HTTPException(500, str(exc))\n'
        ).body[0]
        assert _is_broken_mapper(bad), "守卫未能识别违规模板，零命中结论不可信"

    def test_guard_accepts_both_authorized_forms(self):
        """反向自检：守卫必须接受两条合法修法，否则它只是逼人写特定代码。

        形态 A：函数内自己判 ``PermissionError``；
        形态 B：委托 ``authorization_status()``（quality_governance_api 的形态，
        因为该模块必须保留自己的 503/500 业务码，不能整体换成 domain_error）。
        """
        form_a = ast.parse(
            'def _err(exc):\n'
            '    if isinstance(exc, HTTPException):\n'
            '        return exc\n'
            '    if isinstance(exc, LookupError):\n'
            '        return HTTPException(404, str(exc))\n'
            '    if isinstance(exc, ValueError):\n'
            '        return HTTPException(400, str(exc))\n'
            '    if isinstance(exc, PermissionError):\n'
            '        return HTTPException(403, str(exc))\n'
            '    return HTTPException(500, "服务内部错误")\n'
        ).body[0]
        form_b = ast.parse(
            'def _err(exc):\n'
            '    if isinstance(exc, HTTPException):\n'
            '        return exc\n'
            '    if isinstance(exc, LookupError):\n'
            '        return HTTPException(404, str(exc))\n'
            '    if isinstance(exc, ValueError):\n'
            '        return HTTPException(400, str(exc))\n'
            '    status = authorization_status(exc)\n'
            '    if status is not None:\n'
            '        return HTTPException(status, str(exc))\n'
            '    return HTTPException(500, "服务内部错误")\n'
        ).body[0]
        for name, fn in (("A: 就地判 PermissionError", form_a),
                         ("B: 委托 authorization_status", form_b)):
            assert not _is_broken_mapper(fn), f"守卫误伤了合法修法 {name}"


# ----------------------------------------------------------------------
# §5 七个 router 的 _err 必须是委托，不得再各自复制
# ----------------------------------------------------------------------
CONSOLIDATED = [
    "routers/ai_authoring_api.py",
    "routers/claim_api.py",
    "routers/import_intel.py",
    "routers/multiformat_api.py",
    "routers/quality_api.py",
    "routers/scoring_workbench.py",
    "routers/template_library_api.py",
]


class TestQualityGovernanceAuthorizationPrecheck:
    """第 8 处（``routers/quality_governance_api.py::_err``）的行为契约。

    该模块**不能**整体委托 ``domain_error``：它必须保留
    503 ``QUALITY_REMEDIATION_STORAGE_UNAVAILABLE`` 与 500
    ``QUALITY_GOVERNANCE_ERROR`` 两个业务码（REPAIR-47A-17 第 7 条）。
    因此它只插入 ``authorization_status()`` 前置分支 —— 这条分支此前只有
    静态守卫覆盖，没有任何行为断言，补在此处。
    """

    @staticmethod
    def _err():
        from routers.quality_governance_api import _err

        return _err

    def test_permission_error_is_403_not_500(self):
        """``PermissionError`` 继承 ``OSError``，会漏过 404/400 两个分支。"""
        got = self._err()(PermissionError("无权整改"))
        assert got.status_code == 403, (
            f"内置 PermissionError 得到 {got.status_code}，应为 403")
        assert "无权整改" in str(got.detail)

    def test_rbac_and_identity_denials_are_403(self):
        from identity_bridge import IdentityNotBoundError
        from rbac import PermissionDeniedError

        assert self._err()(PermissionDeniedError("缺少知识审批")).status_code == 403
        assert self._err()(IdentityNotBoundError("未绑定主体")).status_code == 403

    def test_mapping_semantics_unchanged(self):
        err = self._err()
        assert err(HTTPException(409, {"code": "LEGACY_WRITE_DISABLED"})).status_code == 409
        assert err(LookupError("不存在")).status_code == 404
        assert err(ValueError("字段非法")).status_code == 400

    def test_storage_error_still_maps_to_503_with_business_code(self):
        """业务码不得因本轮改动丢失（这是不能整体委托的原因）。"""
        from sqlalchemy.exc import OperationalError

        got = self._err()(OperationalError("SELECT 1", {}, Exception("disk I/O error")))
        assert got.status_code == 503, f"存储异常降级为 {got.status_code}，业务语义丢失"
        assert got.detail["code"] == "QUALITY_REMEDIATION_STORAGE_UNAVAILABLE"
        for marker in ("SELECT 1", "disk I/O", "Traceback"):
            assert marker not in str(got.detail), f"503 详情回显了内部信息：{marker}"

    def test_unknown_error_keeps_business_code_and_stays_sanitized(self):
        got = self._err()(RuntimeError("DSN postgresql://u:p@h/db"))
        assert got.status_code == 500
        assert got.detail["code"] == "QUALITY_GOVERNANCE_ERROR"
        assert "postgresql://" not in str(got.detail)


class TestConsolidatedMappers:
    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_router_err_delegates_to_shared_mapper(self, rel):
        """① 函数必须存在、签名可调用、且引入统一映射器。"""
        src = (BACKEND / rel).read_text(encoding="utf-8")
        assert "from router_errors import domain_error" in src, (
            f"{rel} 未引入统一映射")
        mod = _load(rel)
        err = getattr(mod, "_err", None)
        assert callable(err), f"{rel} 的 _err 丢失或被改名"

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_signature_unchanged(self, rel):
        """② 签名为 (exc: Exception) -> HTTPException，调用方式不变。"""
        import inspect
        err = getattr(_load(rel), "_err")
        params = list(inspect.signature(err).parameters.values())
        assert len(params) == 1, f"{rel}._err 参数个数变为 {len(params)}"
        # 返回值必须是 HTTPException 实例（而非抛出）
        assert isinstance(err(ValueError("x")), HTTPException)

    # ---- ③ 五类异常的契约矩阵：七个函数逐一验证 ----

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    @pytest.mark.parametrize("label,exc_factory,expected", [
        ("正常业务错误 ValueError", lambda: ValueError("字段缺失"), 400),
        ("权限拒绝 PermissionError", lambda: PermissionError("无权"), 403),
        ("资源不存在 LookupError", lambda: LookupError("不存在"), 404),
        ("未知异常 RuntimeError", lambda: RuntimeError("boom"), 500),
    ])
    def test_matrix(self, rel, label, exc_factory, expected):
        err = getattr(_load(rel), "_err")
        got = err(exc_factory())
        assert got.status_code == expected, (
            f"{rel}._err [{[label][0]}] 期望 {expected}，实得 {got.status_code}")

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    @pytest.mark.parametrize("code", [400, 403, 404, 409])
    def test_http_exception_passthrough_preserves_business_semantics(self, rel, code):
        """④ 状态冲突等既有业务语义不得被重写：原对象、原状态码、原 detail。"""
        original = HTTPException(status_code=code,
                                 detail={"error_code": f"BIZ_{code}",
                                         "message": f"业务语义 {code}"})
        got = getattr(_load(rel), "_err")(original)
        assert got is original, f"{rel}._err 重新包装了 HTTPException（丢失业务码）"
        assert got.status_code == code
        assert got.detail["error_code"] == f"BIZ_{code}"

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_unknown_exception_is_sanitized(self, rel):
        """⑤ 未知异常：脱敏 500，正文为固定文案，不含异常原文。"""
        err = getattr(_load(rel), "_err")
        got = err(RuntimeError("DSN postgresql://u:p@h/db select * from t"))
        assert got.status_code == 500
        assert got.detail == PUBLIC_INTERNAL_ERROR, (
            f"{rel}._err 的 500 正文回显了异常原文：{got.detail!r}")
        for marker in ("postgresql://", "select *", "DSN"):
            assert marker not in str(got.detail)

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_rbac_and_identity_errors_are_403(self, rel):
        """⑥ RBAC 拒绝 / 身份未绑定 —— 与内置 PermissionError 分开判定但同归 403。"""
        from identity_bridge import IdentityNotBoundError
        from rbac import PermissionDeniedError
        err = getattr(_load(rel), "_err")
        assert err(PermissionDeniedError("缺少 knowledge.approve")).status_code == 403
        assert err(IdentityNotBoundError("未绑定主体")).status_code == 403


def _load(rel: str):
    mod_name = rel.removesuffix(".py").replace("/", ".")
    return __import__(mod_name, fromlist=["_err"])


class TestResolutionIsNotSilent:
    def test_all_domain_error_classes_resolve(self):
        """任一必需类解析不到就会静默退化 500 —— 这里必须全是类型。"""
        from router_errors import resolved_classes
        missing = [k for k, v in resolved_classes().items() if v is None]
        assert not missing, (
            f"以下域异常类解析失败（会导致对应场景退化为 500）：{missing}")

    def test_same_name_different_source_is_not_lumped(self):
        """`proposal_generation_orchestrator.PermissionDeniedError` 与
        `rbac.PermissionDeniedError` 同名但互不继承，**不得**被同一分支吞掉。

        编排器版本属于"编排业务拒绝"，由 proposal_generation._map_error 在
        自己的域内映射；若 router_errors 按名字匹配，这里会错误地返回 403，
        掩盖真正的业务语义。故此处的 500 是"未在本域声明"的诚实结果，
        而不是把它当成 RBAC 拒绝。
        """
        from proposal_generation_orchestrator import PermissionDeniedError as OrchDenied
        from rbac import PermissionDeniedError as RbacDenied

        assert not issubclass(OrchDenied, RbacDenied), (
            "两个 PermissionDeniedError 出现了继承关系，同名不同源的前提变了")
        got = domain_error(OrchDenied("编排拒绝"))
        assert got.status_code == 500, (
            f"编排器的 PermissionDeniedError 被 router_errors 按名字吞成了 "
            f"{got.status_code}；应由其所在域自行映射")
        assert got.detail == PUBLIC_INTERNAL_ERROR

    def test_rbac_denied_is_not_confused_with_orchestrator_denied(self):
        """反向校验：rbac 版本必须 403（与上面 500 形成对照）。"""
        from rbac import PermissionDeniedError as RbacDenied
        assert domain_error(RbacDenied("拒绝")).status_code == 403


class TestRetryableFlagThroughEnvelope:
    """委托函数返回的 500 经统一信封后必须显式 retryable=false（REPAIR-47A-16）。"""

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_500_body_carries_explicit_retryable_false(self, rel):
        import json

        from api_errors import error_body

        got = getattr(_load(rel), "_err")(RuntimeError("boom"))
        body = error_body(got.status_code, got.detail)
        assert body["error_code"] == "INTERNAL_ERROR"
        assert body["retryable"] is False, (
            f"{rel}._err 的 500 在统一信封里没有显式 retryable:false：{body}")
        # 序列化后仍不含异常原文
        text = json.dumps(body, ensure_ascii=False)
        assert "boom" not in text

    @pytest.mark.parametrize("rel", CONSOLIDATED)
    def test_4xx_body_has_no_retryable_field(self, rel):
        from api_errors import error_body

        got = getattr(_load(rel), "_err")(ValueError("bad"))
        body = error_body(got.status_code, got.detail)
        assert "retryable" not in body, "4xx 响应被无谓地加上 retryable 字段"
