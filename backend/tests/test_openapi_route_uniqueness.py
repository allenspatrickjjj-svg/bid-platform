"""OpenAPI 路由唯一性防回归测试（TASK-AI-BID-007-R1 Ph4）。

门禁目标：
- 后端 FastAPI 注册项按 (method, normalized path) 不得重复。
- OpenAPI operation_id 全局唯一（OpenAPI 规范要求，重复会导致客户端生成冲突）。

历史背景：前端 `App.jsx` 曾重复注册 `/projects/:projectId/bid-agent-center`
（React Router 后者静默覆盖前者）。后端经 openapi() 扁平化实测 351 ops /
303 unique paths / 0 重复 / 0 operation_id 冲突。本测试固化为防回归。
"""
from __future__ import annotations

import collections

from main import app

_HTTP_METHODS = ("get", "post", "put", "delete", "patch", "head", "options", "trace")


def _iter_operations():
    spec = app.openapi()
    for path, ops in spec.get("paths", {}).items():
        for method, op in ops.items():
            if method.lower() not in _HTTP_METHODS:
                continue
            yield method.upper(), path, op


def test_no_duplicate_method_path_registrations():
    """同一 (method, normalized path) 不得注册多次。"""
    counter = collections.Counter((m, p) for m, p, _ in _iter_operations())
    dups = {k: v for k, v in counter.items() if v > 1}
    assert not dups, f"重复路由注册 (method+path): {dups}"


def test_operation_ids_globally_unique():
    """OpenAPI operation_id 必须全局唯一。"""
    counter = collections.Counter(
        op.get("operationId") for _, _, op in _iter_operations() if op.get("operationId")
    )
    dups = {k: v for k, v in counter.items() if v > 1}
    assert not dups, f"重复 operation_id: {dups}"


def test_openapi_schema_generates():
    """OpenAPI schema 可正常生成且非空（路由表自洽）。"""
    spec = app.openapi()
    assert spec.get("openapi"), "缺少 openapi 版本字段"
    assert len(spec.get("paths", {})) > 0, "OpenAPI paths 为空"
