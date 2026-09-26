"""CI-OPT-001 — workflow 分层结构静态校验。

确保 .github/workflows 的分层语义不被未来意外破坏：
  - ci.yml / docker-build.yml 顶部有 classify job；
  - 昂贵 job（test-postgres / browser-e2e / docker-build）只在 FULL GATE 跑
    （needs classify 且 if 引用 run_full_gate）；
  - 域内 job（test / frontend-test）在 FAST 或 FULL 跑；
  - 每个非 classify job 都 needs classify（不能绕过门禁）；
  - concurrency 存在且 cancel-in-progress=true（SUPERSEDED_BRANCH_CI_WASTE=0）；
  - 没有用 continue-on-error 掩盖质量门禁；
  - release.yml 不被降级（仍校验全部 5 个 required check，failure 永不放行）。

只读校验（PyYAML 已在 backend requirements 中），不执行任何 CI。
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[2]
_WF = _REPO / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((_WF / name).read_text(encoding="utf-8"))


# PyYAML 会把 YAML 顶层键 `on` 解析为布尔 True（YAML 1.1），做兼容取值。
def _on(doc: dict) -> dict:
    return doc.get("on", doc.get(True, {})) or {}


def _jobs(doc: dict) -> dict:
    return doc.get("jobs", {}) or {}


def _job_if(job: dict) -> str:
    return str(job.get("if", "") or "")


def _job_needs(job: dict) -> list[str]:
    n = job.get("needs", [])
    if isinstance(n, str):
        return [n]
    return list(n or [])


# --- ci.yml 结构 -------------------------------------------------------------
def test_ci_has_classify_job_first():
    jobs = _jobs(_load("ci.yml"))
    assert "classify" in jobs, "ci.yml 缺少 classify job"
    # 所有非 classify job 都必须 needs classify（不能绕过门禁）
    for name, job in jobs.items():
        if name == "classify":
            continue
        assert "classify" in _job_needs(job), f"job {name} 未 needs classify"


def test_ci_expensive_jobs_full_gate_only():
    jobs = _jobs(_load("ci.yml"))
    for name in ("test-postgres", "browser-e2e"):
        cond = _job_if(jobs[name])
        assert "run_full_gate" in cond, f"{name} 必须只在 FULL GATE 跑: {cond!r}"
        # 不能在 FAST 层就触发（防止昂贵 CI 被域内变更拉起）
        assert "run_fast" not in cond.replace("run_full_gate", ""), (
            f"{name} 不应被 FAST 层触发: {cond!r}")


def test_ci_domain_jobs_fast_or_full():
    jobs = _jobs(_load("ci.yml"))
    for name in ("test", "frontend-test"):
        cond = _job_if(jobs[name])
        assert "run_full_gate" in cond, f"{name} 必须在 FULL 跑: {cond!r}"
        assert "run_fast" in cond, f"{name} 必须在 FAST 跑: {cond!r}"


def test_ci_docs_gate_present():
    jobs = _jobs(_load("ci.yml"))
    assert "docs-gate" in jobs, "缺少 docs-gate job"
    assert "run_docs_gate" in _job_if(jobs["docs-gate"])


def test_ci_classify_outputs_gate_booleans():
    jobs = _jobs(_load("ci.yml"))
    outs = jobs["classify"].get("outputs", {}) or {}
    for key in ("gate", "run_docs_gate", "run_fast_backend",
                "run_fast_frontend", "run_full_gate"):
        assert key in outs, f"classify 缺少 output {key}"


def test_ci_concurrency_cancels_superseded():
    doc = _load("ci.yml")
    conc = doc.get("concurrency", {}) or {}
    assert conc.get("cancel-in-progress") is True, (
        "ci.yml 必须 cancel-in-progress=true（SUPERSEDED_BRANCH_CI_WASTE=0）")
    assert "group" in conc


def test_ci_no_continue_on_error_masking():
    # 质量门禁绝不用 continue-on-error 掩盖（FAKE_CI_SUCCESS=0）。
    # 仅 classify 之外的门禁 job 不允许 continue-on-error: true。
    jobs = _jobs(_load("ci.yml"))
    for name, job in jobs.items():
        assert job.get("continue-on-error") is not True, (
            f"job {name} 不得 continue-on-error=true")


# --- docker-build.yml 结构 ---------------------------------------------------
def test_docker_build_full_gate_only():
    jobs = _jobs(_load("docker-build.yml"))
    assert "classify" in jobs
    assert "docker-build" in jobs
    cond = _job_if(jobs["docker-build"])
    assert "run_full_gate" in cond, f"docker-build 必须只在 FULL GATE: {cond!r}"
    assert "classify" in _job_needs(jobs["docker-build"])


def test_docker_build_concurrency():
    doc = _load("docker-build.yml")
    conc = doc.get("concurrency", {}) or {}
    assert conc.get("cancel-in-progress") is True


# --- release.yml 不降级 -------------------------------------------------------
def test_release_not_downgraded():
    doc = _load("release.yml")
    text = (_WF / "release.yml").read_text(encoding="utf-8")
    # 仍校验全部 5 个 required check
    for chk in ("test", "test-postgres", "frontend-test", "browser-e2e", "docker-build"):
        assert chk in text, f"release.yml 缺少 required check {chk}"
    # failure 永不放行
    assert "failure is never acceptable" in text or "never acceptable" in text
    # release 只在 tag push 触发，且无 concurrency 取消（tag 不可被打断降级）
    on = _on(doc)
    assert "push" in on
    assert "tags" in (on.get("push") or {})


# --- 所有 workflow 顶层不再是无条件全量触发 ----------------------------------
@pytest.mark.parametrize("wf", ["ci.yml", "docker-build.yml"])
def test_workflow_dispatch_supports_phase_seal(wf):
    on = _on(_load(wf))
    assert "workflow_dispatch" in on, f"{wf} 必须支持 workflow_dispatch（Phase Seal）"
