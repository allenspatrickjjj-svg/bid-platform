"""Phase 18.5 — Performance / capacity baseline benchmark test.

Mirrors the Phase 18.2 backup/restore drill test: the self-contained
``scripts/ops/perf_baseline.py`` is run as an isolated subprocess and its JSON
evidence is asserted. The script uses an isolated in-memory SQLite database and
never touches the real bid_platform.db.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ops" / "perf_baseline.py"


def test_perf_baseline_isolated(tmp_path):
    evidence = tmp_path / "perf-baseline.json"
    process = subprocess.run(
        [sys.executable, str(SCRIPT), "--evidence", str(evidence)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert process.returncode == 0, process.stderr or process.stdout
    report = json.loads(process.stdout)
    assert report == json.loads(evidence.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["scope"] == "isolated-non-production-sqlite"

    endpoints = report["endpoints"]
    assert endpoints, "no endpoints measured"
    for name, metrics in endpoints.items():
        assert metrics["count"] == report["iterations_per_endpoint"], name
        assert metrics["throughput_rps"] > 0, name
        assert set(metrics["status_codes"]) <= {200}, name
        assert (
            metrics["min_ms"]
            <= metrics["p50_ms"]
            <= metrics["p95_ms"]
            <= metrics["p99_ms"]
            <= metrics["max_ms"]
        ), name

    summary = report["summary"]
    assert summary["total_requests"] == report["iterations_per_endpoint"] * len(endpoints)
    assert summary["endpoint_count"] == len(endpoints)
