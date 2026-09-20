"""Phase 18.5 — Performance / capacity baseline benchmark.

Establishes a reproducible, per-endpoint latency baseline for the platform's
core HTTP surface using an isolated, non-production in-memory SQLite database.
It never touches the real ``bid_platform.db`` and does not modify any
production behaviour.

Run:
    python scripts/ops/perf_baseline.py [--iterations N] [--warmup M] [--evidence PATH]

Evidence contract (mirrors the Phase 18.2 backup/restore drill):
    {
      "status": "PASS" | "FAIL",
      "scope": "isolated-non-production-sqlite",
      "tool": "perf_baseline",
      "endpoints": {
        "<METHOD> <path>": {
          "count", "mean_ms", "min_ms", "max_ms",
          "p50_ms", "p95_ms", "p99_ms",
          "throughput_rps", "status_codes"
        }, ...
      },
      "summary": {...}
    }
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Hard safety ceiling (ms). Catches catastrophic hangs without gating normal
# CI variance. Phase 18.6 will tighten capacity SLOs against this baseline.
HARD_CEILING_P95_MS = 10_000
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "123456"


def build_isolated_client():
    """Build a TestClient bound to an in-memory SQLite DB; zero real-DB contact."""
    os.environ["BID_SKIP_DEMO"] = "1"
    os.environ.setdefault("APP_ENV", "dev")

    from config import reload_settings
    reload_settings()

    import main as app_main  # populates Base.metadata via router imports
    from database import Base, get_db
    import database
    import seed as seed_mod
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    tmp_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=tmp_engine)
    TmpSession = sessionmaker(bind=tmp_engine, autocommit=False, autoflush=False)

    # Redirect ALL database access (get_db override + direct engine/SessionLocal
    # references used by healthcheck/seed) to the isolated engine so the real
    # bid_platform.db is never opened.
    database.engine = tmp_engine
    database.SessionLocal = TmpSession
    seed_mod.SessionLocal = TmpSession

    db = TmpSession()
    # ensure_default_users() prints a confirmation line to stdout in dev mode;
    # swallow it so the script's only stdout content is the JSON evidence.
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        seed_mod.ensure_default_users()

    app_main.app.dependency_overrides[get_db] = lambda: db

    from fastapi.testclient import TestClient
    client = TestClient(app_main.app)
    return client, db, tmp_engine


def _pct(sorted_samples: list[float], q: float) -> float:
    if not sorted_samples:
        return 0.0
    if len(sorted_samples) == 1:
        return sorted_samples[0]
    k = (len(sorted_samples) - 1) * q
    f = int(k)
    c = min(f + 1, len(sorted_samples) - 1)
    if f == c:
        return sorted_samples[f]
    return sorted_samples[f] + (sorted_samples[c] - sorted_samples[f]) * (k - f)


def _aggregate(samples: list[float], status_codes: set[int]) -> dict:
    if not samples:
        return {"count": 0}
    s = sorted(samples)
    total_ms = sum(s)
    return {
        "count": len(s),
        "mean_ms": round(total_ms / len(s), 3),
        "min_ms": round(s[0], 3),
        "max_ms": round(s[-1], 3),
        "p50_ms": round(_pct(s, 0.50), 3),
        "p95_ms": round(_pct(s, 0.95), 3),
        "p99_ms": round(_pct(s, 0.99), 3),
        "throughput_rps": round(len(s) / (total_ms / 1000.0), 3) if total_ms else 0.0,
        "status_codes": sorted(status_codes),
    }


def run_baseline(iterations: int = 50, warmup: int = 5) -> dict:
    client, _db, _engine = build_isolated_client()

    # Obtain admin token for protected scenarios.
    login_resp = client.post(
        "/api/auth/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert login_resp.status_code == 200, login_resp.text
    token = login_resp.json()["token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    scenarios = [
        ("GET /api/live", lambda: client.get("/api/live")),
        ("GET /api/health", lambda: client.get("/api/health")),
        ("GET /api/ready", lambda: client.get("/api/ready")),
        ("POST /api/auth/login", lambda: client.post(
            "/api/auth/login",
            json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        )),
        ("GET /api/ops/status", lambda: client.get("/api/ops/status", headers=auth_headers)),
        ("GET /api/ops/metrics", lambda: client.get("/api/ops/metrics", headers=auth_headers)),
    ]

    endpoints: dict[str, dict] = {}
    all_samples: list[float] = []
    failed: list[str] = []

    for name, fn in scenarios:
        for _ in range(warmup):
            fn()
        samples: list[float] = []
        codes: set[int] = set()
        for _ in range(iterations):
            t0 = time.perf_counter()
            resp = fn()
            dt = (time.perf_counter() - t0) * 1000.0
            samples.append(dt)
            codes.add(resp.status_code)
        agg = _aggregate(samples, codes)
        endpoints[name] = agg
        all_samples.extend(samples)
        non_ok = [c for c in codes if c != 200]
        if non_ok or agg["p95_ms"] > HARD_CEILING_P95_MS:
            failed.append(name)

    summary = {
        "endpoint_count": len(endpoints),
        "total_requests": len(all_samples),
        "overall_mean_ms": round(sum(all_samples) / len(all_samples), 3) if all_samples else 0.0,
        "overall_p95_ms": round(_pct(sorted(all_samples), 0.95), 3) if all_samples else 0.0,
        "slowest_endpoint": (
            max(endpoints.items(), key=lambda kv: kv[1].get("p95_ms", 0.0))[0]
            if endpoints else None
        ),
    }

    return {
        "status": "PASS" if not failed else "FAIL",
        "scope": "isolated-non-production-sqlite",
        "tool": "perf_baseline",
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "iterations_per_endpoint": iterations,
        "warmup_iterations": warmup,
        "hard_ceiling_p95_ms": HARD_CEILING_P95_MS,
        "endpoints": endpoints,
        "summary": summary,
        "_failed_endpoints": failed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--evidence", type=Path, help="Optional JSON evidence path.")
    args = parser.parse_args()

    result = run_baseline(iterations=args.iterations, warmup=args.warmup)
    # Drop the internal-only field before publishing the evidence.
    result.pop("_failed_endpoints", None)

    payload = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.evidence:
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
