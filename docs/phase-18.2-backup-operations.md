# Phase 18.2 — Backup Operations & Restore Drill

## Policy

- Backups must be encrypted in transit and at rest by the selected external
  storage service. Repository code does not embed storage credentials.
- Production operators must define an off-host destination, access policy,
  retention period, legal hold requirements, and deletion approval before use.
- A backup is not accepted until a restore drill verifies database integrity,
  application-critical probe data, and a SHA-256 evidence record.
- Evidence must contain no database rows, credentials, connection strings, or
  customer identifiers.
- PostgreSQL operations use the existing `pg_dump`/`psql` implementation. A real
  production or staging PostgreSQL drill requires environment authorization and
  is therefore external to this repository-only task.

## Non-production drill

Run:

```text
python scripts/ops/backup_restore_drill.py --evidence <approved-output-path>/restore-evidence.json
```

The command creates a temporary SQLite database, inserts a synthetic marker,
uses the application backup function, simulates database loss, restores through
the application restore function, runs `PRAGMA integrity_check`, verifies the
marker, and compares source/snapshot/restored SHA-256 hashes. Temporary database
files are removed automatically.

## Operator acceptance checklist

- Backup schedule and accountable owner approved.
- Off-host encrypted destination and retention policy approved.
- Least-privilege backup and restore identities provisioned externally.
- Latest evidence reports `status=PASS` and contains no sensitive data.
- PostgreSQL client versions are compatible with the server version.
- Restore destination is isolated and explicitly confirmed non-production.
- RPO/RTO measurements are recorded during the authorized environment drill.

## Boundary

This phase proves repository behavior using synthetic non-production data. It
does not schedule production jobs, upload artifacts, access production secrets,
or restore any production database.
