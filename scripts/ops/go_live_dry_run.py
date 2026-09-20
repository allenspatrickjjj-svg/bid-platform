"""Validate production release artifacts without contacting production."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def run() -> dict[str, object]:
    checks: dict[str, bool] = {}
    checks["version_file"] = (ROOT / "VERSION").is_file()
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    checks["semver"] = bool(re.fullmatch(r"\d+\.\d+\.\d+", version))
    checks["release_docs"] = all(
        (ROOT / name).is_file()
        for name in ("CHANGELOG.md", "docs/RELEASE-RUNBOOK.md", "docs/PHASE-19-RUNBOOK.md")
    )
    checks["governance_docs"] = all(
        (ROOT / name).is_file()
        for name in ("docs/phase-19.1-production-governance.md", "docs/phase-19.2-production-topology.md")
    )
    checks["migration_head"] = subprocess.run(
        ["python", "-m", "alembic", "heads"], cwd=ROOT / "backend",
        capture_output=True, text=True, check=False,
    ).returncode == 0
    return {
        "status": "PASS" if all(checks.values()) else "FAIL",
        "scope": "non-production-artifact-validation",
        "version": version,
        "checks": checks,
        "production_contacted": False,
    }


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
