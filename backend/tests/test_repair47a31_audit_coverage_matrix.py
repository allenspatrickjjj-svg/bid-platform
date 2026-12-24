"""REPAIR-47A-31：审计写入覆盖率与自动守卫盲区治理。

本文件锁死三件事：

1. **入口识别范围**：`AUDIT_ENTRY_NAMES_EXTENDED` 必须覆盖全仓实测的 13 个
   非 R1 入口名；少一个意味着该类调用点重新变成结构盲区。
2. **R6（未登记入口在业务提交后自提交）与 R7（空审计实现）的真实命中集**：
   逐个站点登记理由，正反两向断言（不许新增、也不许留下过期条目）。
3. **语义判定不靠名字**：`_module_entry_self_commits` 对两个同形不同义的助手
   必须给出相反结论 —— `routers/crud._audit_write` 自带提交、
   `external_agent_gateway._write_audit` 不自提交。

配套负向控制（合成 AST，不落盘）证明两条新规则确实会红、也确实会放过合规形态。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import audit_guard as guard

BACKEND = Path(__file__).resolve().parent.parent

#: 全仓普查（REPAIR-47A-31 第二阶段）得到的非 R1 入口名。少一个即判定回归。
EXPECTED_EXTENDED_ONLY = {
    "audit_write", "_audit_write", "_audit_account", "_audit_route",
    "_audit_denied", "_audit_draft_denied", "_write_audit",
    "_write_decision_audit", "_write_apply_audit", "_log_audit_event",
    "_log_checkpoint_to_audit", "persist_audit_event", "_security_event",
}

#: R6 命中台账。class 只有两种取值：
#: 注（2026-12-24 入库）：原登记的 crud.py 8 处 + proposal_generation.py 2 处已由
#: REPAIR-47A-33（dfef48a）修为「flush → audit(commit=False) → 单次 commit」，
#: 扫描器不再命中，故按「不许留下过期条目」从台账移除。
#:   D = 审查过的设计决策（账号安全事件发生在租户上下文之前，AuditLog.tenant_id
#:       非空不适用；`_audit_account` 的 docstring 明示「事件单独提交保证不丢」）；
#:   C = 真实缺陷，已知未修，需单独任务处理（业务已提交 → 审计独立提交）。
R6_LEDGER: dict[str, dict] = {
    "auth.py::change_password:_audit_account": {
        "class": "D", "line": 149,
        "reason": "账号安全事件写 GovernanceEvent（tenant_id 可空），与业务不同事务是"
                  "刻意设计：登录/改密发生在租户上下文之前，绑进业务事务会导致"
                  "「账号已改但审计因租户缺失而丢」。"},
    "auth.py::create_user:_audit_account": {
        "class": "D", "line": 192, "reason": "同上：建号属账号安全事件，GovernanceEvent 独立提交，不并入业务事务。"},
    "auth.py::update_user:_audit_account": {
        "class": "D", "line": 229, "reason": "同上：改号属账号安全事件，GovernanceEvent 独立提交，不并入业务事务。"},
    "auth.py::delete_user:_audit_account": {
        "class": "D", "line": 246, "reason": "同上：删号属账号安全事件，GovernanceEvent 独立提交，不并入业务事务。"},
}

#: R7 命中台账：名为写审计、函数体不产生任何持久化。
#:
#: REPAIR-47A-32 已修复原先的两条，因此台账必须为空 —— 台账是「已知缺陷登记」，
#: 缺陷被真正修掉后台账要收缩；不能靠往台账里加条目来消掉命中（那等于放宽门禁）。
#: 两条已修条目的回归保护见 ``R7_FIXED`` 与 ``TestR7RealSites``。
R7_LEDGER: dict[tuple[str, str], dict] = {}

#: 已修复条目：必须持续「有写入证据」，否则会退回空实现。
R7_FIXED = {
    ("agent_governance/audit_center.py", "record_event"): (
        "REPAIR-47A-32：改为 ExecutionPersistenceService.persist_audit_event → "
        "ai_execution_events，并按 commit 参数 flush/commit；读路径改为查库。"),
    ("execution_runtime/checkpoint.py", "_log_checkpoint_to_audit"): (
        "REPAIR-47A-32：写入 CHECKPOINT_SAVED 事件（event_id=<checkpoint_id>-saved），"
        "execution_id 落列、checkpoint_id 落 details；失败上抛不吞。"),
}


def _tree(name: str) -> ast.Module:
    return ast.parse((BACKEND / name).read_text(encoding="utf-8"))


def _p(src: str) -> ast.Module:
    return ast.parse(src)


class TestEntryRecognition:
    """入口识别范围：少一个名字 = 一类调用点重新变成盲区。"""

    def test_extended_names_cover_all_census_names(self):
        extended = set(guard.AUDIT_ENTRY_NAMES_EXTENDED)
        missing = sorted(EXPECTED_EXTENDED_ONLY - extended)
        assert not missing, f"以下入口名未被守卫识别，将重新变成结构盲区：{missing}"

    def test_r1_default_names_unchanged(self):
        """R1 默认名单必须保持两个名字 —— 47A-23 的交叉验证依赖它。"""
        assert guard.AUDIT_ENTRY_NAMES == ("_audit", "record_audit")

    def test_generic_names_stay_out(self):
        """`_event` / `record_event` 名字过于通用，不得进入 R6 的匹配集。"""
        assert "_event" not in guard.AUDIT_ENTRY_NAMES_EXTENDED
        assert "record_event" not in guard.AUDIT_ENTRY_NAMES_EXTENDED
        # 但必须进入 R7 的检查集，否则两处空实现无法被发现
        assert "_event" in guard.WRITE_CHECK_ENTRY_NAMES
        assert "record_event" in guard.WRITE_CHECK_ENTRY_NAMES


class TestAttributeFormVisibility:
    """REPAIR-47A-31 修复的实现缺陷：`self._audit(...)` 曾 100% 不可见。"""

    def test_attribute_form_is_collected(self):
        tree = _p("""
class C:
    def go(self):
        self._audit(action="x")
""")
        fn = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "go"][0]
        assert len(guard._audit_calls(fn)) == 1

    def test_attribute_form_participates_in_r1(self):
        tree = _p("""
class C:
    def go(self, db):
        db.commit()
        self._audit(action="x")
""")
        assert [s.kind for s in guard.post_commit_audit_sites(tree)] == ["post_commit_audit"]

    def test_bare_form_still_works(self):
        tree = _p("""
def f(db):
    db.commit()
    _audit(action="x")
""")
        assert [s.kind for s in guard.post_commit_audit_sites(tree)] == ["post_commit_audit"]


class TestHelperSemanticsNotByName:
    """同形不同义：必须读函数体，不能按名字推断提交语义。"""

    def test_crud_helper_self_commits(self):
        assert guard._module_entry_self_commits(_tree("routers/crud.py"), "_audit_write") is True

    def test_auth_helper_self_commits(self):
        assert guard._module_entry_self_commits(_tree("routers/auth.py"), "_audit_account") is True

    def test_proposal_helper_self_commits(self):
        assert guard._module_entry_self_commits(
            _tree("routers/proposal_generation.py"), "_audit_route") is True

    def test_gateway_helper_does_not_commit(self):
        """`_write_audit` 只 add+flush，提交责任在调用方 —— 名字像「写审计」≠ 自提交。"""
        assert guard._module_entry_self_commits(
            _tree("external_agent_gateway.py"), "_write_audit") is False

    def test_orchestrator_helper_does_not_commit(self):
        assert guard._module_entry_self_commits(
            _tree("proposal_generation_orchestrator.py"), "_write_audit") is False


class TestR6RealSites:
    """R6 的真实命中集必须与台账逐一对应，双向断言。"""

    def _found(self) -> dict[str, dict]:
        out = {}
        for path in sorted((BACKEND / "routers").glob("*.py")):
            for site in guard.unregistered_entry_post_commit(_tree(f"routers/{path.name}")):
                entry = site.detail.split("()")[0]
                out[f"{path.name}::{site.func}:{entry}"] = {
                    "line": site.lineno, "kind": site.kind}
        return out

    def test_hit_set_matches_ledger_exactly(self):
        found = self._found()
        assert set(found) == set(R6_LEDGER), (
            f"新增命中（未登记）：{sorted(set(found) - set(R6_LEDGER))}；"
            f"过期条目（已修复或已消失）：{sorted(set(R6_LEDGER) - set(found))}")

    def test_ledger_lines_match_source(self):
        found = self._found()
        for key, meta in R6_LEDGER.items():
            assert found[key]["line"] == meta["line"], (
                f"{key} 行号已漂移：台账 {meta['line']} ≠ 实际 {found[key]['line']}")

    def test_ledger_has_no_unknown_class(self):
        classes = {m["class"] for m in R6_LEDGER.values()}
        assert classes <= {"C", "D"}, f"出现未定义分类：{classes}"

    def test_every_entry_has_reason(self):
        for key, meta in R6_LEDGER.items():
            assert len(meta["reason"]) >= 20, f"{key} 缺少可评审的理由"

    def test_no_unfixed_c_entries_remain(self):
        """C 类 = 已知未修缺陷（业务已提交 → 审计独立提交）。

        原登记的 crud.py 8 处 + proposal_generation.py 2 处已由 REPAIR-47A-33
        （dfef48a：flush → audit(commit=False) → 单次 commit）修复，扫描器不再命中，
        已按「不许留下过期条目」从台账移除；台账 C 类应为空。若确有新增未修缺陷，
        须先登记任务并评审，不能悄悄归到 D（设计决策）里。
        """
        c_entries = {k for k, m in R6_LEDGER.items() if m["class"] == "C"}
        assert c_entries == set(), f"C 类（已知未修）应为空，实得 {sorted(c_entries)}"

    def test_auth_cases_are_design_decisions(self):
        d_entries = {k for k, m in R6_LEDGER.items() if m["class"] == "D"}
        assert d_entries == {
            "auth.py::change_password:_audit_account",
            "auth.py::create_user:_audit_account",
            "auth.py::update_user:_audit_account",
            "auth.py::delete_user:_audit_account",
        }


class TestR7RealSites:
    """R7：名为写审计实为空实现。"""

    def _found(self) -> set[tuple[str, str]]:
        out = set()
        for path in sorted(BACKEND.rglob("*.py")):
            rel = path.relative_to(BACKEND)
            if any(x in rel.parts for x in ("tests", "__tests__", "__pycache__")):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for site in guard.audit_entry_without_write(tree):
                if site.kind == "audit_entry_noop":
                    out.add((str(rel).replace("\\", "/"), site.func))
        return out

    def test_hit_set_matches_ledger_exactly(self):
        found = self._found()
        assert found == set(R7_LEDGER), (
            f"未登记的空实现：{sorted(found - set(R7_LEDGER))}；"
            f"已不存在的条目：{sorted(set(R7_LEDGER) - found)}")
        assert found == set(), "REPAIR-47A-32 后不应再有名为写审计的空实现"

    def test_fixed_entries_still_write(self):
        """已修复条目必须持续带写入证据，否则会静默退回空实现。"""
        assert len(R7_FIXED) == 2, "已修复台账被意外改动"
        for rel, func in R7_FIXED:
            tree = _tree(rel)
            hits = [s for s in guard.audit_entry_without_write(tree)
                    if s.func == func]
            assert not hits, f"{rel}::{func} 又变成空实现（{hits}）"

    def test_checkpoint_audit_links_execution_and_checkpoint(self):
        """检查点审计必须同时携带 execution_id 与 checkpoint_id，才能双向反查。"""
        tree = _tree("execution_runtime/checkpoint.py")
        fn = [n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef)
              and n.name == "_log_checkpoint_to_audit"][0]
        text = ast.unparse(fn)
        assert "persist_audit_event" in text
        assert "checkpoint_id" in text
        assert "execution_id" in text


class TestNegativeControls:
    """负向控制：规则必须会对违规形态变红，也必须放过合规形态。

    这些用例在内存里构造 AST，不写磁盘，因此不会污染工作树。
    """

    def test_r6_fires_on_self_committing_helper(self):
        tree = _p("""
def _audit_write(db, tenant_id, *, action, user):
    from observability import record_audit
    record_audit(db, tenant_id, user_id=1, entity_type="x", action=action)


def endpoint(db, tenant_id, user):
    db.commit()
    _audit_write(db, tenant_id, action="create", user=user)
""")
        hits = guard.unregistered_entry_post_commit(tree)
        assert [s.kind for s in hits] == ["unregistered_entry_post_commit"]
        assert hits[0].func == "endpoint"

    def test_r6_silent_on_non_committing_helper(self):
        """`_write_audit` 只 add+flush，后续 commit 会一并提交 → 不是缺陷。"""
        tree = _p("""
def _write_audit(self, *, action):
    self.db.add(_row(action))
    self.db.flush()


def endpoint(self):
    self.db.commit()
    self._write_audit(action="x")
    self.db.commit()
""")
        assert guard.unregistered_entry_post_commit(tree) == []

    def test_r6_silent_when_no_earlier_commit(self):
        tree = _p("""
def _audit_write(db, tenant_id, *, action):
    from observability import record_audit
    record_audit(db, tenant_id, entity_type="x", action=action)


def endpoint(db, tenant_id):
    _audit_write(db, tenant_id, action="create")
    db.commit()
""")
        assert guard.unregistered_entry_post_commit(tree) == []

    def test_r6_silent_on_delayed_commit(self):
        tree = _p("""
def _audit_write(db, tenant_id, *, action):
    from observability import record_audit
    record_audit(db, tenant_id, entity_type="x", action=action)


def endpoint(db, tenant_id):
    db.commit()
    _audit_write(db, tenant_id, action="create", commit=False)
""")
        assert guard.unregistered_entry_post_commit(tree) == []

    def test_r7_fires_on_pass_body(self):
        tree = _p("""
def _log_checkpoint_to_audit(execution_id, checkpoint):
    \"\"\"Log checkpoint to audit trail.\"\"\"
    # In real implementation, add to audit logs
    pass
""")
        hits = guard.audit_entry_without_write(tree)
        assert [(s.kind, s.func) for s in hits] == [("audit_entry_noop", "_log_checkpoint_to_audit")]

    def test_r7_fires_on_memory_only_append(self):
        tree = _p("""
class Center:
    def record_event(self, event):
        self._pending_records.append(event)
""")
        assert [s.kind for s in guard.audit_entry_without_write(tree)] == ["audit_entry_noop"]

    def test_r7_silent_on_real_write(self):
        tree = _p("""
def record_audit(db, tenant_id, *, action):
    db.add(_row(action))
    db.commit()
""")
        assert guard.audit_entry_without_write(tree) == []

    def test_r7_silent_on_delegation(self):
        tree = _p("""
def _security_event(db, action, actor_id):
    from governance import _event
    _event(db, action, actor_id)
""")
        assert guard.audit_entry_without_write(tree) == []

    def test_r2_now_covers_other_entry_names(self):
        tree = _p("""
def _write_audit(self, *, action):
    try:
        self.db.add(_row(action))
    except Exception:
        pass
""")
        assert [s.kind for s in guard.silent_audit_swallow(tree)] == ["silent_swallow"]

    def test_r2_silent_when_handler_logs(self):
        tree = _p("""
def _write_audit(self, *, action):
    try:
        self.db.add(_row(action))
    except Exception:
        logger.error("audit failed")
""")
        assert guard.silent_audit_swallow(tree) == []


class TestNoContractDrift:
    """改动守卫不得改变既有契约的结果。"""

    def test_47a28_scope_still_seven_post_commit_sites(self):
        sites = set()
        for name in ("agent_confirmation.py", "platform_executor.py"):
            for s in guard.post_commit_audit_sites(_tree(name)):
                sites.add(f"{name}::{s.func}:{s.lineno}")
        assert len(sites) == 7, f"47A-28 的 7 站点契约被破坏：{sorted(sites)}"

    def test_routers_post_commit_parity_with_47a23(self):
        """R1 在 routers 上的结果必须仍与 47A-23 的独立实现逐条一致。"""
        from test_repair47a23_audit_transaction import _post_commit_audit_sites

        mismatched = []
        for path in sorted((BACKEND / "routers").glob("*.py")):
            tree = _tree(f"routers/{path.name}")
            theirs = set(_post_commit_audit_sites(tree))
            ours = {f"{s.func}:{s.lineno}" for s in guard.post_commit_audit_sites(tree)}
            if theirs != ours:
                mismatched.append((path.name, sorted(theirs - ours), sorted(ours - theirs)))
        assert not mismatched, f"两套实现出现分歧：{mismatched}"

    def test_r1_does_not_see_extended_entry_names(self):
        """R6 的扩展不得泄漏进 R1（否则 47A-23 台账会整体失配）。"""
        tree = _p("""
def _audit_write(db, tenant_id, *, action, user):
    from observability import record_audit
    record_audit(db, tenant_id, user_id=1, entity_type="x", action=action)


def endpoint(db, tenant_id):
    db.commit()
    _audit_write(db, tenant_id, action="create", user=None)
""")
        assert guard.post_commit_audit_sites(tree) == []
        assert len(guard.unregistered_entry_post_commit(tree)) == 1
