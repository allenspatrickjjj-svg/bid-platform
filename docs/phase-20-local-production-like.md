# Phase 20 — Local Production-Like Deployment & Acceptance

Status: IMPLEMENTED LOCALLY / CLOUD MIGRATION DEFERRED

The deployment target is a project-scoped Docker Compose stack on the Windows
host. It is deliberately distinct from the default development compose project
and from `AI-Platform`:

| Component | Local production-like contract |
|---|---|
| Reverse proxy | nginx on `127.0.0.1:18080` |
| API | private compose network, health/readiness enforced |
| Database | PostgreSQL 16, named persistent volume |
| Data | `bid-platform-local-prod-pgdata` and appdata only |
| Backup | host directory outside the repository, separate from data volume |
| Secrets | runtime-only env file outside Git; no defaults in the compose contract |

The default development container on port 8000 and all `AI-Platform` containers
are out of scope and must not be stopped, deleted, or reconfigured.

## Acceptance contract

1. `APP_ENV=prod`, explicit secrets, no demo accounts, and automatic migration to
   the repository head.
2. `/api/live` and `/api/ready` are checked through the reverse proxy; readiness
   includes the database dependency.
3. Restarting API, web, or PostgreSQL preserves the named-volume data.
4. `pg_dump` is verified and restored into a separately named, disposable
   PostgreSQL container on the project network. Restore drills never target the
   running application database.
5. A failed readiness or missing secret fails closed. No cloud resource, DNS,
   production secret, customer data, or production migration is touched.

## Current boundary

This phase can establish a reproducible local deployment and evidence. Cloud
provider, region, external object storage, credentials, and internet production
remain deferred under Phase 19 governance decisions.
