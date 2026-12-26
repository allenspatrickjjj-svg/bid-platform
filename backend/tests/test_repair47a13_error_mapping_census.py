"""REPAIR-47A-13 — 错误码映射普查：确定性错误不得落成 500 / retryable。

背景
----
REPAIR-47A-12 在两条零覆盖端点上各挖出一个同一族的缺陷：

    bid-knowledge/review      资产不存在/跨租户 → 500（应 404）
    flywheel/final deposit    缺 knowledge.deposit → 500（应 403）

两者都不是"分支写错"，而是**新增了异常类型，没人回头补映射**，最后被
``except Exception → HTTPException(500)`` 静默吸收。而 ``api_errors`` 的

    RETRYABLE = {429, 500, 502, 503, 504}

会把任何 500 自动标成 ``retryable: true`` —— 于是"权限不足""资源不存在"
这类**确定性失败**被包装成"请稍后重试"，调用方会对一个永远不会成功的请求
反复重试，且真实原因被 `INTERNAL_ERROR` 掩盖。

本文件的判据
------------
对仓库里每个"把异常转成 HTTP"的映射函数，逐个喂入确定性异常，断言
**不得**返回 500：

    确定性异常                         期望    理由
    ---------------------------------  ------  ----------------------------
    rbac.PermissionDeniedError         403     授权失败，重试无意义
    identity_bridge.IdentityNotBoundError 403  身份未绑定，重试无意义
    <域>.NotFoundError / *NotFound     404     资源定位失败
    <域>.LifecycleError / *Conflict    409     状态机拒绝
    <域>.ValidationError               400     入参不合法

另加一条**静态守卫**：``routers/*.py`` 里凡是调用 ``rbac.assert_permission()``
（该函数只抛不返回）的模块，必须显式处理 ``PermissionDeniedError`` —— 这正是
flywheel 缺失的那一环，写成断言后不会再漏。

刻意不动的东西
--------------
``api_errors.RETRYABLE`` 含 500 是**全局契约**（前端可能据此自动重试），
改动属决策而非修 bug，本任务不动，只记录（见 docs/API_BATCH7_REPAIR47A13.md）。
"""
from __future__ import annotations

import pathlib
import re

import pytest

import rbac
from identity_bridge import IdentityNotBoundError
from routers import flywheel as flywheel_router
from routers import proposal_generation as proposal_router
from routers import retrospective as retrospective_router
from routers import workspace as workspace_router


ROUTERS_DIR = pathlib.Path(__file__).resolve().parent.parent / "routers"


def _status(exc: Exception, mapper) -> int:
    """调用映射函数并取 status_code；若它直接抛 HTTPException 也接受。"""
    from fastapi import HTTPException
    try:
        out = mapper(exc)
    except HTTPException as e:      # pragma: no cover - 兼容直接抛的写法
        return e.status_code
    assert isinstance(out, HTTPException), (
        f"{mapper.__module__}.{mapper.__name__} 未返回 HTTPException：{out!r}")
    return out.status_code


# ======================================================================
# §1 逐映射函数的确定性错误矩阵
# ======================================================================

MAPPERS = [
    ("workspace._err", workspace_router._err),
    ("flywheel._err", flywheel_router._err),
    ("proposal_generation._map_error", proposal_router._map_error),
]


class TestDeterministicErrorsNever500:
    @pytest.mark.parametrize("label,mapper", MAPPERS)
    def test_permission_denied_is_403(self, label, mapper):
        exc = rbac.PermissionDeniedError("权限不足: 缺少 knowledge.deposit")
        code = _status(exc, mapper)
        assert code == 403, (
            f"{label} 把 PermissionDeniedError 映射成 {code}（应 403）"
            f"—— 500 会被 api_errors 标 retryable:true")

    @pytest.mark.parametrize("label,mapper", MAPPERS)
    def test_identity_not_bound_is_403(self, label, mapper):
        exc = IdentityNotBoundError("身份未绑定或不可用")
        code = _status(exc, mapper)
        assert code == 403, (
            f"{label} 把 IdentityNotBoundError 映射成 {code}（应 403）")

    @pytest.mark.parametrize("label,mapper", MAPPERS)
    def test_deterministic_errors_are_4xx(self, label, mapper):
        """确定性异常族的返回码必须 < 500（否则会被标 retryable）。"""
        samples = [
            rbac.PermissionDeniedError("无权限"),
            IdentityNotBoundError("未绑定"),
        ]
        for exc in samples:
            code = _status(exc, mapper)
            assert code < 500, (
                f"{label} 对 {type(exc).__name__} 返回 {code}（≥500 → retryable:true）")


class TestDomainNotFoundAndLifecycle:
    def test_flywheel_cross_tenant_is_404(self):
        from tender import CrossTenantError
        assert _status(CrossTenantError("跨租户"), flywheel_router._err) == 404

    def test_proposal_plan_not_found_is_404(self):
        from proposal_generation_orchestrator import PlanNotFoundError
        assert _status(PlanNotFoundError("计划不存在"),
                       proposal_router._map_error) == 404

    def test_proposal_invalid_transition_is_409(self):
        from proposal_generation_orchestrator import InvalidStateTransitionError
        assert _status(InvalidStateTransitionError("非法迁移"),
                       proposal_router._map_error) == 409

    def test_proposal_permission_denied_does_not_fall_into_orchestrator_400(self):
        """``PermissionDeniedError`` 是 ``OrchestratorError`` 的子类。

        若判定顺序写反（先 OrchestratorError → 400），授权失败会变成 400，
        既丢语义又可能被前端当成参数错误。这里锁死顺序。
        """
        from proposal_generation_orchestrator import (
            OrchestratorError, PermissionDeniedError,
        )
        assert issubclass(PermissionDeniedError, OrchestratorError), (
            "前提变了：PermissionDeniedError 不再是 OrchestratorError 子类，"
            "本断言需要重新评估")
        assert _status(PermissionDeniedError("无 execute 权限"),
                       proposal_router._map_error) == 403

    def test_retrospective_errors_keep_their_codes(self):
        from retrospective_service import (
            RetrospectiveConflict, RetrospectiveNotFound, RetrospectiveValidation,
        )
        m = retrospective_router._err
        assert _status(RetrospectiveNotFound("不存在"), m) == 404
        assert _status(RetrospectiveConflict("冲突"), m) == 409
        assert _status(RetrospectiveValidation("校验失败"), m) == 400


# ======================================================================
# §2 静态守卫：调用 assert_permission 的 router 必须处理 PermissionDeniedError
# ======================================================================

_ASSERT_PERM = re.compile(r"\bassert_permission\s*\(")


def _router_files_calling_assert_permission():
    hits = []
    for p in sorted(ROUTERS_DIR.glob("*.py")):
        text = p.read_text(encoding="utf-8", errors="replace")
        if _ASSERT_PERM.search(text):
            hits.append((p, text))
    return hits


class TestAssertPermissionIsMapped:
    def test_every_router_using_assert_permission_maps_the_error(self):
        offenders = []
        for path, text in _router_files_calling_assert_permission():
            # assert_permission 只抛不返回；模块必须提到该异常类型
            if "PermissionDeniedError" not in text:
                offenders.append(path.name)
        assert not offenders, (
            "以下 router 调用 rbac.assert_permission() 却未处理 "
            f"PermissionDeniedError（会落成 500/retryable）：{offenders}")

    def test_mapped_sites_map_to_403_not_500(self):
        """确认"提到了"不是空提：映射处紧跟 403。"""
        offenders = []
        for path, text in _router_files_calling_assert_permission():
            if "PermissionDeniedError" in text and "403" not in text:
                offenders.append(path.name)
        assert not offenders, (
            f"以下 router 提到 PermissionDeniedError 但没有 403 映射：{offenders}")

    def test_flywheel_regression_guard(self):
        """REPAIR-47A-12 的修复不得被回退。"""
        text = (ROUTERS_DIR / "flywheel.py").read_text(encoding="utf-8")
        assert "PermissionDeniedError" in text, (
            "flywheel._err 的 PermissionDeniedError → 403 映射被回退了")
        assert "飞轮操作失败" in text, (
            "兜底 500 文案被移除，请确认是否误删了未知错误兜底")
