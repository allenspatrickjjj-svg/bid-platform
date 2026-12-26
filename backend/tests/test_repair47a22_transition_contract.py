"""REPAIR-47A-22 —— 状态迁移常量从「死策略」改为「受检契约」。

## 本轮发现（不是单纯的死代码）

``analysis_service.py`` 与 ``quote_service.py`` 各有一个 ``_ALLOWED_TRANSITIONS``
集合，全仓**零引用**（AST 可见范围内没有任何 Name/Load）。真正的前置校验散落在
各服务函数内联的 ``if version.status != ...`` 与 ``filter(status == ...)`` 里。

单看「零引用」只是死代码，危害有限；真正的问题是它的**内容与行为不一致**：

| 文件 | 常量内容（旧） | 实际会发生但集合里没有的迁移 | 源码位置 |
|---|---|---|---|
| `analysis_service` | DRAFT→PENDING_REVIEW、PENDING_REVIEW→CONFIRMED、PENDING_REVIEW→REJECTED | **CONFIRMED → SUPERSEDED** | `confirm_version` 在确认事务内原子 supersede 旧 CONFIRMED 版本 |
| `quote_service` | DRAFT→PENDING_REVIEW、PENDING_REVIEW→LOCKED、PENDING_REVIEW→REJECTED | **LOCKED → SUPERSEDED** | `lock_version` 在锁定事务内原子 supersede 同报价下既有 LOCKED 版本 |

两处的旧注释其实都写了「仅在…事务内部原子执行」，但**注释里有、集合里没有**。
于是这个集合对读者产生双重误导：

1. 有人往里加一条，以为会自动生效 → 静默无效（没有代码读它）；
2. 有人拿它判定「CONFIRMED→SUPERSEDED 非法」→ 会把平台正常流程判成缺陷，
   或者更糟：真去「修复」成拒绝该迁移，直接打断确认/锁定事务。

## 修法

- 改名 `_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS`，名字本身表明它是文档；
- **补全**缺失的两条迁移，使集合与实现一致；
- 新增本测试，做三件事：
  1. 集合必须与「逐条登记 + 源码验证」的期望**相等**（多一条少一条都红）；
  2. 每条迁移都要在该函数源码里找到证据：目标状态有赋值、来源状态有比较/过滤；
  3. 该常量不得在任何函数体内被读取 —— 它是契约文档，不是运行时策略；
     一旦有人接线，这里变红，逼他同时更新契约与实现。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import analysis_service
import quote_service

BACKEND = Path(__file__).resolve().parent.parent

#: 逐条登记的期望迁移：(from, to, 实现函数)。改行为必须同时改这里与常量。
EXPECTED: dict[str, list[tuple[str, str, str]]] = {
    "analysis_service": [
        ("DRAFT", "PENDING_REVIEW", "submit_for_review"),
        ("PENDING_REVIEW", "CONFIRMED", "confirm_version"),
        ("PENDING_REVIEW", "REJECTED", "reject_version"),
        ("CONFIRMED", "SUPERSEDED", "confirm_version"),
    ],
    "quote_service": [
        ("DRAFT", "PENDING_REVIEW", "submit_for_review"),
        ("PENDING_REVIEW", "LOCKED", "lock_version"),
        ("PENDING_REVIEW", "REJECTED", "review"),
        ("LOCKED", "SUPERSEDED", "lock_version"),
    ],
}

MODULES = {
    "analysis_service": (analysis_service, "analysis_service.py"),
    "quote_service": (quote_service, "quote_service.py"),
}

CONST_NAME = "_DOCUMENTED_TRANSITIONS"


# ----------------------------------------------------------------------
# §1 AST 取证工具
# ----------------------------------------------------------------------
def _parse(rel: str) -> ast.Module:
    return ast.parse((BACKEND / rel).read_text(encoding="utf-8"))


def _find_func(tree: ast.Module, name: str):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _is_status_attr(node) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "status"


def _assigned_statuses(fn) -> set[str]:
    """函数体内 ``x.status = "<常量>"`` 的目标状态集合。"""
    out: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if _is_status_attr(target) and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str):
                out.add(node.value.value)
    return out


def _compared_statuses(fn) -> set[str]:
    """函数体内与 ``status`` 比较过的状态常量（含 if 守卫与 filter 条件）。"""
    out: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        has_status = any(_is_status_attr(o) for o in operands)
        if not has_status:
            continue
        for o in operands:
            if isinstance(o, ast.Constant) and isinstance(o.value, str):
                out.add(o.value)
    return out


def _missing_evidence(rel: str, src: str, to: str, fn_name: str) -> list[str]:
    """返回某条迁移在源码里缺哪些证据（空列表 = 证据齐全）。"""
    tree = _parse(rel)
    fn = _find_func(tree, fn_name)
    if fn is None:
        return [f"函数 {fn_name} 不存在"]
    problems = []
    if to not in _assigned_statuses(fn):
        problems.append(f"{fn_name} 内没有 status = \"{to}\" 赋值")
    if src not in _compared_statuses(fn):
        problems.append(f"{fn_name} 内没有把 status 与 \"{src}\" 比较（守卫或过滤）")
    return problems


# ----------------------------------------------------------------------
# §2 契约：常量必须与登记表相等
# ----------------------------------------------------------------------
@pytest.mark.parametrize("mod_name", sorted(EXPECTED))
def test_documented_set_equals_registry(mod_name):
    module, _rel = MODULES[mod_name]
    documented = getattr(module, CONST_NAME, None)
    assert documented is not None, f"{mod_name} 缺少 {CONST_NAME}"
    registered = {(src, to) for src, to, _fn in EXPECTED[mod_name]}
    assert set(documented) == registered, (
        f"{mod_name}.{CONST_NAME} 与登记表不一致："
        f"多出 {sorted(set(documented) - registered)}，"
        f"缺少 {sorted(registered - set(documented))}"
    )


@pytest.mark.parametrize("mod_name", sorted(EXPECTED))
def test_documented_set_is_complete_not_dead(mod_name):
    """REPAIR-47A-22 的核心断言：每个**实际会发生**的迁移都必须在集合内。

    旧版就是因为漏了 CONFIRMED→SUPERSEDED / LOCKED→SUPERSEDED 才具备误导性。
    """
    module, _rel = MODULES[mod_name]
    documented = set(getattr(module, CONST_NAME))
    for src, to, fn_name in EXPECTED[mod_name]:
        assert (src, to) in documented, (
            f"{mod_name}.{fn_name} 实际执行 {src}→{to}，但 {CONST_NAME} 未登记。"
            "这会让读者误判该迁移非法。"
        )


# ----------------------------------------------------------------------
# §3 取证：每条迁移都能在源码里找到赋值 + 来源比较
# ----------------------------------------------------------------------
@pytest.mark.parametrize("mod_name", sorted(EXPECTED))
def test_every_transition_has_source_evidence(mod_name):
    _module, rel = MODULES[mod_name]
    problems: list[str] = []
    for src, to, fn_name in EXPECTED[mod_name]:
        problems += _missing_evidence(rel, src, to, fn_name)
    assert problems == [], "迁移缺少源码证据：\n  " + "\n  ".join(problems)


@pytest.mark.parametrize("mod_name", sorted(EXPECTED))
def test_transition_targets_are_legal_enum_values(mod_name):
    """目标状态必须落在版本状态枚举内，防止迁到不存在的状态。"""
    module, _rel = MODULES[mod_name]
    legal = set(module.ANALYSIS_VERSION_STATUSES
                if mod_name == "analysis_service" else module.QUOTE_VERSION_STATUSES)
    for _src, to, _fn in EXPECTED[mod_name]:
        assert to in legal, f"{mod_name} 迁移目标 {to!r} 不在版本状态枚举内"


# ----------------------------------------------------------------------
# §4 该常量是文档，不是运行时策略
# ----------------------------------------------------------------------
@pytest.mark.parametrize("mod_name", sorted(EXPECTED))
def test_constant_is_not_read_at_runtime(mod_name):
    """一旦有人在函数体内读取该常量，本测试变红。

    目的：堵住「往集合加一条就以为生效」这个陷阱。真要把集合变成强制策略，
    必须同时改实现并更新本契约，而不是悄悄接线。
    """
    _module, rel = MODULES[mod_name]
    tree = _parse(rel)
    offenders = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and node.id == CONST_NAME \
                    and isinstance(node.ctx, ast.Load):
                offenders.append(f"{rel}:{node.lineno} {fn.name}")
    assert offenders == [], (
        f"{CONST_NAME} 被当运行时策略读取了；若这是有意接线，"
        f"请把校验逻辑显式化并同步更新 EXPECTED。位置：{offenders}"
    )


# ----------------------------------------------------------------------
# §5 守卫自检（防守卫本身失效）
# ----------------------------------------------------------------------
class TestGuardSelfCheck:
    def test_detects_extra_unimplemented_transition(self):
        """集合里多一条未实现的迁移 → 必须被发现。"""
        registry = {("DRAFT", "PENDING_REVIEW")}
        documented = {("DRAFT", "PENDING_REVIEW"), ("DRAFT", "GHOST")}
        assert set(documented) - registry == {("DRAFT", "GHOST")}

    def test_detects_missing_implemented_transition(self):
        """实现里发生但集合没登记的迁移 → 必须被发现。"""
        registry = {("DRAFT", "PENDING_REVIEW"), ("CONFIRMED", "SUPERSEDED")}
        documented = {("DRAFT", "PENDING_REVIEW")}
        assert registry - set(documented) == {("CONFIRMED", "SUPERSEDED")}

    def test_evidence_extraction_finds_assign_and_compare(self):
        """取证函数在合成样例上必须同时抓到赋值与比较。"""
        fn = _find_func(ast.parse(
            "def go(version):\n"
            "    if version.status != 'PENDING_REVIEW':\n"
            "        raise ValueError\n"
            "    version.status = 'CONFIRMED'\n"
        ), "go")
        assert _assigned_statuses(fn) == {"CONFIRMED"}
        assert "PENDING_REVIEW" in _compared_statuses(fn)

    def test_evidence_extraction_catches_filter_condition(self):
        """filter(status == 'LOCKED') 里的比较也要被算作来源证据。"""
        fn = _find_func(ast.parse(
            "def go(db, Model):\n"
            "    rows = db.query(Model).filter(Model.status == 'LOCKED').all()\n"
            "    for old in rows:\n"
            "        old.status = 'SUPERSEDED'\n"
        ), "go")
        assert _assigned_statuses(fn) == {"SUPERSEDED"}
        assert "LOCKED" in _compared_statuses(fn)
