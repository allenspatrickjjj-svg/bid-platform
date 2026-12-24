"""REPAIR-47A-28 —— 审计事务守卫扩展到 agent_confirmation / platform_executor。

## 为什么需要这个文件

REPAIR-47A-23 的静态守卫只扫 ``routers/*.py``。``agent_confirmation.py`` 与
``platform_executor.py`` 里另有 7 个「业务先提交、审计后写入」的站点，此前**只在
ADR 里用文字登记** —— 文字不会在 CI 里失败，所以它们随时可以悄无声息地扩散。

本文件把这 7 个站点变成**可重复执行、能阻止回归**的结构化守卫。

## 两个模块的审计语义并不相同（这是最关键的事实）

| 模块 | `_audit` 助手 | 安全含义 |
|---|---|---|
| `agent_confirmation` | 只 `db.add(AgentConfirmationEvent)`，**不提交** | 提交责任在调用方；「提交在审计之前」即为两次事务 |
| `platform_executor` | 走 `audit_write`，默认 **`commit=True`** | 每次 `_audit` 本身就是一次独立提交 |

同一个 `_audit(db, ...)` 外观、完全相反的事务语义 —— 只看调用形态会得出错误结论，
所以守卫额外实现了 ``audit_helper_commits``，并把该值登记进每条例外的取证里。

## 风险分类结论（沿用 47A-23 的 A–E）

7 个站点全部是 **D 类**（需补偿机制），依据：

- `execute_confirmed` / `consume_workflow_confirmation`：凭据「消费」在 L291/L454 已提交，
  随后 `execute_tool` 执行真实工具（外部副作用），审计在其后写入。审计失败时工具已经跑过、
  凭据已经消费 —— 数据库回滚撤不回任何一样。单次凭据让**重试无法重复执行**（安全性好于
  普通端点），但审计会**静默丢失**（违反 C 类"审计不得丢失"）。
- `execute_dispatch_platform`：`svc.generate` 是真实模型调用（计费、耗时），
  `job.set_job_result` / `job.transition_job` **自身内部提交**（已用 AST 取证），
  三个审计点（失败/成功/接管）都在这些动作之后。

D 类处置属 `REPAIR-47A-25`（outbox / 补偿）审批范围，本任务**只登记、不实施**。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import audit_guard as guard

BACKEND = Path(__file__).resolve().parent.parent

#: 守卫覆盖的模块（新增模块必须同时进 SCOPE 与登记表，否则测试红）。
SCOPE = ("agent_confirmation.py", "platform_executor.py")

#: 审计站点的已批准例外。
#:
#: key = ``文件::函数:L行号``；value 必须写清「为什么现在不能修」与「谁在负责修」。
#: **新增条目必须同时给出可验证的取证（evidence），否则 test_classification_evidence_holds 会红。**
APPROVED: dict[str, dict] = {
    # ---------------- agent_confirmation.py（助手不提交，提交在调用方） -------------
    "agent_confirmation.py::execute_confirmed:318": {
        "kinds": ["post_commit_audit"],
        "classes": ["D"],
        "reason": "工具参数校验失败分支：凭据已在 L291 置 consumed 并提交，"
                  "execute_tool 已进入执行；此处审计失败无法回滚业务，"
                  "但审计缺失会导致「工具尝试过」无痕。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": False,
                     "external_effect": "execute_tool"},
    },
    "agent_confirmation.py::execute_confirmed:325": {
        "kinds": ["post_commit_audit"],
        "classes": ["D"],
        "reason": "工具被安全策略拒绝分支：同上，拒绝事件发生在信任边界上，"
                  "审计丢失比业务回滚更严重，需独立审计事务保障。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": False,
                     "external_effect": "execute_tool"},
    },
    "agent_confirmation.py::execute_confirmed:332": {
        "kinds": ["post_commit_audit"],
        "classes": ["D"],
        "reason": "成功消费分支：工具已执行（外部副作用已发生），"
                  "consume 审计在 L332 才写入并单独提交；审计失败即「执行成功但无留痕」。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": False,
                     "external_effect": "execute_tool"},
    },
    "agent_confirmation.py::consume_workflow_confirmation:483": {
        "kinds": ["post_commit_audit"],
        "classes": ["D"],
        "reason": "工作流写确认第二步：L454 已提交 consumed，L482 execute_tool 已执行，"
                  "审计在 L483 追记。Phase 10.4 工具执行不在本任务授权范围。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": False,
                     "external_effect": "execute_tool"},
    },
    # ---------------- platform_executor.py（助手自带 commit） --------------------
    "platform_executor.py::execute_dispatch_platform:146": {
        "kinds": ["post_commit_audit"],
        "classes": ["D"],
        "reason": "平台执行失败留痕：svc.generate 已真实调用（模型计费已发生），"
                  "L145 已把 attempt 置 FAILED 并提交，审计在其后；"
                  "审计失败会让「失败原因」彻底丢失，只能靠补偿重放。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": True,
                     "external_effect": "svc.generate"},
    },
    "platform_executor.py::execute_dispatch_platform:173": {
        "kinds": ["internal_commit", "post_commit_audit"],
        "classes": ["D"],
        "reason": "平台执行成功留痕：L170 已提交 SUBMITTED，且 set_job_result / "
                  "transition_job 在服务层内部各自提交（AST 取证），"
                  "审计必然晚于两次已发生的提交，路由层前移审计无效。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": True,
                     "callee_commits": ["job.set_job_result", "job.transition_job"],
                     "external_effect": "svc.generate"},
    },
    "platform_executor.py::execute_dispatch_platform:178": {
        "kinds": ["internal_commit", "post_commit_audit"],
        "classes": ["D"],
        "reason": "兜底接管留痕：与 173 同一事务位置，额外记录 prev_executor 与租约；"
                  "外部执行器失联事件的追溯完全依赖这条审计，不能丢。",
        "blocked_by": "REPAIR-47A-25",
        "evidence": {"helper_commits": True,
                     "callee_commits": ["job.set_job_result", "job.transition_job"],
                     "external_effect": "svc.generate"},
    },
}


# ----------------------------------------------------------------------
# 工具
# ----------------------------------------------------------------------
def _tree(name: str) -> ast.Module:
    return ast.parse((BACKEND / name).read_text(encoding="utf-8"))


def _findings() -> dict[str, set[str]]:
    """返回 ``key -> {kind...}``。多个规则命中同一行时合并，不丢信息。"""
    out: dict[str, set[str]] = {}
    for name in SCOPE:
        for site in guard.scan_file(BACKEND / name, BACKEND):
            key = f"{name}::{site.func}:{site.lineno}"
            out.setdefault(key, set()).add(site.kind)
    return out


# ----------------------------------------------------------------------
# 1. 七个站点确实进入守卫
# ----------------------------------------------------------------------
class TestScopeCoverage:
    def test_scope_files_exist(self):
        missing = [n for n in SCOPE if not (BACKEND / n).is_file()]
        assert missing == [], f"守卫覆盖清单里的文件不存在：{missing}"

    def test_seven_audit_sites_are_guarded(self):
        """R1 在该两模块上恰好命中 7 个审计点（4 + 3），不多不少。"""
        sites = set()
        for name in SCOPE:
            for s in guard.post_commit_audit_sites(_tree(name)):
                sites.add(f"{name}::{s.func}:{s.lineno}")
        assert len(sites) == 7, f"预期 7 个站点，实得 {len(sites)}：{sorted(sites)}"
        assert sum(1 for k in sites if k.startswith("agent_confirmation.py")) == 4
        assert sum(1 for k in sites if k.startswith("platform_executor.py")) == 3

    def test_no_unregistered_findings(self):
        """未登记的事务模式必须报错，不能自动放行。"""
        unregistered = sorted(set(_findings()) - set(APPROVED))
        assert unregistered == [], (
            "以下位置属于未经批准的事务模式，必须先按 A–E 分类并登记理由："
            f"{unregistered}")

    def test_registry_is_not_stale(self):
        """登记了但已不再命中 → 说明代码已改，登记表必须同步收缩。"""
        flagged = set(_findings())
        stale = sorted(set(APPROVED) - flagged)
        assert stale == [], f"以下登记条目已失效，请删除或更新：{stale}"

    def test_registry_kinds_are_exact(self):
        """同一行的多条规则命中必须全部登记（防止只登记 R1 漏掉 R3）。"""
        findings = _findings()
        mismatched = {
            key: {"expected": sorted(APPROVED.get(key, {}).get("kinds", [])),
                  "actual": sorted(kinds)}
            for key, kinds in findings.items()
            if sorted(APPROVED[key].get("kinds", [])) != sorted(kinds)
        }
        assert mismatched == {}, f"命中规则与登记不一致：{mismatched}"


# ----------------------------------------------------------------------
# 2. 登记的例外必须可执行、可追溯、有取证
# ----------------------------------------------------------------------
class TestRegistryQuality:
    def test_entries_are_actionable(self):
        bad = {}
        for key, meta in APPROVED.items():
            problems = []
            classes = meta.get("classes") or []
            if not classes or any(c not in "ABCDE" for c in classes):
                problems.append(f"classes={classes}")
            if len(meta.get("reason", "")) < 20:
                problems.append("reason 过短")
            if not meta.get("blocked_by", "").startswith("REPAIR-"):
                problems.append(f"blocked_by={meta.get('blocked_by')}")
            if not meta.get("evidence"):
                problems.append("缺 evidence")
            if problems:
                bad[key] = problems
        assert bad == {}, f"登记条目不合格：{bad}"

    @pytest.mark.parametrize("key", sorted(APPROVED))
    def test_classification_evidence_holds(self, key):
        """逐条验证「现在仍修不了」的取证，而不是只信文字。

        三件事必须仍成立：
        1. 该模块 `_audit` 的提交语义与登记一致（False=靠调用方 / True=自带提交）；
        2. 声明「服务层内部提交」的被调函数，其函数体确实含 `db.commit()`；
        3. 声明「外部副作用」的调用确实存在于审计点之前。
        """
        name, rest = key.split("::")
        func, lineno = rest.rsplit(":", 1)
        lineno = int(lineno)
        tree = _tree(name)
        ev = APPROVED[key]["evidence"]

        assert guard.audit_helper_commits(tree) is ev["helper_commits"], (
            f"{key}: `_audit` 的提交语义已变化，D 类结论需要重新论证")

        for ref in ev.get("callee_commits", []):
            module, fn = ref.split(".")
            target = guard._resolve_module_file(module, BACKEND)
            assert target is not None, f"{key}: 找不到模块 {module}"
            assert guard._function_commits(target, fn), (
                f"{key}: {ref} 已不再自行提交，请重新分类（可能可降为 A 类）")

        effect = ev.get("external_effect")
        if effect:
            fn_node = next((n for n in ast.walk(tree)
                            if isinstance(n, ast.FunctionDef) and n.name == func), None)
            assert fn_node is not None, f"{key}: 函数 {func} 不存在"
            call_lines = [n.lineno for n in ast.walk(fn_node)
                          if isinstance(n, ast.Call)
                          and effect.split(".")[-1] in ast.unparse(n)]
            assert call_lines, f"{key}: 未找到外部副作用调用 {effect}"
            assert min(call_lines) < lineno, (
                f"{key}: {effect} 不再早于审计点，外部副作用前提已不成立")


# ----------------------------------------------------------------------
# 3. 守卫本身必须有效（人为构造违规代码要能红）
# ----------------------------------------------------------------------
class TestGuardSelfCheck:
    def test_fails_on_post_commit_audit(self):
        bad = ast.parse(
            "def f(db, row):\n"
            "    row.ok = 1\n"
            "    db.commit()\n"
            "    _audit(db, entity_id=row.id)\n"
        )
        hits = guard.post_commit_audit_sites(bad)
        assert [(h.func, h.lineno) for h in hits] == [("f", 4)]

    def test_passes_on_audit_before_commit(self):
        good = ast.parse(
            "def f(db, row):\n"
            "    row.ok = 1\n"
            "    _audit(db, entity_id=row.id)\n"
            "    db.commit()\n"
        )
        assert guard.post_commit_audit_sites(good) == []

    def test_passes_on_explicitly_deferred_commit(self):
        good = ast.parse(
            "def f(db, row):\n"
            "    db.commit()\n"
            "    _audit(db, entity_id=row.id, commit=False)\n"
        )
        assert guard.post_commit_audit_sites(good) == []

    def test_detects_silent_swallow(self):
        """R2 命中空 ``except`` 体。

        行号口径：CPython 的 ``ExceptHandler.lineno`` 指向 **``except`` 关键字那一行**
        （此处为 4），不是函数体里 ``pass`` 所在行（5）。本用例最初把预期写成 ``pass``
        行而失败 —— 那是**对 AST 行归属的误解**，不是检测失效，故按实现口径固化：
        报 ``except`` 行对审阅者更直接（一眼看到「这个处理器吞掉了」），且该归属在
        CPython 各版本稳定。断言同时校验 ``detail``，防止有人把命中改成「任何 except」。
        """
        bad = ast.parse(
            "def _audit(db):\n"
            "    try:\n"
            "        go()\n"
            "    except Exception:\n"
            "        pass\n"
        )
        hits = guard.silent_audit_swallow(bad)
        assert [(h.func, h.lineno) for h in hits] == [("_audit", 4)]
        assert "pass/..." in hits[0].detail

    def test_silent_swallow_also_flags_ellipsis_body(self):
        """``except ...: ...`` 与 ``pass`` 等价，同样必须命中。"""
        bad = ast.parse(
            "def _audit(db):\n"
            "    try:\n"
            "        go()\n"
            "    except Exception:\n"
            "        ...\n"
        )
        assert len(guard.silent_audit_swallow(bad)) == 1

    def test_silent_swallow_ignores_non_empty_body(self):
        """精度：处理器体里有任何真实语句就不算静默吞掉。"""
        for body in ("logging.warning('x')", "raise", "return None"):
            tree = ast.parse(
                "def _audit(db):\n"
                "    try:\n"
                "        go()\n"
                "    except Exception:\n"
                f"        {body}\n"
            )
            assert guard.silent_audit_swallow(tree) == [], body

    def test_accepts_logging_handler(self):
        good = ast.parse(
            "def _audit(db):\n"
            "    try:\n"
            "        go()\n"
            "    except Exception:\n"
            "        logger.error('x')\n"
        )
        assert guard.silent_audit_swallow(good) == []

    def test_detects_internal_commit_callee(self):
        """服务层内部提交必须被识别，且**不能**被误判为同事务。"""
        tree = ast.parse(
            "from job import set_job_result\n"
            "def f(db, attempt):\n"
            "    set_job_result(db, 1, {}), \n"
            "    _audit(db, entity_id=attempt.id)\n"
        )
        hits = guard.internal_commit_before_audit(tree, BACKEND)
        assert [h.func for h in hits] == ["f"]
        assert "job.set_job_result" in hits[0].detail

    def test_does_not_flag_non_committing_callee(self):
        """精度：被调函数自身不提交时不得误报（否则守卫会被噪音淹掉）。"""
        tree = ast.parse(
            "from rbac import has_permission\n"
            "def f(db, principal):\n"
            "    ok = has_permission(db, 1, principal.id, 'x')\n"
            "    _audit(db, entity_id=principal.id)\n"
        )
        assert guard.internal_commit_before_audit(tree, BACKEND) == []

    def test_detects_permission_exception_as_500(self):
        bad = ast.parse(
            "def f(request):\n"
            "    try:\n"
            "        go()\n"
            "    except PermissionError:\n"
            "        raise HTTPException(500, 'boom')\n"
        )
        hits = guard.permission_exception_as_500(bad)
        assert [h.func for h in hits] == ["f"]

    def test_detects_permission_exception_as_500_keyword_form(self):
        """本仓真实写法是 ``status_code=500`` 关键字形式。

        负向控制暴露过这个盲点：只查位置参数时，真实代码形态整体漏检，而合成的
        ``HTTPException(500, 'x')`` 却通过 —— 「测试绿但守卫没用」的典型形态。
        """
        for call in ("raise HTTPException(status_code=500, detail='boom')",
                     "raise HTTPException(status_code=HTTP_500_INTERNAL_SERVER_ERROR)",
                     "raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)"):
            bad = ast.parse(
                "def f(request):\n"
                "    try:\n"
                "        go()\n"
                "    except PermissionDenied as exc:\n"
                f"        {call}\n"
            )
            assert guard.permission_exception_as_500(bad), call

    def test_does_not_flag_permission_403(self):
        """精度：正确映射成 403 的处理不得误报。"""
        good = ast.parse(
            "def f(request):\n"
            "    try:\n"
            "        go()\n"
            "    except PermissionDenied:\n"
            "        raise HTTPException(status_code=403, detail='no')\n"
        )
        assert guard.permission_exception_as_500(good) == []

    def test_no_permission_500_in_scope(self):
        """本任务范围内当前不存在「权限异常→500」（规则仍在岗，防未来引入）。"""
        findings = []
        for name in SCOPE:
            findings += guard.permission_exception_as_500(_tree(name))
        assert findings == [], f"发现权限异常被降级为 500：{findings}"

    def test_audit_helper_semantics_are_opposite(self):
        """把「同形不同义」这一事实钉死，防止有人用一套判断套两个模块。"""
        assert guard.audit_helper_commits(_tree("agent_confirmation.py")) is False
        assert guard.audit_helper_commits(_tree("platform_executor.py")) is True


# ----------------------------------------------------------------------
# 4. 与 REPAIR-47A-23 守卫互校（两份实现互为交叉验证）
# ----------------------------------------------------------------------
class TestCrossCheckWith47A23:
    def test_scanner_agrees_with_47a23_on_routers(self):
        """同一批 routers 文件，两套独立实现必须给出完全相同的结果。

        47A-23 的守卫保持独立实现（不共享代码）是刻意的：两份实现互为交叉验证，
        任一方改动引入偏差都会被这条用例抓到。
        """
        from test_repair47a23_audit_transaction import _post_commit_audit_sites

        routers = BACKEND / "routers"
        mismatched = []
        for path in sorted(routers.glob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            legacy = sorted(_post_commit_audit_sites(tree))
            new = sorted(f"{s.func}:{s.lineno}"
                         for s in guard.post_commit_audit_sites(tree))
            if legacy != new:
                mismatched.append({"file": path.name,
                                   "47a23": legacy, "47a28": new})
        assert mismatched == [], f"两套守卫结果不一致：{mismatched}"
