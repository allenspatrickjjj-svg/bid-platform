# Phase 18.1 — Production Readiness Discovery

Date: 2026-09-20  
Baseline: `b96ea6326da4d265ab4350ca0635115d1fae5940`  
Release: `v1.0.0` → `5203cc97c54e65db02feeb5322b31e1417394e88`

This is a read-only repository audit. No production system, customer data,
production database, DNS, secret store, or image registry was accessed.

## Status vocabulary

- **READY** — repository capability and evidence are present.
- **PARTIAL** — useful capability exists, but an operational control or proof is missing.
- **MISSING** — no repository capability/evidence found.
- **BLOCKED_EXTERNAL** — completion requires an external environment, credential, or approval.
- **NOT_REQUIRED** — explicitly outside the V1.0/Phase 18 repository scope.

## Readiness matrix

| Area | Status | Evidence / gap |
|---|---|---|
| Docker runtime architecture | READY | Multi-stage image, non-root UID/GID 10001, persistent volumes, healthcheck, PostgreSQL profile. |
| Deployment architecture | PARTIAL | Single-host Compose is documented; TLS, reverse proxy, orchestration, staging and deployment automation are not provided. |
| PostgreSQL runtime | READY | Alembic head `127001`; PostgreSQL migration/runtime/seed smoke is a blocking CI job. |
| Migration safety | READY | Expand/backfill/verify/enforce conventions, SQLite and PostgreSQL CI coverage, documented downgrade path. |
| Production configuration | READY | `APP_ENV=prod` validation, explicit config, CORS allowlist, production startup checks. |
| Secrets | PARTIAL | No committed secrets and env references are supported; external secret manager/rotation/audit is not integrated. |
| Default accounts/demo data | READY | Production creates only admin, requires/injects password or one-time random password, and skips demo users. |
| Backup/restore implementation | READY | SQLite copy and PostgreSQL `pg_dump`/`psql` paths exist with tests and runbook instructions. |
| Backup operations | PARTIAL | No scheduled job, off-host retention, encryption policy, restore drill, or evidence archive is repository-managed. |
| Health/readiness | PARTIAL | `/api/health` checks DB/config and Docker uses it; no separate dependency-aware readiness contract or external probe policy. |
| Logging/audit/metrics/alerting | PARTIAL | Structured logs, audit records, AI metrics and threshold alerts exist; no external log/metric/alert delivery integration. |
| Security/dependency/image | PARTIAL | CI permissions/actions are hardened and images run non-root; dependency audit has known warnings and base images are not digest-pinned. |
| Performance/capacity | MISSING | No repeatable load baseline, SLO thresholds, capacity model, or resource limits were found. |
| Rollback/DR | PARTIAL | Alembic downgrade and backup restore are documented; no tested release rollback drill or disaster recovery exercise evidence. |
| RPO/RTO | MISSING | No approved recovery objectives or measurement evidence found. |
| Operations runbook | PARTIAL | Deployment, migration, backup and release runbooks exist; on-call escalation, incident response and DR procedures are absent. |
| V1.0 artifact traceability | READY | Immutable tag, GitHub Release, CHANGELOG, release workflow and successful blocking CI are cross-verifiable. |

## Hard pointers established

1. **18.2 Backup Operations & Restore Drill** — define retention/encryption/off-host
   policy and execute a non-production restore proof without touching production data.
2. **18.3 Observability Operations** — define external sink contracts, probe semantics,
   alert delivery and operator-facing evidence while preserving tenant/audit boundaries.
3. **18.4 Supply-Chain and Image Hardening** — dependency audit disposition, image
   provenance/digest policy and reproducible verification.
4. **18.5 Performance and Capacity Baseline** — establish repeatable non-production
   load measurements, resource ceilings and SLO evidence.
5. **18.6 Rollback, DR and RPO/RTO Runbook** — specify and rehearse safe rollback and
   restore procedures without production side effects.

## Boundary

Production deployment, production database migration, production secrets/DNS,
production image publication, and real customer data operations remain external
authorization gates. Phase 18 may prepare and verify artifacts in non-production,
but must stop at **READY FOR PRODUCTION AUTHORIZATION**.
