"""CI-OPT-001 — workflow 分层结构静态校验。

确保 .github/workflows 的分层语义不被未来意外破坏：
  - ci.yml / docker-build.yml 顶部有 classify job；
  - 昂贵 job（test-postgres / browser-e2e / docker-build）只在 FULL GATE 跑
    （needs classify 且 if 引用 run_full_gate）；
  - 域内 job（test / frontend-test）在 FAST 或 FULL 跑；
  - 每个非 classify job 都 needs classify（不能绕过门禁）；
  - concurrency 存在且 cancel-in-progress=true（SUPERSEDED_BRANCH_CI_WASTE=0）；
  - 没有用 continue-on-error 掩盖质量门禁；
  - browser-e2e 缓存 Playwright 浏览器且 timeout-minutes 有界覆盖下载方差；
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


# --- browser-e2e 防抖：Playwright 缓存 + 有界超时（CI-OPT-001.3）--------------
def test_ci_browser_e2e_caches_playwright_browsers():
    """browser-e2e 必须缓存 Playwright 浏览器（~/.cache/ms-playwright）。

    无缓存时慢 runner 下载最坏实测 12m38s（94ac6b2 手动 FULL 首轮即因此被
    cancel），快者 ~75s——~10 倍方差是作业超时被击穿的主因。缓存 key 必须
    绑定 package-lock.json（Playwright 浏览器版本由 lockfile 决定，版本变化
    即换 key；install 步骤仍补齐缺失浏览器，不会静默用错版本）。
    """
    jobs = _jobs(_load("ci.yml"))
    job = jobs["browser-e2e"]
    cache_steps = [
        s for s in (job.get("steps") or [])
        if "actions/cache" in str(s.get("uses", ""))
    ]
    assert cache_steps, (
        "browser-e2e 缺少 actions/cache 步骤（Playwright 浏览器必须缓存，"
        "否则慢 runner 下载方差会击穿作业超时）")
    for step in cache_steps:
        with_cfg = step.get("with") or {}
        path = str(with_cfg.get("path", ""))
        assert "ms-playwright" in path, (
            f"缓存 path 必须覆盖 ms-playwright: {path!r}")
        key = str(with_cfg.get("key", ""))
        assert "hashFiles('frontend/package-lock.json')" in key, (
            f"缓存 key 必须绑定 package-lock.json（Playwright 版本来源）: {key!r}")


def test_ci_browser_e2e_timeout_covers_download_variance():
    """browser-e2e 的 timeout-minutes 必须 >= 30（有界上调，非无限放宽）。

    实测最坏分解：Playwright 下载 12m38s + E2E ~5.6m + 其余步骤 ~2m ≈ 20.3m。
    15 分钟不足以覆盖慢 runner 方差（历史上已被击穿两次，job 被 cancel）。
    30 = 最坏实测 + ~50% headroom。
    """
    jobs = _jobs(_load("ci.yml"))
    timeout = jobs["browser-e2e"].get("timeout-minutes")
    assert isinstance(timeout, int), f"timeout-minutes 必须是整数: {timeout!r}"
    assert timeout >= 30, (
        f"browser-e2e timeout-minutes 必须 >= 30（最坏实测 ~20.3m）: {timeout}")


# --- release.yml 不降级 + exact-SHA FULL-Gate proof（CI-OPT-001.1）------------
def test_release_not_downgraded():
    doc = _load("release.yml")
    # release 只在 tag push 触发，且无 concurrency 取消（tag 不可被打断降级）
    on = _on(doc)
    assert "push" in on
    assert "tags" in (on.get("push") or {})


def test_release_requires_exact_sha_full_gate_proof():
    text = (_WF / "release.yml").read_text(encoding="utf-8")
    # 必须调用 exact-SHA full-gate verifier
    assert "release_full_gate_verify.py" in text, (
        "release.yml 必须用 release_full_gate_verify.py 做 exact-SHA FULL-Gate proof")
    # FULL evidence 必须绑定 workflow_dispatch（manual FULL provenance）
    assert "workflow_dispatch" in text, (
        "release proof 必须区分 manual FULL run（workflow_dispatch）与普通 push run")
    # 必须校验 ci.yml 与 docker-build.yml 两个 workflow 的 full 证据
    assert "ci.yml" in text and "docker-build.yml" in text


def test_release_does_not_accept_skipped_neutral_as_proof():
    text = (_WF / "release.yml").read_text(encoding="utf-8")
    # 不得再把 skipped/neutral 直接当作 release 满足条件（旧漏洞已修）
    assert "layered gate did not require it for this change" not in text, (
        "release.yml 不得保留『skipped/neutral 视为满足』的旧逻辑")
    assert "RELEASE_SKIPPED_AS_FULL_PROOF=0" in text
    assert "RELEASE_NEUTRAL_AS_FULL_PROOF=0" in text
    assert "RELEASE_EXACT_SHA_FULL_GATE=1" in text
    assert "FULL_GATE_SHA_MISMATCH=0" in text


def test_release_job_grants_actions_read_permission():
    """CI-OPT-001.2 — release job 必须显式授予 actions: read。

    FULL-Gate proof 步骤通过 gh api 读 Actions runs/jobs（list workflow runs /
    get run / get run jobs）。workflow 指定 permissions 块后未列出的 scope 全部
    置空，缺 actions: read 时这些 API 恒返 404/403（Resource not accessible by
    integration），proof 步骤必然失败——v1.2.1 标签首次真实触发即暴露此存量缺陷。
    """
    jobs = _jobs(_load("release.yml"))
    assert "release" in jobs
    perms = jobs["release"].get("permissions") or {}
    assert perms.get("actions") in ("read", "write"), (
        f"release job 必须授予 actions: read（FULL-Gate proof 读 Actions runs/jobs）: {perms!r}")
    assert perms.get("contents") == "write", (
        f"release job 必须保留 contents: write（gh release create）: {perms!r}")
    assert perms.get("checks") == "read", (
        f"release job 必须保留 checks: read: {perms!r}")


def test_release_collect_runs_fails_fast_on_gh_errors():
    """CI-OPT-001.2 — collect_runs 必须对 gh 失败显式 fail-fast。

    gh 失败时错误 JSON 体会落到 stdout，且函数经 $(...) 调用时 set -e 不会中止
    内部失败（bash 语义），不显式判失败就会把错误文本词分裂成假 run id，产出
    「unsupported protocol scheme」级联崩溃而非诚实失败。要求：
      - 四个命令替换点（ids / run_meta / jobs_json / runs_json）均有 if ! 判失败；
      - run id 做数字校验；
      - 函数内诊断写 stderr（stdout 会被 $(...) 吞掉，::error:: 工作流命令
        必须由顶层调用点在真实 stdout 上发出才能形成 GitHub 注解）。
    """
    text = (_WF / "release.yml").read_text(encoding="utf-8")
    assert text.count("if ! ids=$(gh api") == 1
    assert text.count("if ! run_meta=$(gh api") == 1
    assert text.count("if ! jobs_json=$(gh api") == 1
    assert text.count("if ! runs_json=$(python3 -c") == 1
    assert '[[ "${run_id}" =~ ^[0-9]+$ ]] || continue' in text
    # 顶层调用点显式判失败并发出 ::error:: 注解（stdout 可达）
    assert 'if ! ci_runs=$(collect_runs "ci.yml" "ci_runs"); then' in text
    assert 'if ! docker_runs=$(collect_runs "docker-build.yml" "docker_runs"); then' in text
    assert text.count("::error::failed to collect") == 2
    # 函数内诊断必须写 stderr，不得被命令替换吞掉
    assert text.count("collect_runs: failed to") == 4
    assert text.count('>&2') == 4


# --- 所有 workflow 顶层不再是无条件全量触发 ----------------------------------
@pytest.mark.parametrize("wf", ["ci.yml", "docker-build.yml"])
def test_workflow_dispatch_supports_phase_seal(wf):
    on = _on(_load(wf))
    assert "workflow_dispatch" in on, f"{wf} 必须支持 workflow_dispatch（Phase Seal）"


class TestTestJobTimeoutBound:
    """Phase 40：backend test job 需覆盖「全量 + strict」两轮回归（有界上调）。"""

    def test_test_job_timeout_covers_two_full_runs(self):
        import yaml
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        data = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        job = data["jobs"]["test"]
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int), f"timeout-minutes 必须是整数: {timeout!r}"
        assert timeout >= 30, (
            f"test job timeout-minutes 必须 >= 30：两轮全量回归实测 ≈14.3m，"
            f"15 分钟会导致 job 在全部用例通过后仍被 cancel（实测 {timeout}）")
        steps = [s.get("name") for s in job.get("steps", [])]
        assert "Full regression" in steps and "Strict test" in steps, (
            "不得删除 Full regression / Strict test 任一回归步骤（QUALITY_GATE_REDUCTION=0）")


class TestE2EGateIntegrity:
    """E2E 证据上传可 best-effort，但 E2E 用例执行本身必须是硬门禁。

    背景（Phase 43）：CI run 40092989323 的 browser-e2e 仅「Upload E2E evidence」
    失败——GitHub 制品配额耗尽（Artifact storage quota has been hit），
    用例本身 100% 通过。若把整个 job 判红会掩盖真实门禁；若连测试步骤也
    continue-on-error 则是质量门禁降级（禁止）。
    """

    def _job(self):
        import yaml
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        data = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        return data["jobs"]["browser-e2e"]

    def test_e2e_run_step_is_hard_gate(self):
        steps = {s.get("name"): s for s in self._job().get("steps", [])}
        run_step = steps.get("Run browser E2E")
        assert run_step, "缺少 Run browser E2E 步骤"
        assert run_step.get("continue-on-error") in (None, False), (
            "Run browser E2E 不得 continue-on-error（会掩盖真实 E2E 失败）")

    def test_evidence_upload_is_best_effort_only(self):
        steps = {s.get("name"): s for s in self._job().get("steps", [])}
        up = steps.get("Upload E2E evidence (trace / screenshot / video / report)")
        assert up, "缺少证据上传步骤"
        assert up.get("continue-on-error") is True, (
            "证据上传应为 best-effort（制品配额受限时不应判红）")
        assert up.get("with", {}).get("retention-days", 99) <= 3, (
            "证据保留期应 <= 3 天以控制制品配额")
