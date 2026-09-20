# Phase 19.3 — Backup / Restore and RPO-RTO Contract

## Provisional production baseline

- RPO: **at most 24 hours**.
- RTO: **at most 8 hours**.
- Backup destination: encrypted, versioned external object storage in a failure
  domain separate from the production database.
- DR mode: cold/warm restore-based DR; no active-active deployment.
- Restore drills: only in an isolated Staging/DR sandbox with synthetic or
  approved scrubbed data.

These are governance-approved provisional targets, not credentials or cloud
resource instructions. Provider, region, retention cost and resource sizing
remain undecided.

## Acceptance evidence

Every scheduled backup must record: release/application SHA, migration head,
backup timestamp, source database identity (non-secret), object version,
checksum, encryption key reference (not the key), retention expiry and result.

Every restore drill must record: isolated target, start/end timestamps, restored
migration head, `/api/live` and `/api/ready` results, synthetic smoke result,
measured restore duration, data-loss observation and operator sign-off. Never
put customer rows, credentials or connection strings in evidence.

RPO validation is `now - last_verified_backup <= 24h`. RTO validation is
`restore_end - restore_start <= 8h`. A failed contract is an operational
incident, not a reason to weaken the threshold.
