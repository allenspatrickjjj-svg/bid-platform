#!/usr/bin/env python
"""CI-OPT-001 — deterministic changed-path classifier.

Pure stdlib, zero third-party deps (CI runs it with bare python3, no install).
Classifies a changed-file list + event facts into change domains and picks the
required gate tier. It NEVER reads commit messages — only git changed paths
and GitHub event facts (event_name / ref / inputs).

Gate tiers (least -> most expensive):
  DOCS   -> docs-only governance (no expensive CI)
  FAST   -> domain-scoped fast checks (backend pytest / frontend vitest+tsc)
  FULL   -> everything: backend + postgres + frontend + browser-e2e + docker
  RELEASE-> tag-driven release workflow (not downgradable)

High-risk domains force FULL no matter what else changed:
  migrations, tenant, RBAC, identity bridge, security, MCP / WorkBuddy,
  AI execution authority / AI gateway / model router (packages/config),
  artifact persistence, shared API contract cross-layer, Docker, infra,
  workflow definitions, release infra.

CLI:
  python3 scripts/ci_classify.py --event push --ref refs/heads/master \
      [--base-sha X --head-sha Y | --files f1 f2 ... | (files on stdin)]
Prints a single JSON object to stdout. Exit 0 always on successful classify;
non-zero only on usage/input error (fail closed).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Domains
# ---------------------------------------------------------------------------
DOCS_ONLY = "DOCS_ONLY"
BACKEND = "BACKEND"
FRONTEND = "FRONTEND"
DATABASE = "DATABASE"
SHARED_CONTRACT = "SHARED_CONTRACT"
INFRA = "INFRA"
DOCKER = "DOCKER"
WORKFLOW = "WORKFLOW"
SECURITY_CRITICAL = "SECURITY_CRITICAL"
CROSS_LAYER = "CROSS_LAYER"

GATE_DOCS = "DOCS"
GATE_FAST = "FAST"
GATE_FULL = "FULL"
GATE_RELEASE = "RELEASE"

# High-risk path fragments. A match on any changed file forces FULL.
# Kept as (glob) tuples; matching is case-insensitive on the repo-relative path.
_MIGRATION_GLOBS = ("backend/alembic/*", "backend/alembic/**", "backend/pg_smoke.py")
_TENANT_RBAC_IDENTITY_GLOBS = (
    "backend/rbac.py",
    "backend/identity_bridge.py",
    "backend/identity_binding.py",
    "backend/tenant*.py",
    "backend/routers/tenant*.py",
    "backend/tests/test_tenant.py",
)
_SECURITY_GLOBS = (
    "backend/tests/test_security.py",
    "backend/tests/test_governance_security.py",
    "backend/tests/test_secret_resolver.py",
    "backend/tests/test_password_change.py",
    "backend/tests/test_mcp_launcher_auth.py",
    "backend/secret*.py",
    "backend/security*.py",
    "frontend/tests/ci-security.test.js",
)
_MCP_WORKBUDDY_GLOBS = (
    "backend/mcp_*.py",
    "backend/workbuddy*.py",
    "backend/tests/test_workbuddy.py",
    "backend/tests/test_mcp_*.py",
)
# AI execution authority / AI gateway / model router (config-driven, packages/config)
# + external dispatch/execution + artifact persistence.
_AI_EXECUTION_GLOBS = (
    "packages/config/*",
    "packages/config/**",
    "backend/ai_task_registry.py",
    "backend/ai_execution_view.py",
    "backend/external_*.py",
    "backend/artifact_store.py",
    "backend/tests/test_external_*.py",
    "backend/tests/test_phase37_business_ai.py",
    "backend/routers/business_ai.py",
)
_SHARED_CONTRACT_GLOBS = (
    "frontend/tests/api.test.js",
    "frontend/src/api.js",
    "frontend/src/api.d.ts",
    "frontend/src/api.*",
    "backend/openapi*.py",
)
_DOCKER_GLOBS = ("Dockerfile", ".dockerignore", "docker-compose.yml", "deploy/*", "deploy/**")
_WORKFLOW_GLOBS = (".github/workflows/*", ".github/workflows/**")
_RELEASE_INFRA_GLOBS = ("scripts/verify_release.py", "VERSION", "CHANGELOG.md")
_INFRA_GLOBS = (
    "scripts/ops/*",
    "backend/requirements.txt",
    "frontend/package.json",
    "frontend/package-lock.json",
)

HIGH_RISK_GLOBS = (
    _MIGRATION_GLOBS
    + _TENANT_RBAC_IDENTITY_GLOBS
    + _SECURITY_GLOBS
    + _MCP_WORKBUDDY_GLOBS
    + _AI_EXECUTION_GLOBS
    + _SHARED_CONTRACT_GLOBS
    + _DOCKER_GLOBS
    + _WORKFLOW_GLOBS
    + _RELEASE_INFRA_GLOBS
    + _INFRA_GLOBS
)

# Path prefixes that are "docs-only" safe (governance / documentation).
_DOC_GLOBS = (
    "docs/*",
    "docs/**",
    "*.md",
    "README*",
    ".agent/*",
    ".agent/**",
    "PROJECT_CONTEXT.md",
    "WORK_HANDOFF.md",
)


def _norm(path: str) -> str:
    p = path.strip().replace("\\", "/")
    # strip a leading "./" only — never strip a leading dot (dotfiles like
    # .dockerignore / .github/... are significant path prefixes).
    while p.startswith("./"):
        p = p[2:]
    return p.lower()


def _matches(path: str, globs: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(path, g.lower()) for g in globs)


@dataclass
class Classification:
    domains: list[str] = field(default_factory=list)
    gate: str = GATE_DOCS
    reasons: list[str] = field(default_factory=list)
    high_risk_hits: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    event: str = ""
    ref: str = ""

    def to_dict(self) -> dict:
        fast_or_full = self.gate in (GATE_FAST, GATE_FULL)
        backend_scope = any(d in self.domains for d in (BACKEND, CROSS_LAYER))
        frontend_scope = any(d in self.domains for d in (FRONTEND, CROSS_LAYER))
        return {
            "gate": self.gate,
            "domains": self.domains,
            "high_risk": bool(self.high_risk_hits),
            "high_risk_hits": self.high_risk_hits,
            "reasons": self.reasons,
            "file_count": len(self.files),
            "event": self.event,
            "ref": self.ref,
            # booleans consumed by workflow `if:` conditions
            "run_docs_gate": self.gate in (GATE_DOCS, GATE_FAST, GATE_FULL),
            "run_fast_backend": bool((fast_or_full and backend_scope) or self.gate == GATE_FULL),
            "run_fast_frontend": bool((fast_or_full and frontend_scope) or self.gate == GATE_FULL),
            "run_full_gate": self.gate == GATE_FULL,
        }


def _classify_domains(files: list[str]) -> tuple[set[str], list[str]]:
    """Map each changed file to domains + collect high-risk hits."""
    domains: set[str] = set()
    high_risk: list[str] = []
    for raw in files:
        p = _norm(raw)
        if not p:
            continue
        if _matches(p, HIGH_RISK_GLOBS):
            high_risk.append(raw)
        # domain buckets (a file can land in several)
        if p.startswith("backend/alembic/") or p == "backend/pg_smoke.py":
            domains.add(DATABASE)
        if p.startswith("backend/"):
            domains.add(BACKEND)
        if p.startswith("frontend/"):
            domains.add(FRONTEND)
        if p.startswith("packages/config/") or _matches(p, _SHARED_CONTRACT_GLOBS):
            domains.add(SHARED_CONTRACT)
        if _matches(p, _DOCKER_GLOBS):
            domains.add(DOCKER)
        if _matches(p, _WORKFLOW_GLOBS):
            domains.add(WORKFLOW)
        if _matches(p, _SECURITY_GLOBS):
            domains.add(SECURITY_CRITICAL)
        if _matches(p, _RELEASE_INFRA_GLOBS) or p.startswith("scripts/"):
            domains.add(INFRA)
    return domains, high_risk


def classify(files: list[str], event: str, ref: str,
             dispatch_gate: str = "") -> Classification:
    """Deterministic classification. `dispatch_gate` is a workflow_dispatch
    input that can FORCE a tier (never downgrade below what paths demand)."""
    c = Classification(event=event, ref=ref, files=[f for f in files if f.strip()])

    # RELEASE: tag push is never downgraded and never classified by paths.
    if event == "push" and ref.startswith("refs/tags/"):
        c.gate = GATE_RELEASE
        c.domains = [CROSS_LAYER]
        c.reasons.append("tag push -> RELEASE gate (immutable, never downgraded)")
        return c

    if not c.files:
        # Empty diff (e.g. branch sync, tag-less event with no base). Fail safe:
        # treat as DOCS (cheapest) for ordinary pushes, but explicit dispatch
        # still forces its requested tier below.
        c.domains = [DOCS_ONLY]
        c.gate = GATE_DOCS
        c.reasons.append("no changed files detected -> DOCS gate (cheapest)")
    else:
        domains, high_risk = _classify_domains(c.files)
        c.high_risk_hits = high_risk

        # cross-layer = both backend and frontend touched, or shared contract.
        cross = ({BACKEND, FRONTEND} <= domains) or (SHARED_CONTRACT in domains)
        if cross:
            domains.add(CROSS_LAYER)

        # docs-only detection: every file matches a doc glob.
        all_docs = all(_matches(_norm(f), _DOC_GLOBS) for f in c.files)

        if high_risk:
            c.gate = GATE_FULL
            c.domains = sorted(domains | {CROSS_LAYER})
            c.reasons.append(
                f"high-risk paths force FULL ({len(high_risk)} hit(s)); "
                "SECURITY_CHANGE_FULL_GATE=1 MIGRATION_CHANGE_FULL_GATE=1")
        elif all_docs:
            c.gate = GATE_DOCS
            c.domains = [DOCS_ONLY]
            c.reasons.append("docs-only change -> DOCS gate; DOCS_ONLY_EXPENSIVE_CI=0")
        elif cross:
            # cross-layer without an explicit high-risk hit still needs FULL:
            # shared API contract / backend+frontend together is high-blast-radius.
            c.gate = GATE_FULL
            c.domains = sorted(domains)
            c.reasons.append("cross-layer change (backend+frontend or shared contract) -> FULL")
        else:
            c.gate = GATE_FAST
            c.domains = sorted(domains)
            c.reasons.append(
                "domain-scoped change -> FAST gate "
                f"({','.join(sorted(domains))})")

    # Explicit dispatch can only escalate, never downgrade.
    requested = (dispatch_gate or "").strip().upper()
    if event == "workflow_dispatch" and requested:
        order = {GATE_DOCS: 0, GATE_FAST: 1, GATE_FULL: 2, GATE_RELEASE: 3}
        if requested not in order:
            raise ValueError(f"unknown dispatch gate {requested!r}")
        if order[requested] > order[c.gate]:
            c.reasons.append(
                f"workflow_dispatch input escalates {c.gate} -> {requested} "
                "(PHASE_SEAL_FULL_GATE=1; explicit full even if docs-only)")
            c.gate = requested
        else:
            c.reasons.append(
                f"workflow_dispatch requested {requested} but paths already demand "
                f"{c.gate} (never downgrade)")
    return c


def _git_changed_files(base_sha: str, head_sha: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", base_sha, head_sha],
        check=True, capture_output=True, text=True,
    ).stdout
    return [ln for ln in out.splitlines() if ln.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CI changed-path classifier")
    ap.add_argument("--event", required=True,
                    help="github event name (push / pull_request / workflow_dispatch / ...)")
    ap.add_argument("--ref", default="", help="github ref (refs/heads/..., refs/tags/...)")
    ap.add_argument("--base-sha", default="", help="base commit sha")
    ap.add_argument("--head-sha", default="", help="head commit sha")
    ap.add_argument("--dispatch-gate", default="",
                    help="workflow_dispatch input to force a tier (DOCS/FAST/FULL)")
    ap.add_argument("--files", nargs="*", default=None,
                    help="explicit changed file list (overrides git/stdin)")
    args = ap.parse_args(argv)

    try:
        if args.files is not None:
            files = args.files
        elif args.base_sha and args.head_sha:
            files = _git_changed_files(args.base_sha, args.head_sha)
        elif not sys.stdin.isatty():
            files = [ln.strip() for ln in sys.stdin if ln.strip()]
        else:
            files = []
        result = classify(files, event=args.event, ref=args.ref,
                          dispatch_gate=args.dispatch_gate)
    except (ValueError, subprocess.CalledProcessError) as exc:  # fail closed
        print(f"::error::classifier failed: {exc}", file=sys.stderr)
        return 2

    json.dump(result.to_dict(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
