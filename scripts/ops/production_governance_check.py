"""Validate Phase 19 governance artifacts without contacting infrastructure."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "docs/phase-19.1-production-governance.md",
    "docs/phase-19.2-production-topology.md",
    "docs/phase-19.3-backup-rpo-contract.md",
    "docs/phase-19.4-staging-dr-dry-run.md",
    "docs/incident-response-template.md",
    "docs/production-config.schema.json",
    "docs/PHASE-19-RUNBOOK.md",
)


def run() -> dict:
    checks = {path: (ROOT / path).is_file() for path in REQUIRED}
    schema_valid = False
    try:
        json.loads((ROOT / "docs/production-config.schema.json").read_text(encoding="utf-8"))
        schema_valid = True
    except (OSError, json.JSONDecodeError):
        pass
    checks["production-config.schema.json.valid"] = schema_valid
    checks["go-live-dry-run"] = subprocess.run(
        ["python", "scripts/ops/go_live_dry_run.py"], cwd=ROOT,
        capture_output=True, check=False,
    ).returncode == 0
    return {
        "status": "PASS" if all(checks.values()) else "FAIL",
        "scope": "non-production-governance-validation",
        "production_contacted": False,
        "checks": checks,
    }


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
