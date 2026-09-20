# Phase 18.6 — Rollback, DR and RPO/RTO Boundary

## Repository evidence

- Code rollback is a normal Git revert/new commit operation; the immutable
  `v1.0.0` tag must never be moved.
- Database rollback paths are documented through Alembic `downgrade` and the
  isolated backup/restore drill in Phase 18.2.
- PostgreSQL upgrade/downgrade and seed smoke run in the blocking CI job.
- Phase 18.5 provides a repeatable non-production latency/capacity baseline.

## External decisions still required

| Decision | Status | Why it is external |
|---|---|---|
| Approved RPO | `USER ACTION REQUIRED` | Depends on business loss tolerance, backup frequency and storage cost. |
| Approved RTO | `USER ACTION REQUIRED` | Depends on staffing, topology, recovery automation and service criticality. |
| Disaster-recovery topology | `PRODUCTION AUTHORIZATION REQUIRED` | Requires a second environment, network, secrets and data residency decisions. |
| Off-host encrypted backup destination | `PRODUCTION AUTHORIZATION REQUIRED` | Requires an external storage account, credentials and retention policy. |
| Production rollback drill | `PRODUCTION AUTHORIZATION REQUIRED` | Must use an authorized staging/DR environment and real operational access. |
| Incident escalation/on-call ownership | `USER ACTION REQUIRED` | No repository fact identifies the responsible people or service. |

## Safe repository procedure once authorized

1. Freeze the target release SHA; never move a published tag.
2. Validate backup age, checksum, migration head and application version.
3. Restore into an isolated target and run the readiness probe plus smoke suite.
4. Record measured RPO/RTO and evidence without customer payloads.
5. Promote only after explicit production authorization and human acceptance.
6. If rollback is needed after V1.0.0, ship a new immutable patch version; do not
   rewrite `v1.0.0`.

## Phase 18 boundary

Phase 18 repository engineering is complete through backup/restore operations,
readiness/observability contracts, dependency/image hardening, and performance
baseline. Further progress requires the external decisions above and must stop
at **READY FOR PRODUCTION AUTHORIZATION**.
