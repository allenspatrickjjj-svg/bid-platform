"""REPAIR-47A-34 — 编排器嵌套提交消除（F-5）结构守卫。

`proposal_generation_orchestrator.advance_section_external` 通过
`ExternalAgentGateway.import_result_as_draft(..., commit=False)` 把草稿导入并入
编排器自己的单次提交，避免网关内部 commit 将事务切成两段。
"""
from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

from external_agent_gateway import ExternalAgentGateway
from proposal_generation_orchestrator import ProposalGenerationOrchestrator

BACKEND = Path(__file__).resolve().parent.parent


def test_gateway_import_supports_commit_opt_out():
    sig = inspect.signature(ExternalAgentGateway.import_result_as_draft)
    assert "commit" in sig.parameters
    assert sig.parameters["commit"].default is True
    src = inspect.getsource(ExternalAgentGateway.import_result_as_draft)
    assert "if commit:" in src
    # commit 为可选的最终提交；不再是无条件提交
    assert src.count("self.db.commit()") == 2  # 1 处 Gate B 失效复位（无条件）+ 1 处 if commit 内


def test_orchestrator_defers_gateway_commit_for_atomic_audit():
    src = textwrap.dedent(inspect.getsource(ProposalGenerationOrchestrator.advance_section_external))
    assert "import_result_as_draft(task_id=agent_task.task_id," in src
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "import_result_as_draft"]
    assert len(calls) == 1
    assert any(k.arg == "commit" and getattr(k.value, "value", None) is False
               for k in calls[0].keywords), "必须显式 commit=False，由编排器统一提交"
