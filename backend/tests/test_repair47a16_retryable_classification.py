"""REPAIR-47A-16 —— RETRYABLE 分级与错误分类。

背景（本轮实测）：``RETRYABLE`` 原为 ``{429, 500, 502, 503, 504}``，且
``error_body`` 只在 ``retryable`` 为真时才写该字段。两者叠加的后果：

1. **所有 500 都被宣称"可重试"**。落到 500 的绝大多数是确定性缺陷
   （TypeError / KeyError / AttributeError / 约束冲突 / 手写 HTTPException(500)），
   重试必然复现；而本平台大量写端点是非幂等的（生成章节、审批、投递、
   外部结果回传），被诱导重试会产生重复副作用并掩盖真实缺陷。

2. **服务端无法表达"不要重试"**。前端 ``api.js`` 在字段缺失时按
   ``res.status >= 500`` 自行判定可重试，因此"省略字段"等价于"允许重试"。
   只有显式下发布尔 ``false`` 才能覆盖前端默认值。

本文件锁定修后的分类：500 不再可重试；503/429/502/504 保持可重试；
仅基础设施层瞬时异常（连接失效 / 驱动接口错 / 超时）才把兜底 500 标为可重试。
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import api_errors
from api_errors import (RETRYABLE, PUBLIC_500, error_body,
                        is_transient_exception, unhandled_exception_handler)

BACKEND = Path(__file__).resolve().parent.parent


# ----------------------------------------------------------------------
# §1 RETRYABLE 集合本身
# ----------------------------------------------------------------------
class TestRetryableSet:
    def test_500_is_not_retryable(self):
        assert 500 not in RETRYABLE, (
            "500 重新进入 RETRYABLE：确定性缺陷又会被诱导重试，非幂等写端点有重复副作用风险")

    @pytest.mark.parametrize("code", [429, 502, 503, 504])
    def test_genuinely_transient_codes_stay_retryable(self, code):
        assert code in RETRYABLE

    def test_no_non_server_code_in_retryable(self):
        assert RETRYABLE == frozenset({429, 502, 503, 504}), (
            f"RETRYABLE 被改动为 {sorted(RETRYABLE)}，请同步复核前端重试语义")


# ----------------------------------------------------------------------
# §2 error_body：5xx 必须显式给出布尔值
# ----------------------------------------------------------------------
class TestErrorBodyExplicitFlag:
    def test_500_carries_explicit_false(self):
        body = error_body(500, PUBLIC_500, error_code="INTERNAL_ERROR")
        assert "retryable" in body, (
            "500 未下发 retryable 字段：前端会退回 status>=500 默认值，"
            "等于仍然允许重试")
        assert body["retryable"] is False, (
            f"500 的 retryable 应为 False，实得 {body['retryable']!r}")

    @pytest.mark.parametrize("code", [429, 502, 503, 504])
    def test_transient_codes_carry_explicit_true(self, code):
        body = error_body(code, "x")
        assert body["retryable"] is True

    def test_4xx_has_no_retryable_field(self):
        body = error_body(400, "参数错误")
        assert "retryable" not in body, "4xx 不应携带 retryable（避免无谓的响应膨胀）"

    def test_explicit_false_is_honoured_on_4xx_too(self):
        body = error_body(409, "冲突", retryable=False)
        assert body["retryable"] is False

    def test_explicit_true_is_honoured_on_500(self):
        body = error_body(500, PUBLIC_500, retryable=True)
        assert body["retryable"] is True

    def test_unknown_5xx_also_explicit(self):
        # 501/505 等未列入 DEFAULT_CODES 的 5xx 同样必须显式
        body = error_body(501, "x")
        assert body.get("retryable") is False
        assert body["error_code"] == "ERROR"

    def test_message_and_detail_both_present(self):
        body = error_body(404, "资源不存在")
        assert body["detail"] == "资源不存在"
        assert body["message"] == "资源不存在"
        assert body["error_code"] == "NOT_FOUND"


# ----------------------------------------------------------------------
# §3 瞬时异常分类
# ----------------------------------------------------------------------
class TestTransientClassification:
    def test_operational_error_is_transient(self):
        from sqlalchemy.exc import OperationalError
        assert is_transient_exception(OperationalError("stmt", {}, Exception("lost")))

    def test_interface_error_is_transient(self):
        from sqlalchemy.exc import InterfaceError
        assert is_transient_exception(InterfaceError("stmt", {}, Exception("iface")))

    def test_pool_timeout_is_transient(self):
        from sqlalchemy.exc import TimeoutError as SQLTimeout
        assert is_transient_exception(SQLTimeout("pool"))

    def test_builtin_timeout_is_transient(self):
        assert is_transient_exception(TimeoutError("slow"))

    def test_connection_error_is_transient(self):
        assert is_transient_exception(ConnectionResetError("reset"))

    def test_integrity_error_is_not_transient(self):
        """约束冲突是确定性失败：重试必然复现。"""
        from sqlalchemy.exc import IntegrityError
        assert not is_transient_exception(
            IntegrityError("stmt", {}, Exception("unique violated")))

    def test_programming_error_is_not_transient(self):
        from sqlalchemy.exc import ProgrammingError
        assert not is_transient_exception(ProgrammingError("stmt", {}, Exception("bad sql")))

    @pytest.mark.parametrize("exc", [
        RuntimeError("boom"), KeyError("k"), TypeError("t"),
        AttributeError("a"), ValueError("v"), ZeroDivisionError("z"),
    ])
    def test_deterministic_defects_are_not_transient(self, exc):
        assert not is_transient_exception(exc), (
            f"{type(exc).__name__} 被判为瞬时故障：确定性缺陷不应诱导重试")


# ----------------------------------------------------------------------
# §4 兜底 handler 的端到端行为
# ----------------------------------------------------------------------
class TestUnhandledHandler:
    def test_deterministic_exception_maps_to_non_retryable_500(self):
        import asyncio
        resp = asyncio.run(unhandled_exception_handler(None, RuntimeError("boom")))
        assert resp.status_code == 500
        body = json.loads(resp.body)
        assert body["error_code"] == "INTERNAL_ERROR"
        assert body["retryable"] is False, (
            "未捕获的确定性异常被标为可重试")
        assert body["detail"] == PUBLIC_500

    def test_transient_exception_maps_to_retryable_500(self):
        import asyncio
        from sqlalchemy.exc import OperationalError
        resp = asyncio.run(unhandled_exception_handler(
            None, OperationalError("stmt", {}, Exception("server closed"))))
        body = json.loads(resp.body)
        assert body["retryable"] is True, (
            "瞬时连接故障未标可重试：客户端会放弃一个本可恢复的请求")

    def test_no_exception_text_leaks(self):
        import asyncio
        resp = asyncio.run(unhandled_exception_handler(
            None, RuntimeError("DSN postgresql://u:p@h/db select * from t")))
        low = resp.body.decode("utf-8", "ignore").lower()
        for marker in ("postgresql://", "select *", "traceback", "dsn"):
            assert marker not in low, marker


# ----------------------------------------------------------------------
# §5 静态守卫：自定义 exception_handler 不得绕过统一信封
# ----------------------------------------------------------------------
def _custom_handler_funcs(path: Path):
    """返回 main.py 中所有 ``@app.exception_handler(...)`` 装饰函数的源码段。"""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    lines = src.splitlines()
    out = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            text = ast.unparse(dec)
            if "exception_handler" in text:
                seg = "\n".join(lines[node.lineno - 1: node.end_lineno])
                out.append((node.name, text, seg))
                break
    return out


class TestEnvelopeConsistency:
    def test_every_custom_handler_uses_error_body(self):
        """手写 dict 的 handler 会缺 message/retryable，形成第二套契约。"""
        offenders = [name for name, _, seg in _custom_handler_funcs(BACKEND / "main.py")
                     if "error_body" not in seg]
        assert not offenders, (
            f"以下自定义异常处理器未走 error_body 统一信封：{offenders}")

    def test_custom_handlers_are_intentionally_transient_aware(self):
        """503 池超时必须显式 retryable=True（真瞬时）。"""
        segs = {name: seg for name, _, seg in _custom_handler_funcs(BACKEND / "main.py")}
        assert "database_pool_timeout" in segs
        assert "503" in segs["database_pool_timeout"]

    def test_api_errors_module_has_no_hardcoded_retryable_true(self):
        """error_body 内部不得再出现"无脑 True"的分支。"""
        src = (BACKEND / "api_errors.py").read_text(encoding="utf-8")
        assert '"retryable": True' not in src
        assert "'retryable': True" not in src
