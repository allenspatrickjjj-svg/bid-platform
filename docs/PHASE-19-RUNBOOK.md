# Phase 19 — Deployment, Rollback and Go-Live Runbook

This runbook is executable only after governance decisions and explicit
production authorization. The commands below are a reviewable sequence, not
permission to run against production.

## Pre-deploy

1. Confirm approved release SHA/tag, artifact digest and successful blocking CI.
2. Confirm approved RPO/RTO, backup age/checksum, migration head and restore evidence.
3. Confirm external secret store values, rotation date, CORS/TLS and on-call roster.
4. Run `python scripts/ops/go_live_dry_run.py` in the candidate checkout.

## Deploy and verify

1. Apply infrastructure through the approved change window.
2. Start the immutable image with `BID_AUTO_MIGRATE=0` unless migration approval
   explicitly covers the release; run reviewed migrations separately.
3. Verify `/api/live` (process), `/api/ready` (dependencies), login, tenant
   isolation, RBAC, audit logging and representative business smoke paths.
4. Observe error rate, latency, database health and logs for the agreed soak window.

## Rollback

- Application: deploy the previous immutable image/SHA; never move `v1.0.0`.
- Database: stop writes, verify backup, restore to an isolated target first,
  and use reviewed Alembic downgrade only when the migration is reversible.
- If data compatibility is uncertain, restore the last known-good backup and
  escalate; do not run destructive SQL or force-push history.

## Go-live acceptance

Production is accepted only after human sign-off records release SHA, image
digest, migration head, backup evidence, measured RPO/RTO, probe results,
security checks, monitoring links and rollback owner.
