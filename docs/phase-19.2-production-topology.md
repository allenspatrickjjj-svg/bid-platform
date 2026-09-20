# Phase 19.2 — Production Topology and Environment Plan

## Proposed topology (pending governance approval)

```text
Internet / private network
        |
   TLS reverse proxy / WAF (external)
        |
  bid-platform application (non-root, /api/live + /api/ready)
        |
  PostgreSQL primary  ---- encrypted backup object storage
        |
  optional warm DR PostgreSQL in separate failure domain
```

The application image remains the repository-built immutable artifact. No
container registry, cloud account, DNS, WAF, or database is provisioned here.

Provisional operating mode: single-region production, isolated from Staging;
cold/warm restore-based DR, no active-active; RPO ≤24h and RTO ≤8h.

## Environment separation

| Environment | Data | Secrets | Allowed action |
|---|---|---|---|
| Local/CI | Synthetic/temporary | Test-only values | Full automated tests and Docker smoke |
| Staging/DR | Synthetic or approved scrubbed data | External staging secret store | Restore drills, migration rehearsal, E2E |
| Production | Customer data | External production secret store | Only after explicit production authorization |

## Environment variable and secret manifest

Required production configuration: `APP_ENV=prod`, `SECRET_KEY`,
`DATABASE_URL`, `ADMIN_PASSWORD` (or controlled one-time bootstrap),
`CORS_ORIGINS`, `SESSION_TTL_HOURS`, and provider `env:` references.

Optional operational configuration: `BID_AUTO_MIGRATE`, `BID_SKIP_DEMO`,
`LOGIN_FAIL_MAX`, `LOGIN_WINDOW_SECONDS`, `REDIS_URL`, `WORKER_ENABLED`,
`OBJECT_STORAGE_BUCKET`, and observability settings.

Rules: values are injected at runtime, never committed; secret access is
least-privilege and audited; rotation is external; production values never
appear in CI logs, dry-run evidence, or browser fixtures.
