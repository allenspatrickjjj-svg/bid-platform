# Changelog

All notable changes to Bid Platform are recorded here. Versions follow Semantic
Versioning; release tags use the matching `vMAJOR.MINOR.PATCH` form.

## [Unreleased] — V1.1 (Release Candidate readiness)

> Phase 22–28 + Local Runtime & Data Convergence. Version bump to `1.1.0`,
> tag `v1.1.0`, GitHub Release and production deployment are deferred and
> require explicit Release Authorization (not granted yet).

### Added

- Phase 22 — Bid Execution Document Workspace backed by `bid_document_artifacts` (API `/api/v11`).
- Phase 23 — Formal Bid/No-Bid decision history and submission/result evidence.
- Phase 24 — Product/quote facts and immutable submission snapshots (migration `128001`).
- Phase 25 — External dispatch, lease claim, attempt/retry, idempotent submission contract (`129001`).
- Phase 26 — Submitted external result into Review → Simulation → Human Accept → Final chain.
- Phase 27 — Human-Accept/Final-gated knowledge deposit with external-attempt provenance.
- Phase 28 — Real WorkBuddy Desktop integration (claim → context → submit, Attempt #1 SUBMITTED),
  `ExternalDispatchCenter` page, 10 MCP tools, knowledge deposit provenance + `uq_kb_accepted_final` (`132001`).
- Local Runtime & Data Convergence — canonical local runtime `:18080` / PostgreSQL (single head `132001`),
  SQLite retired to read-only archive; auditable `scripts/migrate_sqlite_to_pg.py`.

### Security

- Phase 29 — `/api/v11` tenant guard hardening: server-derived tenant via `resolve_tenant_for_user`
  (client-supplied `tenant_id` is now only a selection hint, fail-closed).
- Phase 29 RC — External Dispatch identity boundary (Control Plane / Executor Data Plane):
  executor data-plane operations (`claim`/`heartbeat`/`submit`/`process`/`deposit`/`retry`) now
  reject human HTTP sessions (403); the only executor entry is the MCP authenticated executor
  contract (server-fixed `executor=WorkBuddy` + tenant/task scope). Control-plane `create`/`list`
  derive tenant server-side. 15 new identity-boundary security tests.

### Fixed

- Phase 29 RC — Removed fabricated business scores: `SelectionCenter` no longer shows a
  hardcoded `75 + compared_count*4` score or fixed selection reasons; `ProjectDashboard`
  no longer shows hardcoded AI advice scores. With no formal scoring data source these now
  render "待评估" (score unavailable). Guard test: `frontend/tests/no-hardcoded-score.test.tsx`.

### Accepted V1.1 Limitations (V1.2 product-depth candidates)

- `AnalysisCenter` is read-only (no write actions) — accepted V1.1 limitation; no fabricated
  data, no dead buttons, no broken routes.
- Price Analysis reuses the shared analysis implementation — accepted V1.1 limitation.
- Selection/AI-advice scoring data source is not yet integrated — surfaces render "待评估"
  until a real data source is wired (no fixed/placeholder numbers).

## [1.0.0] - 2026-09-19

### Added

- Tenant-isolated bidding operations, scoring, strategy, solution, result, and retrospective workflows.
- Provider/model-separated AI Gateway, Agent tools, workflow orchestration, RAG, and server-verified citations.
- Human confirmation gates for final results, knowledge deposit, and write-capable Agent tools.
- PostgreSQL/Alembic migration support, real backup/restore workflow, structured observability, and browser E2E coverage.

### Security

- System-level `platform_admin` isolation, tenant RBAC, identity bridge fail-closed behavior, and MCP task scope enforcement.
- Production password lifecycle, session expiry, login brute-force protection, secret references, least-privilege CI, and non-root containers.

### Verification

- Blocking backend, PostgreSQL, frontend, browser E2E, and Docker runtime CI gates.

[1.0.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.0.0
