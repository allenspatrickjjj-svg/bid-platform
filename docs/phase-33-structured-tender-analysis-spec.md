# Phase 33 Structured Tender Analysis — Frozen Implementation Specification

Status: **SPEC READY FOR FREEZE**
Scope: schema/API/UI/security/test design only; no migration or implementation is included in this phase document.

## 1. Canonical model

`TenderAnalysis` is the one logical aggregate per `(tenant_id, tender_id)`.

`TenderAnalysisVersion` is append-only. Proposed columns:

| Column | Type/constraint | Meaning |
|---|---|---|
| `id` | bigint PK | version identity |
| `tenant_id` | bigint NOT NULL FK tenant | isolation key |
| `tender_analysis_id` | bigint NOT NULL FK | logical aggregate |
| `version_no` | integer NOT NULL CHECK `>0` | monotonic version |
| `status` | enum/string CHECK `DRAFT,PENDING_REVIEW,CONFIRMED,SUPERSEDED` | lifecycle |
| `source_document_digest` | varchar nullable | source snapshot digest |
| `source_document_version` | varchar nullable | source version |
| `created_by` | bigint NOT NULL FK user | server-derived creator |
| `confirmed_by` | bigint nullable FK user | server-derived confirmer |
| `created_at`, `confirmed_at`, `superseded_at` | timestamptz | immutable audit times |

Unique constraints: `(tenant_id,tender_analysis_id,version_no)`; at most one current `CONFIRMED` version per logical analysis. No UPDATE may mutate confirmed content; superseding creates a new version.

`AnalysisItem` belongs to one version:

| Column | Type/constraint | Meaning |
|---|---|---|
| `id` | bigint PK | item identity |
| `tenant_id`, `analysis_version_id` | NOT NULL FKs | ownership and version |
| `domain` | enum `BUSINESS,TECHNICAL,PRICE` | coherent domain view |
| `requirement` | text NOT NULL | normalized requirement |
| `mandatory` | boolean NOT NULL DEFAULT false | mandatory flag |
| `risk` | text nullable | risk statement |
| `response_strategy` | text nullable | recommendation/draft |
| `owner_user_id` | FK user nullable | assigned owner |
| `status` | enum `PENDING_REVIEW,CONFIRMED,REJECTED` | item review state |
| `confirmed_by`, `confirmed_at` | nullable FK/time | server-derived confirmation |
| `extraction_source` | enum `HUMAN,AI,RULE` | provenance |
| `source_job_id`, `source_result_digest` | nullable | AI result lineage |

`AnalysisEvidence` is a first-class child with `(tenant_id, analysis_item_id, document_id, section_id, page_ref, location_ref, excerpt, source_digest, source_version, extraction_source, source_job_id, created_at)`. Multiple evidence rows are allowed; unique evidence identity is digest plus location, not a single source string.

Explicit link tables:

- `analysis_item_score_item(tenant_id, analysis_item_id, score_item_id, relation_type, created_at)`; unique pair and tenant-safe FKs to `score_items_v2`.
- `analysis_item_strategy(tenant_id, analysis_item_id, strategy_id, relation_type, created_at)`; unique pair and tenant-safe FKs to `tender_strategies`.
- Future-safe hooks may reference `requirement_id`, `product_indicator_id`, `quote_snapshot_id`, or `solution_version_id` only when those canonical domains exist; no Phase 34/35 tables are created here.

## 2. Lifecycle and transactions

Allowed transitions:

```text
DRAFT → PENDING_REVIEW → CONFIRMED
PENDING_REVIEW → REJECTED
CONFIRMED → SUPERSEDED   (only when a new version is confirmed)
```

Creating a version, items, and evidence is one tenant-guarded transaction. Confirmation locks the version, verifies every item is confirmed or explicitly rejected, records authenticated confirmer and audit event, and atomically supersedes the previous confirmed version. A rejected version is never authoritative. No client-supplied actor or status is trusted.

## 3. API contract

Proposed routes (all tenant/project/tender scoped and RBAC guarded):

- `POST /api/tenders/{tender_id}/analysis/versions` — create draft from document/parser output.
- `GET /api/tenders/{tender_id}/analysis` — current summary and confirmed version.
- `GET /api/tenders/{tender_id}/analysis/versions` — append-only history.
- `GET /api/tenders/{tender_id}/analysis/versions/{version_id}` — items/evidence/links.
- `PATCH /api/analysis-items/{item_id}` — edit only draft/pending-review items.
- `POST /api/analysis-versions/{version_id}/confirm` — human confirmation; actor from session.
- `POST /api/analysis-versions/{version_id}/supersede` — create successor draft, never mutate confirmed content.
- `POST/DELETE /api/analysis-items/{item_id}/score-links` and `/strategy-links` — explicit links.
- `POST /api/biddoc/apply` remains compatibility-only and, after cutover, may project to canonical `score_items_v2` but must not insert legacy `score_items`.

Responses expose item status, evidence locations, provenance, linked score/strategy IDs, and audit references. Cross-tenant IDs return a generic not-found/deny response.

## 4. UI contract

Keep one Analysis workspace with Business/Technical/Price filters. Show version badge and source evidence per item. Draft/Pending Review allows edit, reject, link, and request confirmation; Confirmed is read-only and offers “create new revision”. Confirmation dialog states that AI output is a recommendation and records the authenticated user. No separate CRUD engines are introduced.

## 5. Compatibility and cutover

Before cutover, inventory and backfill only through service APIs. During expand, new tables/links are nullable where required and old routes remain readable. Backfill is idempotent and reports conflicts without guessing. Cutover switches `/biddoc/apply` to canonical `score_items_v2`; a guard/test must prove zero new legacy `score_items` writes. Legacy reads remain temporarily for compatibility, then are retired only in a separately approved cleanup phase. Rollback is application-route rollback plus preserving append-only new records; no destructive drop of legacy tables.

## 6. Security and audit

Required permissions are separate: `analysis.read`, `analysis.edit`, `analysis.confirm`, `analysis.link_score`, `analysis.link_strategy`. Tenant membership and project/tender ownership are checked server-side on every operation. `platform_admin` is system-level and does not imply tenant access or `analysis.confirm`. Audit events include create, extract, edit, reject, confirm, supersede, evidence-add, link/unlink, and denied cross-tenant attempts. Actor, tenant, and timestamps are server-derived.

## 7. Test and E2E gates

Unit/API tests cover lifecycle, immutability, evidence integrity, idempotent backfill, link uniqueness, legacy-write guard, forged actor/tenant denial, and AI-draft-only behavior. PostgreSQL tests validate constraints and migration up/down. Browser E2E covers document-to-draft, all three domain views, evidence inspection, human confirmation, confirmed read-only behavior, and a new revision. Regression must retain existing scoring, strategy, review, simulation, tenant/RBAC, and MCP gates.

## 8. Explicit out of scope

No migration, implementation, legacy table removal, Phase 34 quote engine, Phase 35 product/indicator matching, or new review/final/knowledge model is authorized by this specification.

## 9. Freeze invariants

```text
AI_CONFIRMED_FACT = 0
CLIENT_TRUSTED_ACTOR = 0
LEGACY_SCORE_NEW_WRITES after cutover = 0
SCORE_DUAL_WRITE = 0
THIRD_SCORE_MODEL = 0
CONFIRMED_VERSION_IN_PLACE_MUTATION = 0
CROSS_TENANT_LINK = 0
```

