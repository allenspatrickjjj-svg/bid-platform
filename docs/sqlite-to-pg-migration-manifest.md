# SQLite → PostgreSQL Migration Manifest (Local Runtime & Data Convergence)

> Phase: post-Phase-28 local convergence. Authoritative baseline: HEAD `e460e2f`, Phase 28 = SEALED.
> Scope: **local-only**. No cloud / production / remote changes. The objective is to make
> PostgreSQL the canonical local runtime database and `:18080` the canonical local entry,
> retiring the host `:8000` SQLite dev runtime.

## 1. Source of truth (authoritative)
- File: `backend/bid_platform.db` (host dev SQLite).
- Alembic head: **`132001`** (`alembic_version`).
- Business tables: **68** (69 incl `alembic_version`).
- SHA256 (pre-migration): `02c8d52a3167e84f4898a67f6d2c9013ea72c8f7f831167451dc784078469d06`.
- Backup (verbatim copy): `backups/bid_platform.authoritative.132001.db` (same SHA256).
- Contains the **complete Phase 28 dataset** (see §5).

## 2. Target (current local-prod PostgreSQL)
- Container: `bid-platform-local-prod-postgres-1` (postgres:16), DB `bid`, role `bid`.
- Compose network `bid-platform-local-prod-net`; api connects via `postgres:5432`.
- Alembic head (current): **`127001`** — **5 revisions behind** the source.
- Business tables: **58** (59 incl `alembic_version`).
- Data: governance bootstrap only (tenants=1, users=1, tenant_users=0). **No Phase 28 records.**
- Backup (pre-cutover): `backups/postgres-bid.pre-cutover.sql` (141,160 bytes).

## 3. Schema delta to apply on PostgreSQL (must go through Alembic, NOT a SQLite schema dump)
`127001 → 132001` = the following 5 migrations (already present in HEAD `e460e2f`):
- `128001` v11 bid execution snapshots
- `129001` external dispatch contract (adds `external_dispatches`, `external_execution_attempts`)
- `130001` system tenant governance (adds `tenant_governance_grants`, `system_role_assignments`)
- `131001` external result review provenance (adds `review_results`, `review_issues`, `score_simulations`; extends `result_reviews`)
- `132001` knowledge deposit provenance (extends `knowledge_documents`)

→ After `alembic upgrade head`, PostgreSQL business-table count must equal the source (68).

## 4. Migration approach (auditable, repeatable, fail-closed)
- Tool: `backend/scripts/migrate_sqlite_to_pg.py` (committed). Uses the existing ORM
  (`models` / `database.Base.metadata`) + SQLAlchemy Core reflection of the SQLite source.
- Pipeline: SQLite → validated export → dependency-aware import → PostgreSQL transaction →
  sequence repair → verification.
- **Preserve**: row IDs (explicit PK insert), timestamps, audit events, provenance, tenant
  boundaries, digest values.
- **Fail closed**: any PK conflict, FK violation, type coercion error, or row-count mismatch
  aborts the run (no silent skip / no silent coercion).
- **IDs preserved where required**: all tables inserted with explicit PKs so relationships
  and Phase 28 references stay intact.
- **Sequence repair**: after bulk insert, reset every serial/identity sequence to
  `max(id)+1` per table (so future inserts don't collide).
- **NOT** a test fixture / demo reseed. `BID_SKIP_DEMO` semantics preserved; no seed() called.

## 5. Phase 28 evidence — must be preserved verbatim (do NOT regenerate)
| Artifact | Key | Expected after migration |
|---|---|---|
| Job | `ai_jobs.id=23` | present, `status=completed` |
| Attempt | `external_execution_attempts.id=1` | present, `status=SUBMITTED`, digest `cc783f5a…` |
| External Result digest | — | `cc783f5a43b4…cd79` (== Attempt#1 submission_digest) |
| Review | `review_results` (Review #14, `source_job_id=23`) | present, `source_result_digest=cc783f5a…` |
| Simulation | `score_simulations` (Simulation #14, `review_id=14`) | present |
| Human Accept | `result_reviews.id=5` | present, `decision=accept`, `final_version=1`, `reviewed_by=tenant1-user2` |
| Final | `solution_contents.id=11` | present, `content_type='final'`, `source='human'`, `version_no=1` |
| Knowledge Deposit | `knowledge_documents.id=19` | present, `source='accepted-final'`, `accepted_by=tenant1-user2`, `source_digest=cc783f5a…` |
| Governance bootstrap | admin user / tenant / RBAC | preserved |
| Identity | User 1 / User 2 + RBAC | preserved (no regeneration) |

Provenance chain to prove post-migration:
`Attempt#1.submission_digest == External Result digest == Review#14.source_result_digest == KB#19.source_digest == cc783f5a…`
- Human Accept count = **1**
- Final count (authoritative accepted) = **1**
- Knowledge Deposit count = **1**

## 6. Hard rules (from authorization)
- **No** copying the `.db` file into PostgreSQL. Migration is row-level via the tool.
- **No** building PostgreSQL schema from a SQLite schema dump. Schema comes only from Alembic.
- **Shadow first**: first migration goes to an isolated `bid_shadow` database; current
  `bid` is not overwritten during shadow.
- **Local-only**: no docker system/volume prune, no force-delete volume, no destructive
  migration without backup, no production/cloud changes.
- **Cutover only after** shadow fully passes; backup `bid` again immediately before cutover.
- After success: SQLite retained (read-only archive / recovery evidence), host `:8000`
  runtime stopped, `:18080` becomes canonical.

## 7. Rollback
- PostgreSQL: restore `backups/postgres-bid.pre-cutover.sql` (or recreate `bid` from dump).
- SQLite: original `backend/bid_platform.db` never modified; `backups/…db` is the verified copy.
- Image: rebuild from `e460e2f` is reproducible.

## 8. Verification gates
- Schema: `alembic current` = `132001`, `alembic heads` = `132001`.
- Shadow: table/row counts match source; PK/FK/sequence/tenant/digest/provenance integrity;
  app boot; `/api/live`, `/api/ready`, login, Job#23, assessment, Final, Knowledge#19.
- Post-cutover (on canonical `bid`): same read-only acceptance; do NOT re-Accept / re-Deposit.
- Regression: backend full, strict, compile, PG migration smoke, frontend, TS, build,
  Browser E2E, Docker, migration verification, backup/restore sanity.
