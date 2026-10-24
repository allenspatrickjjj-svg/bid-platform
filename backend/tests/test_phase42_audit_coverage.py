"""Phase 42 — 业务写审计覆盖率守卫。

目的：把「哪些业务写端点必须留痕」变成可执行断言，防止后续新增写端点悄悄绕过审计。

判定方法（AST，与盘点脚本同口径）：
- 写端点 = 装饰器为 post/put/patch/delete 的路由函数；
- 已留痕 = 函数体（含其调用的本模块 helper）中出现 `record_audit` /
  `_audit` / `audit_write` 任一标识符。

三类清单：
1. `COVERED_MODULES`：本 Phase 已清偿的模块 → 断言 **0 个未审计写端点**；
2. `EXEMPT_READ_ONLY`：语义上是「只读但用 POST 传载荷」的端点 → 断言
   函数体**不含数据库写操作**（`db.add` / `db.commit` / `db.delete` / `db.flush`），
   否则豁免失效（说明它其实是写端点，必须补审计）；
3. 其余模块不纳入本守卫（按 docs/phase-42 §5 的 backlog 分批清偿）。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROUTERS = Path(__file__).resolve().parent.parent / "routers"

WRITE_METHODS = {"post", "put", "patch", "delete"}
AUDIT_MARKERS = ("'record_audit'", "'_audit'", "'audit_write'")
DB_WRITE_MARKERS = ("'add'", "'commit'", "'delete'", "'flush'")

#: 本 Phase 已逐端点补齐审计的模块。
COVERED_MODULES = (
    "scorestrategy.py",
    "workspace.py",
    "bidops.py",
    "v11.py",
    "crud.py",
    "milestones.py",
    "logistics.py",
    "inquiries.py",
)

#: 只读但用 POST 承载请求体的端点 → 豁免审计，但必须证明「不写库」。
EXEMPT_READ_ONLY = {
    "projects.py": {
        "parse_basic_info": "确定性文本解析，不落库（返回 missing 供人工补录）",
        "parse_from_document": "读取已上传文档原文解析，显式不修改文档",
    },
    "matches.py": {
        "evaluate": "只读比对建议（advisory），不写匹配结论",
    },
}


def _routes(path: Path) -> list[dict]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    helpers = {n.name: ast.dump(n) for n in tree.body
               if isinstance(n, ast.FunctionDef)}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            if dec.func.attr.lower() not in WRITE_METHODS:
                continue
            blob = ast.dump(node)
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                    h = helpers.get(call.func.id)
                    if h:
                        blob += h
            out.append({"func": node.name, "blob": blob,
                        "method": dec.func.attr.upper()})
    return out


@pytest.mark.parametrize("module", COVERED_MODULES)
def test_covered_module_has_no_unaudited_write(module: str):
    path = ROUTERS / module
    assert path.exists(), f"模块不存在: {module}"
    rows = _routes(path)
    assert rows, f"{module} 未解析到任何写端点（守卫自身失效）"
    missing = [r["func"] for r in rows
               if not any(m in r["blob"] for m in AUDIT_MARKERS)]
    assert missing == [], (
        f"{module} 存在未接审计的写端点（Phase 42 已声明覆盖，禁止回退）：{missing}")


@pytest.mark.parametrize("module,funcs", sorted(EXEMPT_READ_ONLY.items()))
def test_exempt_endpoints_are_really_read_only(module: str, funcs: dict):
    path = ROUTERS / module
    rows = {r["func"]: r for r in _routes(path)}
    for func, reason in funcs.items():
        assert func in rows, (
            f"{module}::{func} 已不存在 → 请同步更新豁免清单（reason={reason}）")
        blob = rows[func]["blob"]
        writes = [m for m in DB_WRITE_MARKERS if m in blob]
        assert writes == [], (
            f"{module}::{func} 被声明为只读豁免（{reason}），但检测到数据库写操作 {writes}；"
            "若它确实写库，必须补审计并移出豁免清单")


def test_covered_modules_have_audit_helper_visible():
    """覆盖清单内的模块必须能定位到审计入口（防止空实现占位）。"""
    for module in COVERED_MODULES:
        text = (ROUTERS / module).read_text(encoding="utf-8")
        assert ("record_audit" in text or "_audit(" in text
                or "audit_write" in text), f"{module} 未见审计调用"
