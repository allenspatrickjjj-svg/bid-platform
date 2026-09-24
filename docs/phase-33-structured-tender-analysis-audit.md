# Phase 33 Structured Tender Analysis — Read-only Audit

Status: **AUDIT COMPLETE / SPEC FROZEN FOR REVIEW**
Baseline: `db38b346938d5cadb4e155af06db18eb77f3707e`
Migration head: `133001`

## Scope and evidence

This audit traces the existing tender-analysis path from UI through API, service, model, database, AI, audit, RBAC, tests, and browser coverage. It is an evidence record, not an implementation change. Phase 32 remains sealed; Phase 34 (quote engine) and Phase 35 (product/indicator matching) are not started.

## Current capability matrix

| Capability | Current evidence | Finding |
|---|---|---|
| Tender/document storage | `Tender`, `TenderDocument`, `TenderSection`; document content and section ordering are persisted | **PARTIAL** — no analysis-version ownership |
| Parsing/extraction | `/api/biddoc/analyze`, parser and AI/simulated fallback | **PARTIAL** — output is a draft-like response, not a persisted structured analysis |
| Business/technical/price views | `frontend/src/pages/AnalysisCenter.tsx` reused by three routes and filters dashboard score data | **SIMULATED_ONLY** as structured analysis; no coherent analysis model |
| Requirements | `Requirement` linked to tender/section with category/name/content/source_ref | **PARTIAL** — no page/digest/provenance lifecycle |
| Scoring | `ScoreCard`, `score_items_v2`/`BizScoreItem`, `Evidence` | **COMPLETE** as the existing scoring projection; not an analysis-item model |
| Tender strategy | `TenderStrategy`, SWOT and score-item references, provenance fields | **PARTIAL** — no analysis-item relationship |
| Human confirmation | Existing Solution/AI review/accept/final pipeline | **PARTIAL** — no AnalysisVersion/AnalysisItem confirmation gate |
| Evidence | `Evidence` is a child of `BizScoreItem` | **PARTIAL** — not first-class evidence for extracted analysis items |
| AI provenance | AI jobs/results and audit mechanisms exist | **PARTIAL** — extraction cannot become a confirmed fact through an explicit analysis lifecycle |
| Tenant/RBAC | tenant ownership, identity bridge, RBAC and fail-closed guards exist in current platform | **COMPLETE baseline** — new analysis endpoints must reuse them |
| Browser E2E | Existing pages and phase-specific E2E cover adjacent workflows | **MISSING** for versioned structured analysis review/confirm |

## Actual gaps

1. There is no `TenderAnalysis` / append-only `TenderAnalysisVersion` / version-owned `AnalysisItem` aggregate.
2. The three analysis routes are views over existing score/dashboard data, not three domains over one persisted model.
3. `/api/biddoc/apply` currently writes legacy `score_items`; this must become compatibility-only after cutover and must not create new legacy writes.
4. Evidence lacks a multi-row analysis-item child carrying document, location, digest/version, and extraction provenance.
5. No explicit AnalysisItem ↔ ScoreItem or AnalysisItem ↔ Strategy link model exists.
6. Human confirmation is not an AnalysisVersion state transition with server-derived actor identity.
7. Existing scoring projection must remain; replacing it would break established scoring behavior.

## Frozen architecture decisions

- One tender has one logical `TenderAnalysis`; revisions are append-only `TenderAnalysisVersion` records.
- Items belong to exactly one analysis version. Confirmed versions are immutable; edits create a new version. The latest `CONFIRMED` version is authoritative.
- Item domains are `BUSINESS`, `TECHNICAL`, and `PRICE`; UI views may filter the same model.
- AI and rules may create drafts or recommendations only. They never create `CONFIRMED` facts.
- Human confirmation uses authenticated `User → Identity Bridge → TenantUser → tenant RBAC`; actor IDs are never accepted from the client.
- `ScoreCard` + `score_items_v2`/`BizScoreItem` remains the canonical scoring authority. `AnalysisItem` is not a score item.
- Analysis-to-score and analysis-to-strategy relationships are explicit many-to-many links.
- Evidence is first-class, can have multiple rows per item, and preserves source location and digest/version.

## Required non-regressions

`AI_CONFIRMED_FACT=0`, `CLIENT_TRUSTED_ACTOR=0`, `SCORE_DUAL_WRITE=0`, `THIRD_SCORE_MODEL=0`, `CONFIRMED_VERSION_IN_PLACE_MUTATION=0`, and `CROSS_TENANT_LINK=0`. After cutover, `LEGACY_SCORE_NEW_WRITES=0`.

