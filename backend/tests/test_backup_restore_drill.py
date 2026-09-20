from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ops" / "backup_restore_drill.py"


def test_backup_restore_drill_real_sqlite(tmp_path):
    evidence = tmp_path / "restore-evidence.json"
    process = subprocess.run(
        [sys.executable, str(SCRIPT), "--evidence", str(evidence)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert process.returncode == 0, process.stderr
    report = json.loads(process.stdout)
    assert report == json.loads(evidence.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["scope"] == "isolated-non-production-sqlite"
    assert report["integrity_check"] == "ok"
    assert report["marker_verified"] is True
    assert report["source_snapshot_hash_match"] is True
    assert report["snapshot_restored_hash_match"] is True
    assert len(report["sha256"]) == 64
