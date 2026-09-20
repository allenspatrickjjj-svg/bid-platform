"""Run an isolated, non-production SQLite backup/restore drill.

The drill intentionally creates its own temporary database and exercises the
same ``config.backup`` functions used by the application. It never accepts a
production DATABASE_URL and never touches an existing database.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_drill() -> dict[str, object]:
    from config import reload_settings
    from config.backup import backup_snapshot, restore_snapshot

    with tempfile.TemporaryDirectory(prefix="bid-backup-drill-") as temp_name:
        temp_dir = Path(temp_name)
        database_path = temp_dir / "source.db"
        backup_dir = temp_dir / "backups"
        marker = "phase-18.2-restore-proof"

        with closing(sqlite3.connect(database_path)) as connection:
            connection.execute("CREATE TABLE restore_probe (value TEXT NOT NULL)")
            connection.execute("INSERT INTO restore_probe(value) VALUES (?)", (marker,))
            connection.commit()

        original_url = os.environ.get("DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = f"sqlite:///{database_path.as_posix()}"
            os.environ["APP_ENV"] = "dev"
            os.environ["BID_SKIP_DEMO"] = "1"
            reload_settings()

            source_hash = _sha256(database_path)
            backup_result = backup_snapshot(str(backup_dir))
            if not backup_result.ok:
                raise RuntimeError(backup_result.detail)
            snapshot_path = Path(backup_result.path)
            snapshot_hash = _sha256(snapshot_path)

            database_path.write_bytes(b"simulated database loss")
            restore_result = restore_snapshot(str(snapshot_path))
            if not restore_result.ok:
                raise RuntimeError(restore_result.detail)

            with closing(sqlite3.connect(database_path)) as connection:
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                restored_marker = connection.execute(
                    "SELECT value FROM restore_probe"
                ).fetchone()[0]

            restored_hash = _sha256(database_path)
            passed = (
                integrity == "ok"
                and restored_marker == marker
                and source_hash == snapshot_hash == restored_hash
            )
            return {
                "status": "PASS" if passed else "FAIL",
                "scope": "isolated-non-production-sqlite",
                "integrity_check": integrity,
                "marker_verified": restored_marker == marker,
                "source_snapshot_hash_match": source_hash == snapshot_hash,
                "snapshot_restored_hash_match": snapshot_hash == restored_hash,
                "sha256": restored_hash,
            }
        finally:
            if original_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = original_url
            reload_settings()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--evidence",
        type=Path,
        help="Optional path for the JSON evidence report.",
    )
    args = parser.parse_args()
    result = run_drill()
    payload = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.evidence:
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
