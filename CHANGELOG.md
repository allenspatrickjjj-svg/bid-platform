# Changelog

All notable changes to Bid Platform are recorded here. Versions follow Semantic
Versioning; release tags use the matching `vMAJOR.MINOR.PATCH` form.

## [Unreleased] — V1.2 (planning)

### Governance

- Phase 31 — V1.2 Product Planning & Gap Discovery (READ-ONLY) complete and FROZEN.
  Capability matrix + P0/P1/P2/P3 priorities + Phase 32–40 proposal recorded in
  `docs/phase-31-v1.2-product-gap-discovery.md`. Roadmap decisions A1–A4 / P1–P4 approved.
- Phase 32 — Canonical Business Domain Convergence started (READ-ONLY inventory +
  Entity Mapping Matrix first; Legacy = read compatibility, Canonical = single future
  write authority; NO dual-write / NO guessed mapping / NO ID-equality inference).

## [1.2.0] - 2026-10-07

> Phase 32–37 — Canonical Business Domain Convergence (local delivery wave). Version
> frozen at `1.2.0`; `v1.2.0` tag present. Release covers canonical write-authority
> convergence of the core bid journey; legacy domains remain read-compatible.

### Added

- Phase 32 — Canonical entity bridge (`canonical_entity_links`) + legacy write-cutover
  switch (`LEGACY_WRITE_DISABLED`, reversible, endpoints preserved) + lightweight
  canonical domains (product / task / inquiry) (`133001`).
- Phase 33 — Structured Tender Analysis persistence: `tender_analysis` /
  `tender_analysis_versions` (CONFIRMED+TECHNICAL gate) + analysis→score/strategy links (`134001`).
- Phase 34 — Pricing & Quote Engine persistence: `quotes` / `quote_versions` /
  `quote_items` (server-side deterministic calculation, lock/snapshot) (`135001`, `135002`).
- Phase 35 — Product Selection & Indicator Matching: `product_selections` /
  `product_selection_versions` / `selection_candidates` (`source` carries `sourcing`) /
  `selected_product_snapshots` (immutable) (`136001`).
- Phase 36 — Bid Document Assembly: `bid_assemblies` / `bid_assembly_versions`
  (FROZEN) / `bid_artifacts` (hash) / `bid_package_snapshots` (`137001`).
- Phase 37 — Commercial Terms (minimum canonical commercial domain): `commercial_terms`
  (per-tender, DRAFT→SUBMITTED→APPROVED, server-derived approver, content digest)
  (`139001`); RBAC `commercial.read` / `commercial.write` added to `BIZ_ADMIN_PERMISSIONS`.
- Identity bridge security hardening + `biz_admin` minimal canonical authorization
  (tenant-scoped, no system-only permissions).

### Security

- Canonical write authority enforced through Identity Bridge → TenantUser → RBAC chain
  (fail-closed); legacy dual-write eliminated; cross-tenant access returns 404
  (existence non-disclosure).

## [1.1.0] - 2026-09-23

> Phase 22–28 + Local Runtime & Data Convergence + Phase 29 V1.1 RC Closure.
> Formally released as `v1.1.0` under explicit Release Authorization (code release
> only: version bump, release commit, annotated tag, GitHub Release). Production
> deployment, production DB migration, image publish, secrets/DNS and cloud changes
> are NOT authorized and were NOT performed.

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

[1.1.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.1.0
[1.0.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.0.0
