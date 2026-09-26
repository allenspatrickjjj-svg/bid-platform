#!/usr/bin/env python
"""CI-OPT-001.1 — Release exact-SHA FULL-Gate proof verifier.

Pure stdlib. A formal Release must prove that the EXACT release SHA has real,
successful FULL-Gate execution evidence. Ordinary DOCS/FAST push runs NEVER
count as FULL-Gate proof. skipped / neutral NEVER count as success.

Frozen invariants enforced here (fail closed — any doubt => DENY):
  RELEASE_EXACT_SHA_FULL_GATE = 1   exact SHA must have successful FULL evidence
  RELEASE_SKIPPED_AS_FULL_PROOF = 0 skipped job is not FULL-Gate proof
  RELEASE_NEUTRAL_AS_FULL_PROOF = 0 neutral job is not FULL-Gate proof
  FULL_GATE_SHA_MISMATCH = 0        FULL evidence from a different SHA is rejected
  QUALITY_GATE_REDUCTION = 0
  FAKE_CI_SUCCESS = 0

FULL-Gate provenance: a qualifying run must
  - belong to the exact release SHA (head_sha == release sha), AND
  - be a workflow_dispatch run (manual FULL / Phase Seal — the classifier forces
    FULL on manual dispatch), AND
  - have conclusion == success, AND
  - have every required FULL job actually executed with conclusion == success
    (skipped / neutral / failure / cancelled / timed_out all DENY).

Required FULL jobs:
  ci.yml          -> test, test-postgres, frontend-test, browser-e2e
  docker-build.yml-> docker-build

Input (JSON on stdin or --evidence file):
{
  "sha": "<exact release sha>",
  "ci_runs":     [ {"head_sha": "...", "event": "workflow_dispatch",
                    "conclusion": "success",
                    "jobs": [{"name": "test", "conclusion": "success"}, ...] } ],
  "docker_runs": [ same shape ]
}

The JSON shape mirrors `gh api .../actions/runs` + `.../runs/<id>/jobs`,
projected to the fields above. The verifier itself never performs network I/O;
release.yml fetches evidence and pipes it in. Exit 0 = ALLOW, 1 = DENY.
"""
from __future__ import annotations

import argparse
import json
import sys

# Jobs that must have ACTUALLY run with conclusion=success for FULL proof.
CI_FULL_JOBS = ("test", "test-postgres", "frontend-test", "browser-e2e")
DOCKER_FULL_JOBS = ("docker-build",)

# Conclusions that are NEVER acceptable as proof of real execution.
_NON_SUCCESS = ("failure", "cancelled", "timed_out", "action_required",
                "startup_failure", "stale")
_NON_PROOF = ("skipped", "neutral")  # legal in layered CI, NOT release proof


class Deny(Exception):
    """Raised with a clear reason whenever release proof fails (fail closed)."""


def _fail(msg: str) -> Deny:
    return Deny(msg)


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise _fail(msg)


def _eval_runs(runs: list[dict], required_jobs: tuple[str, ...],
               sha: str, label: str) -> dict:
    """Return the qualifying run, or raise Deny. `label` is 'ci'/'docker'."""
    qualifying = []
    saw_sha = False
    for run in runs or []:
        if run.get("head_sha") != sha:
            continue
        saw_sha = True
        # must be a manual FULL dispatch run (provenance: ordinary DOCS/FAST
        # push runs are not FULL-Gate proof even when green).
        if run.get("event") != "workflow_dispatch":
            continue
        if run.get("conclusion") != "success":
            continue
        qualifying.append(run)

    if not saw_sha:
        raise _fail(
            f"RELEASE FULL GATE NOT FOUND FOR SHA {sha}: "
            f"no {label} run exists for the exact release SHA "
            f"(FULL_GATE_SHA_MISMATCH guard — evidence must bind to this SHA)")
    if not qualifying:
        raise _fail(
            f"RELEASE FULL GATE NOT FOUND FOR SHA {sha}: "
            f"no successful manual (workflow_dispatch) FULL {label} run. "
            "Ordinary DOCS/FAST push runs do not satisfy release full-gate proof. "
            "Run a manual FULL gate on this exact SHA before tagging.")

    # At least one qualifying run must have ALL required jobs truly successful.
    job_failures: list[str] = []
    for run in qualifying:
        jobs = {j.get("name"): (j.get("conclusion") or "") for j in run.get("jobs", [])}
        bad = []
        for job in required_jobs:
            if job not in jobs:
                bad.append(f"{job}=MISSING")
            elif jobs[job] in _NON_PROOF:
                bad.append(f"{job}={jobs[job]}")  # skipped/neutral not proof
            elif jobs[job] in _NON_SUCCESS:
                bad.append(f"{job}={jobs[job]}")
            elif jobs[job] != "success":
                bad.append(f"{job}={jobs[job] or 'unknown'}")
        if not bad:
            return run  # full proof satisfied for this workflow
        job_failures.append(f"run#{run.get('id', '?')}({', '.join(bad)})")

    raise _fail(
        f"RELEASE FULL GATE NOT FOUND FOR SHA {sha}: "
        f"{label} FULL jobs did not all execute successfully — "
        f"{'; '.join(job_failures)}. "
        "skipped/neutral are legal layered-CI states but CANNOT satisfy release "
        "full-gate proof (RELEASE_SKIPPED_AS_FULL_PROOF=0, "
        "RELEASE_NEUTRAL_AS_FULL_PROOF=0).")


def evaluate(evidence: dict) -> dict:
    """Pure evaluation. Returns an ALLOW dict or raises Deny (fail closed)."""
    if not isinstance(evidence, dict):
        raise _fail("evidence must be a JSON object")
    sha = (evidence.get("sha") or "").strip()
    _require(bool(sha), "evidence.sha is required (exact release SHA)")

    ci_run = _eval_runs(evidence.get("ci_runs"), CI_FULL_JOBS, sha, "ci")
    docker_run = _eval_runs(evidence.get("docker_runs"), DOCKER_FULL_JOBS, sha, "docker")

    return {
        "allow": True,
        "sha": sha,
        "ci_run_id": ci_run.get("id"),
        "docker_run_id": docker_run.get("id"),
        "required_ci_jobs": list(CI_FULL_JOBS),
        "required_docker_jobs": list(DOCKER_FULL_JOBS),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Release exact-SHA FULL-Gate verifier")
    ap.add_argument("--evidence", default="",
                    help="path to evidence JSON (default: read stdin)")
    args = ap.parse_args(argv)

    try:
        raw = open(args.evidence, encoding="utf-8").read() if args.evidence else sys.stdin.read()
        evidence = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"::error::RELEASE FULL GATE NOT FOUND: cannot read evidence: {exc}",
              file=sys.stderr)
        return 1  # fail closed

    try:
        result = evaluate(evidence)
    except Deny as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1  # fail closed — never auto-downgrade

    print(f"RELEASE FULL GATE PROOF OK for SHA {result['sha']}: "
          f"ci run #{result['ci_run_id']} + docker run #{result['docker_run_id']} "
          "all full jobs executed with conclusion=success")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
