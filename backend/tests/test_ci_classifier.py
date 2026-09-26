"""CI-OPT-001 — deterministic changed-path classifier tests.

11 CASE matrix. The classifier is pure stdlib and reads ONLY changed paths +
event facts (never commit messages). Tests call scripts/ci_classify.py as a
library (import) to stay in-process and fast, and also assert the JSON shape
that workflow `fromJSON` consumes.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO / "scripts" / "ci_classify.py"


def _load():
    spec = importlib.util.spec_from_file_location("ci_classify", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ci_classify"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


cc = _load()

GATE_DOCS, GATE_FAST, GATE_FULL, GATE_RELEASE = "DOCS", "FAST", "FULL", "RELEASE"


def _run(files, event="push", ref="refs/heads/master", dispatch_gate=""):
    return cc.classify(files, event=event, ref=ref, dispatch_gate=dispatch_gate)


# --- CASE 1: docs-only change -> DOCS gate, no expensive CI -----------------
def test_case01_docs_only_markdown():
    r = _run(["docs/phase-37-spec.md", "README.md"])
    assert r.gate == GATE_DOCS
    assert r.domains == ["DOCS_ONLY"]
    assert not r.high_risk_hits
    assert r.to_dict()["run_full_gate"] is False


# --- CASE 2: pure backend change -> FAST (backend only) ---------------------
def test_case02_backend_fast():
    r = _run(["backend/routers/tenders.py", "backend/tests/test_bidops.py"])
    assert r.gate == GATE_FAST
    assert "BACKEND" in r.domains
    d = r.to_dict()
    assert d["run_fast_backend"] is True
    assert d["run_fast_frontend"] is False
    assert d["run_full_gate"] is False


# --- CASE 3: pure frontend change -> FAST (frontend only) -------------------
def test_case03_frontend_fast():
    r = _run(["frontend/src/pages/Tenders.tsx", "frontend/tests/components.test.jsx"])
    assert r.gate == GATE_FAST
    assert "FRONTEND" in r.domains
    d = r.to_dict()
    assert d["run_fast_frontend"] is True
    assert d["run_fast_backend"] is False


# --- CASE 4: migration change -> FULL (MIGRATION_CHANGE_FULL_GATE=1) --------
def test_case04_migration_forces_full():
    r = _run(["backend/alembic/versions/138001_new_table.py"])
    assert r.gate == GATE_FULL
    assert "DATABASE" in r.domains
    assert r.high_risk_hits


# --- CASE 5: pg_smoke / database runtime -> FULL ----------------------------
def test_case05_pg_smoke_forces_full():
    r = _run(["backend/pg_smoke.py"])
    assert r.gate == GATE_FULL
    assert "DATABASE" in r.domains


# --- CASE 6: RBAC / identity bridge / tenant -> FULL (security-critical) ----
@pytest.mark.parametrize("path", [
    "backend/rbac.py",
    "backend/identity_bridge.py",
    "backend/tenant.py",
])
def test_case06_rbac_identity_tenant_force_full(path):
    r = _run([path])
    assert r.gate == GATE_FULL
    assert r.high_risk_hits


# --- CASE 7: MCP / WorkBuddy / AI execution authority -> FULL ----------------
@pytest.mark.parametrize("path", [
    "backend/mcp_transport.py",
    "backend/workbuddy.py",
    "backend/ai_task_registry.py",
    "backend/ai_execution_view.py",
    "packages/config/providers.json",
])
def test_case07_ai_execution_authority_forces_full(path):
    r = _run([path])
    assert r.gate == GATE_FULL
    assert r.high_risk_hits


# --- CASE 8: cross-layer (backend + frontend) without high-risk -> FULL ------
def test_case08_cross_layer_forces_full():
    r = _run(["backend/routers/tenders.py", "frontend/src/pages/Tenders.tsx"])
    assert r.gate == GATE_FULL
    assert "CROSS_LAYER" in r.domains


# --- CASE 9: docker / infra / workflow definitions -> FULL -------------------
@pytest.mark.parametrize("path", [
    "Dockerfile",
    ".dockerignore",
    ".github/workflows/ci.yml",
    "scripts/verify_release.py",
    "backend/requirements.txt",
])
def test_case09_infra_docker_workflow_force_full(path):
    r = _run([path])
    assert r.gate == GATE_FULL
    assert r.high_risk_hits


# --- CASE 10: tag push -> RELEASE, never downgraded --------------------------
def test_case10_tag_push_release():
    r = _run(["docs/anything.md"], event="push", ref="refs/tags/v1.1.0")
    assert r.gate == GATE_RELEASE
    assert "never downgraded" in " ".join(r.reasons)


# --- CASE 11: workflow_dispatch PHASE SEAL forces FULL even if docs-only -----
def test_case11_dispatch_seal_escalates_docs_to_full():
    r = _run(["docs/x.md"], event="workflow_dispatch",
             ref="refs/heads/master", dispatch_gate="FULL")
    assert r.gate == GATE_FULL
    assert "PHASE_SEAL_FULL_GATE=1" in " ".join(r.reasons)


# --- structural assertions on the JSON payload the workflow consumes ---------
def test_json_shape_and_booleans_are_strict():
    r = _run(["backend/routers/tenders.py"])
    d = r.to_dict()
    # keys the workflow reads
    for key in ("gate", "domains", "high_risk", "run_docs_gate",
                "run_fast_backend", "run_fast_frontend", "run_full_gate"):
        assert key in d, key
    # booleans must be strict bool (not truthy strings) for fromJSON
    for key in ("high_risk", "run_docs_gate", "run_fast_backend",
                "run_fast_frontend", "run_full_gate"):
        assert isinstance(d[key], bool), (key, type(d[key]))
    json.dumps(d)  # serializable


def test_dispatch_never_downgrades():
    # paths demand FULL; a FAST dispatch request must NOT downgrade it.
    r = _run(["backend/alembic/versions/138001_x.py"],
             event="workflow_dispatch", ref="refs/heads/master",
             dispatch_gate="FAST")
    assert r.gate == GATE_FULL


def test_empty_diff_falls_to_docs_cheapest():
    r = _run([], event="push", ref="refs/heads/master")
    assert r.gate == GATE_DOCS


def test_unknown_dispatch_gate_fails_closed():
    with pytest.raises(ValueError):
        _run(["docs/x.md"], event="workflow_dispatch", dispatch_gate="BOGUS")
