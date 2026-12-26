"""REPAIR-47A-21 —— 审计写入失败不得静默吞掉（可观测性收口）。

## 本轮普查（AST，全 backend 非测试代码）

``def _audit`` 助手共 **31 个**（42 处 ``_audit`` 定义中 11 个无异常处理器可解析，
另有 28 个完全不包 try）。按「失败时做什么」分类：

    28  无 try —— 审计失败直接让业务请求 500（fail loud，可见）
     2  ``except Exception: pass`` —— 业务成功返回 200，审计静默缺失
     1  raise（``mcp_tools`` 明确不吞）

两个静默点：

    routers/import_intel.py:_audit          except Exception: pass
    routers/scoring_workbench.py:_audit     except Exception: pass

## 为什么这是缺陷

1. **注释与实现不符**：``import_intel._audit`` 的注释原文是
   「审计失败不阻断导入，但会在结构化日志里留下异常」——实际是 ``pass``，
   一行日志都不会产生。
2. **守卫证明不了运行时**：``tests/test_phase42_audit_coverage.py`` 全部是 AST
   静态断言（审计调用**写在代码里**），无法证明运行时真的写进去了。
   静默吞异常恰好能让静态守卫全绿而审计实际全丢。
3. **语义是「业务已落库、审计缺失」**：调用点之前 service 已 ``commit``，
   ``_audit`` 里的 ``audit_write(..., commit=True)`` 是**第二次** commit。
   失败时业务数据在库里、审计行不在、响应还是 200。

## 修法（只加可观测性，不改控制流）

保留「不阻断」的既有意图——改成抛错会让一个**已经成功**的写操作返回 5xx，
客户端重试反而产生重复数据，比审计缺失更糟；因此**不抛**。

但必须留下可检索的 ERROR 日志，且只记**代码内常量 + 异常类名**：

    logger.error("audit write failed: entity_type=... action=%s", action,
                 extra={"event": "audit.write_failed",
                        "error_code": type(exc).__name__})

``event`` / ``error_code`` 均已在 ``structured_logging.SAFE_EXTRA_FIELDS``
白名单内，不需要放宽日志序列化；``detail``（可能含 sha / 项目号）与异常原文
（可能含 SQL / DSN / 路径）一律不落日志。
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
SKIP_PARTS = {"__pycache__", "tests", "alembic", ".git", "node_modules", "__tests__"}

#: 允许「_audit 失败后什么也不做」的位置。当前为空——新增条目等于承认又开一处，
#: 必须在此写明理由并在评审里说明为什么不能打日志。
ALLOWED_SILENT_AUDIT: dict[str, str] = {}

EVENT = "audit.write_failed"


# ----------------------------------------------------------------------
# §1 静态守卫：_audit 助手不得用裸 pass / ... 吞掉失败
# ----------------------------------------------------------------------
def _is_noop_body(body: list[ast.stmt]) -> bool:
    """只有 ``pass`` / ``...`` / ``return`` 才算静默（日志调用不算）。"""
    for stmt in body:
        if isinstance(stmt, ast.Pass):
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        if isinstance(stmt, ast.Return) and (
                stmt.value is None or isinstance(stmt.value, ast.Constant)):
            continue
        return False
    return True


def _silent_audit_helpers(tree: ast.Module) -> list[tuple[str, int]]:
    """返回 ``(函数名, 行号)``：``_audit`` 里存在「只剩 pass」的异常处理器。"""
    out: list[tuple[str, int]] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if fn.name != "_audit":
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Try):
                continue
            for handler in node.handlers:
                if _is_noop_body(handler.body):
                    out.append((fn.name, handler.lineno))
    return out


def _scan() -> list[str]:
    hits: list[str] = []
    for path in sorted(BACKEND.rglob("*.py")):
        if SKIP_PARTS & set(path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        rel = path.relative_to(BACKEND).as_posix()
        for _name, lineno in _silent_audit_helpers(tree):
            key = f"{rel}::_audit"
            if key in ALLOWED_SILENT_AUDIT:
                continue
            hits.append(f"{key}:{lineno}")
    return hits


class TestNoSilentAuditSwallow:
    def test_no_silent_audit_helper(self):
        """普查：任何 ``_audit`` 助手都不得在失败分支里只剩 pass。"""
        hits = _scan()
        assert hits == [], (
            "审计失败被静默吞掉（业务返回成功、审计丢失且无日志）：\n  "
            + "\n  ".join(hits)
            + "\n修法：保留不抛出，但补 logger.error(...) 且只记类名与常量。"
        )

    def test_allowlist_is_not_stale(self):
        """反向：登记过的位置若已不存在，要清理，避免清单变免死金牌。"""
        stale = []
        for key in ALLOWED_SILENT_AUDIT:
            rel, _, func_name = key.partition("::")
            path = BACKEND / rel
            if not path.exists():
                stale.append(f"{key}（文件不存在）")
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                       and n.name == func_name for n in ast.walk(tree)):
                stale.append(f"{key}（函数不存在）")
        assert stale == [], f"清理这些僵尸条目：{stale}"

    def test_guard_self_check(self):
        """自检：违规样例必须被抓红，否则守卫本身失效。"""
        bad = ast.parse(
            "def _audit(db):\n"
            "    try:\n"
            "        go()\n"
            "    except Exception:\n"
            "        pass\n"
        )
        assert _silent_audit_helpers(bad) == [("_audit", 4)]

    def test_guard_accepts_logging_branch(self):
        """反向自检：打了日志的失败分支不算静默（合法修法不得被误伤）。"""
        ok = ast.parse(
            "import logging\n"
            "logger = logging.getLogger(__name__)\n"
            "def _audit(db):\n"
            "    try:\n"
            "        go()\n"
            "    except Exception as exc:\n"
            "        logger.error('audit write failed', extra={'event': 'x'})\n"
        )
        assert _silent_audit_helpers(ok) == []

    def test_guard_ignores_other_helpers(self):
        """反向自检：非 ``_audit`` 的助手不在本守卫范围内。"""
        tree = ast.parse(
            "def _parse_ts(v):\n"
            "    try:\n"
            "        return f(v)\n"
            "    except Exception:\n"
            "        pass\n"
        )
        assert _silent_audit_helpers(tree) == []


# ----------------------------------------------------------------------
# §2 行为契约：失败时不抛、必须留 ERROR 日志、且不泄露 detail
# ----------------------------------------------------------------------
LEAK = "sha=deadbeef project=4711"


def _make_audit_raise(monkeypatch, module):
    """把 ``audit_ops.audit_write`` 换成抛错实现（``_audit`` 内是惰性导入，
    因此必须打在 ``audit_ops`` 模块属性上）。"""
    import audit_ops

    def _boom(*_args, **_kwargs):
        raise RuntimeError("db is gone: SELECT 1 FROM audit_log")

    monkeypatch.setattr(audit_ops, "audit_write", _boom)
    monkeypatch.setattr(audit_ops, "principal_of", lambda *a, **k: None)
    return module


@pytest.fixture()
def import_intel_mod():
    import importlib

    return importlib.import_module("routers.import_intel")


@pytest.fixture()
def workbench_mod():
    import importlib

    return importlib.import_module("routers.scoring_workbench")


class TestAuditFailureIsObservable:
    def test_import_intel_logs_and_does_not_raise(self, monkeypatch, caplog,
                                                  import_intel_mod):
        _make_audit_raise(monkeypatch, import_intel_mod)
        with caplog.at_level(logging.ERROR):
            # 不抛：业务已 commit，抛错会让成功的写返回 5xx
            import_intel_mod._audit(None, 1, object(), action="create",
                                    entity_id=7, detail=LEAK)
        records = [r for r in caplog.records
                   if getattr(r, "event", None) == EVENT]
        assert len(records) == 1, (
            "审计失败必须留下一条 event=audit.write_failed 的 ERROR 日志；"
            f"实际记录 {[getattr(r, 'event', None) for r in caplog.records]}"
        )
        record = records[0]
        assert record.levelno == logging.ERROR
        assert record.error_code == "RuntimeError"
        assert "create" in record.getMessage()

    def test_workbench_logs_and_does_not_raise(self, monkeypatch, caplog,
                                               workbench_mod):
        _make_audit_raise(monkeypatch, workbench_mod)
        with caplog.at_level(logging.ERROR):
            workbench_mod._audit(None, 1, object(), action="update_task",
                                 entity_id=9, entity="workbench_task",
                                 detail=LEAK)
        records = [r for r in caplog.records
                   if getattr(r, "event", None) == EVENT]
        assert len(records) == 1
        assert records[0].error_code == "RuntimeError"
        assert "workbench_task" in records[0].getMessage()
        assert "update_task" in records[0].getMessage()

    @pytest.mark.parametrize("fixture_name,action", [
        ("import_intel_mod", "commit"),
        ("workbench_mod", "save_summary"),
    ])
    def test_log_does_not_leak_detail_or_exception_text(
            self, request, monkeypatch, caplog, fixture_name, action):
        module = request.getfixturevalue(fixture_name)
        _make_audit_raise(monkeypatch, module)
        with caplog.at_level(logging.ERROR):
            module._audit(None, 1, object(), action=action, entity_id=3,
                          detail=LEAK)
        blob = "\n".join(r.getMessage() for r in caplog.records)
        for marker in ("deadbeef", "SELECT 1", "audit_log", "db is gone"):
            assert marker not in blob, f"日志泄露内部细节：{marker}"
