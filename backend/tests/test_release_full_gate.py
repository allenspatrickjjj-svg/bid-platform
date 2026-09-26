"""CI-OPT-001.1 — Release exact-SHA FULL-Gate proof verifier tests.

11 CASE matrix (指令十一). The verifier (scripts/release_full_gate_verify.py)
is pure stdlib and performs no network I/O; tests call its pure `evaluate()`
with fabricated run/job evidence. Fail-closed: any doubt => Deny.

Frozen invariants:
  RELEASE_EXACT_SHA_FULL_GATE=1  RELEASE_SKIPPED_AS_FULL_PROOF=0
  RELEASE_NEUTRAL_AS_FULL_PROOF=0  FULL_GATE_SHA_MISMATCH=0
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO / "scripts" / "release_full_gate_verify.py"


def _load():
    spec = importlib.util.spec_from_file_location("release_full_gate_verify", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["release_full_gate_verify"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


vv = _load()
Deny = vv.Deny

SHA = "a" * 40
OTHER_SHA = "b" * 40


def _jobs(ci_conc, pg_conc, fe_conc, e2e_conc):
    return [
        {"name": "test", "conclusion": ci_conc},
        {"name": "test-postgres", "conclusion": pg_conc},
        {"name": "frontend-test", "conclusion": fe_conc},
        {"name": "browser-e2e", "conclusion": e2e_conc},
    ]


def _ci_run(jobs, event="workflow_dispatch", conclusion="success", sha=SHA, rid=1):
    return {"id": rid, "head_sha": sha, "event": event,
            "conclusion": conclusion, "jobs": jobs}


def _docker_run(conc="success", event="workflow_dispatch", conclusion="success",
                sha=SHA, rid=2):
    return {"id": rid, "head_sha": sha, "event": event,
            "conclusion": conclusion,
            "jobs": [{"name": "docker-build", "conclusion": conc}]}


def _full_success_jobs():
    return _jobs("success", "success", "success", "success")


# CASE 1 — docs-only push: expensive jobs skipped => layered CI valid (classifier
# concern), but this is NOT release proof. Verified structurally: the verifier's
# job is only to evaluate release proof; layered validity is covered by the
# classifier tests. Here we assert the verifier does not treat a docs-only-style
# push run (event=push, no dispatch) as proof.
def test_case01_docs_only_push_run_is_not_release_proof():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs(), event="push", conclusion="success")],
          "docker_runs": [_docker_run(event="push")]}
    with pytest.raises(Deny):
        vv.evaluate(ev)


# CASE 2 — docs-only SHA without any manual FULL gate => DENY
def test_case02_docs_only_sha_without_manual_full_gate_deny():
    ev = {"sha": SHA, "ci_runs": [], "docker_runs": []}
    with pytest.raises(Deny, match="RELEASE FULL GATE NOT FOUND"):
        vv.evaluate(ev)


# CASE 3 — FAST SHA (ordinary push, partial success) without manual FULL => DENY
def test_case03_fast_sha_without_manual_full_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_jobs("success", "skipped", "skipped", "skipped"),
                              event="push")],
          "docker_runs": [_docker_run(event="push", conc="skipped", conclusion="success")]}
    with pytest.raises(Deny):
        vv.evaluate(ev)


# CASE 4 — manual FULL CI success but Docker full missing => DENY
def test_case04_ci_full_success_docker_missing_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs())],
          "docker_runs": []}
    with pytest.raises(Deny, match="docker"):
        vv.evaluate(ev)


# CASE 5 — manual Docker success but CI full missing => DENY
def test_case05_docker_success_ci_missing_deny():
    ev = {"sha": SHA,
          "ci_runs": [],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny, match="no ci run exists"):
        vv.evaluate(ev)


# CASE 6 — manual FULL jobs contain skipped => DENY (RELEASE_SKIPPED_AS_FULL_PROOF=0)
def test_case06_full_jobs_contain_skipped_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_jobs("success", "skipped", "success", "success"))],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny, match="skipped"):
        vv.evaluate(ev)


# CASE 7 — manual FULL jobs contain neutral => DENY (RELEASE_NEUTRAL_AS_FULL_PROOF=0)
def test_case07_full_jobs_contain_neutral_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_jobs("success", "success", "neutral", "success"))],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny, match="neutral"):
        vv.evaluate(ev)


# CASE 8 — manual FULL contains failure => DENY
def test_case08_full_contains_failure_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_jobs("success", "failure", "success", "success"))],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny):
        vv.evaluate(ev)


# CASE 9 — FULL Gate success belongs to a DIFFERENT SHA => DENY (FULL_GATE_SHA_MISMATCH=0)
def test_case09_full_gate_success_other_sha_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs(), sha=OTHER_SHA)],
          "docker_runs": [_docker_run(sha=OTHER_SHA)]}
    with pytest.raises(Deny, match="exact release SHA"):
        vv.evaluate(ev)


# CASE 10 — exact SHA: backend full + PG + frontend + Browser E2E + Docker all success => ALLOW
def test_case10_exact_sha_all_full_success_allow():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs())],
          "docker_runs": [_docker_run()]}
    result = vv.evaluate(ev)
    assert result["allow"] is True
    assert result["sha"] == SHA
    assert result["required_ci_jobs"] == ["test", "test-postgres",
                                          "frontend-test", "browser-e2e"]
    assert result["required_docker_jobs"] == ["docker-build"]


# CASE 11 — v1.1.0 existing immutable release semantics unchanged.
# The verifier is read-only proof evaluation; it never creates/overwrites a release
# and never relaxes the tag/version/master-HEAD rules (those live in release.yml,
# untouched by this verifier). Assert the verifier surface does not mutate input
# and requires sha binding (i.e. semantics are additive proof, not a re-definition).
def test_case11_immutable_release_semantics_unchanged():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs())],
          "docker_runs": [_docker_run()]}
    import copy
    snapshot = copy.deepcopy(ev)
    vv.evaluate(ev)
    assert ev == snapshot, "verifier must be read-only, not mutate evidence"
    # missing sha must fail closed (cannot evaluate a release without exact SHA)
    with pytest.raises(Deny):
        vv.evaluate({"ci_runs": [], "docker_runs": []})


# --- fail-closed robustness ---------------------------------------------------
def test_run_overall_success_but_a_job_missing_deny():
    # overall run success must not mask a required job that never executed
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_jobs("success", "success", "success", "success")[:3])],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny, match="MISSING"):
        vv.evaluate(ev)


def test_dispatch_run_with_failure_conclusion_deny():
    ev = {"sha": SHA,
          "ci_runs": [_ci_run(_full_success_jobs(), conclusion="failure")],
          "docker_runs": [_docker_run()]}
    with pytest.raises(Deny):
        vv.evaluate(ev)


def test_non_dict_evidence_fails_closed():
    with pytest.raises(Deny):
        vv.evaluate(["not", "a", "dict"])


def test_multiple_runs_one_qualifies_allow():
    # an older failed/skipped dispatch for the same SHA must not block a later
    # fully-successful dispatch on the same exact SHA.
    ev = {"sha": SHA,
          "ci_runs": [
              _ci_run(_jobs("success", "skipped", "success", "success"), rid=10),
              _ci_run(_full_success_jobs(), rid=11),
          ],
          "docker_runs": [_docker_run(rid=12)]}
    assert vv.evaluate(ev)["allow"] is True
