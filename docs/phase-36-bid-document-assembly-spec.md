# Phase 36 — Bid Document Assembly Frozen Specification

Status: **SPEC READY FOR FREEZE**

This is a target architecture. It does not describe existing capability and does not authorize a migration or implementation.

## 1. Architecture decisions A1–A10

**A1 — Aggregate.** Use one `BidAssembly` per `(tenant_id, tender_id)` with append-only `BidAssemblyVersion[]`. The authoritative version is the current `FROZEN` version, never the numerically latest row.

**A2 — Manifest.** Persist the document manifest independently. A configurable tree supports business, technical, price and attachment volumes without imposing exactly three volumes.

**A3 — Source binding.** Persist typed bindings resolved through a server-owned Source Resolver Registry. The client may request only an allowed `source_type` and `source_id`; the resolver derives tenant, authoritative state, version/snapshot ID, digest and provenance. Allowed types are `HUMAN_FINAL_SOLUTION`, `CONFIRMED_ANALYSIS`, `SCORECARD`, `TENDER_STRATEGY`, `SELECTED_PRODUCT_SNAPSHOT`, `LOCKED_QUOTE_VERSION`, `PRICE_SUBMISSION_SNAPSHOT`, `VERIFIED_ATTACHMENT`, and `MANUAL_REVIEWED_CONTENT`. Bindings point downstream only and never modify upstream aggregates. Client-supplied source tenant/version/digest/authority fields are ignored or rejected.

**A4 — Frozen package.** Use an independent immutable `BidPackageSnapshot`. A frozen version remains the reviewed structure; the snapshot captures canonical manifest JSON, source pins/digests and generated artifact set so the package is reproducible without mutable live reads.

**A5 — Artifact separation.** Business metadata lives in relational tables. Binary bytes live behind an `ArtifactStore` interface. Phase 36 implements `LocalArtifactStore` using a centralized `BID_ARTIFACT_ROOT` configuration and a persistent Docker volume; object storage remains a later adapter. Storage keys are server-generated in tenant-safe namespaces. Writes are atomic, path traversal is denied, existing keys are never silently overwritten, and reads reverify SHA-256. The database stores stable ID, storage key, media type, filename, size and SHA-256—not a temporary absolute path.

**A6 — output.** Phase 36 formal output is a real deterministic DOCX stored in ArtifactStore and available through authenticated download. The structured immutable package snapshot is also required. PDF generation is explicitly not implemented in Phase 36; parser libraries do not prove PDF generation capability and no Office/LibreOffice/browser/SaaS renderer is introduced. A ZIP container is optional and must not delay the required DOCX.

**A7 — validation.** Completeness and consistency share one `BidValidationRun` / `BidValidationFinding` model with typed rule codes, severity and source references.

**A8 — blockers.** Mandatory `BLOCKER` findings cannot be overridden in Phase 36. Warnings may be acknowledged during human review with reason and audit. A future blocker-override power would require a separate governance decision and permission; it is not assumed.

**A9 — upstream authority.** Bind only current `CONFIRMED` TenderAnalysis, approved/active score strategy, human-accepted final SolutionContent, current `CONFIRMED` ProductSelection with `SelectedProductSnapshot`, and current `LOCKED` QuoteVersion with immutable price snapshot. Freeze revalidates authority and pins all digests atomically. It never writes upstream tables.

**A10 — legacy cutover.** Keep `/documents`, `BidDocument`, V1.1 artifact/snapshot APIs and deep links during expand/transition. Import or link explicit records without dual-write or guessed mapping. Navigation convergence is a later seal action only after canonical API/UI/RBAC/artifact/validation/freeze/E2E coverage.

No unresolved architecture or product decision blocks implementation after this specification is frozen.

## 2. Proposed schema

### 2.1 Aggregate and versions

`bid_assemblies`

- `id` PK; `tenant_id` FK; `tender_id` FK; optional `biz_project_id` FK.
- `name`, `created_by_principal_id`, `created_at`.
- unique `(tenant_id, tender_id)` and tenant/tender index.

`bid_assembly_versions`

- `id` PK; `tenant_id`; `bid_assembly_id` FK; `version_no > 0`.
- status: `DRAFT | REVIEWING | FROZEN | SUPERSEDED`.
- `created_by_principal_id`, `reviewed_by_principal_id`, `frozen_by_principal_id`.
- `created_at`, `submitted_at`, `reviewed_at`, `frozen_at`, `superseded_at`.
- `manifest_digest`, `validation_digest`, `note`.
- unique `(tenant_id, bid_assembly_id, version_no)`.
- confirmed/frozen rows are immutable through the service and database immutability guard used by existing snapshots.

Lifecycle:

```text
DRAFT → REVIEWING → FROZEN
REVIEWING → DRAFT          (revision requested)
FROZEN → SUPERSEDED        (only inside successful successor freeze transaction)
```

Creating v2 from frozen v1 leaves v1 authoritative. A failed v2 freeze leaves v1 `FROZEN`. A successful transaction freezes v2, creates its snapshot, and supersedes v1 atomically.

### 2.2 Manifest and source bindings

`bid_manifest_items`

- `id`, `tenant_id`, `assembly_version_id`, nullable `parent_id`.
- `order_index`, `title`, `section_type`, `required`, `status`.
- `validation_state`, `manual_content`, `manual_content_digest`.
- check that parent belongs to the same version/tenant; unique sibling order.

`bid_section_source_bindings`

- `id`, `tenant_id`, `manifest_item_id`.
- `source_type`: the fixed Source Resolver Registry enum defined in A3.
- `source_entity_id`; server-derived `source_version_id`, `source_digest`, `source_tenant_id`, `authoritative_state`; optional `artifact_id`.
- `provenance_json`, `bound_by_principal_id`, `bound_at`, `validated_at`.
- unique typed source per manifest item; same-tenant ownership verified by the service rather than trusting polymorphic IDs.

Manual content is allowed only in a working version. It must be human-reviewed and its digest is pinned at freeze.

### 2.3 Artifacts and frozen snapshot

`bid_artifacts`

- `id`, `tenant_id`, `stable_key`, `storage_backend`, server-generated `storage_key`.
- `filename`, `content_type`, `size_bytes`, `sha256_digest`.
- `source_kind` (`UPLOADED | GENERATED`), `verification_status`.
- `created_by_principal_id`, `created_at`, `verified_by_principal_id`, `verified_at`.
- unique `(tenant_id, stable_key)` and `(tenant_id, sha256_digest, source_kind)` where appropriate.

`bid_package_snapshots`

- `id`, `tenant_id`, `assembly_version_id`, `snapshot_no`.
- canonical `manifest_json`, `source_pins_json`, `artifact_set_json`.
- `package_digest`, `frozen_by_principal_id`, `frozen_at`.
- unique version and package digest; immutable UPDATE/DELETE denial.

`bid_package_artifacts`

- `tenant_id`, `package_snapshot_id`, `artifact_id`, `role`, `order_index`.
- unique `(package_snapshot_id, artifact_id, role)`.

### 2.4 Validation and review

`bid_validation_runs`

- `id`, `tenant_id`, `assembly_version_id`, `run_no`, `ruleset_version`.
- `status`, `finding_digest`, `started_at`, `completed_at`, `requested_by_principal_id`.

`bid_validation_findings`

- `id`, `tenant_id`, `validation_run_id`, optional `manifest_item_id`.
- `rule_code`, `kind` (`COMPLETENESS | CONSISTENCY`), severity `INFO | WARNING | BLOCKER`.
- `message`, `source_refs_json`, `details_json`, `resolution_status`.
- warning-only `acknowledged_by_principal_id`, `acknowledged_at`, `acknowledgement_reason`.

`bid_assembly_reviews`

- append-only review decisions `APPROVE | REQUEST_CHANGES`.
- server-derived principal, reason, validation-run reference and timestamp.
- approval does not itself freeze; freeze performs a final validation transaction.

Proposed new tables: **10**. Existing tables extended: **none**. Links are downstream-owned; no Phase 33/34/35 table receives an assembly FK.

## 3. Deterministic validation contract

Completeness rules emit explicit findings for missing required section/attachment/qualification/technical response/product snapshot/price snapshot, unresolved mandatory analysis blocker, unresolved score response, empty formal section, invalid source, or non-authoritative source at freeze time.

Consistency rules compare requirement-to-solution mapping, requirement-to-selected-product match, selected product-to-quote-item snapshot, quote snapshot-to-price volume, score item-to-response section, brand/model across technical and price volumes, and quantity across selection/quote/package. The validator consumes upstream facts; it does not repair them.

Freeze requires: latest validation run successful, `BLOCKER=0`, all required items complete, human review approval, and every source still same-tenant, authoritative and digest-matching. Warnings require explicit acknowledgement and reason. There is no blocker override endpoint, permission, hidden bypass, or admin force-freeze in Phase 36.

## 4. API and service contract

Proposed endpoints:

- `POST/GET /api/bid-assemblies` and `GET /api/bid-assemblies/{id}`.
- `POST /api/bid-assemblies/{id}/versions`; `GET /versions/{version_id}`.
- manifest item create/update/reorder/delete only while DRAFT.
- source bind/replace/remove only while DRAFT, with typed authoritative-source resolver.
- artifact upload/verify/download through tenant-scoped artifact service.
- `POST /versions/{id}/validate`; list runs/findings; acknowledge WARNING.
- `POST /versions/{id}/submit-review`; `POST /versions/{id}/review`.
- `POST /versions/{id}/freeze`; `GET /bid-package-snapshots/{id}`.
- `POST /snapshots/{id}/export` for deterministic DOCX; protected download by stable artifact ID.

All mutations derive actor and tenant from the authenticated session/identity bridge. Request bodies contain no trusted actor fields. Exports are generated from the immutable snapshot, never live upstream state. Freeze is successful only after the DOCX bytes are generated, atomically stored, digested, and linked to the package snapshot; renderer/storage failure rolls back DB authority state so no formal-artifact success can be claimed.

## 5. RBAC, isolation and audit

Permissions: `bid_assembly.read`, `bid_assembly.write`, `bid_assembly.review`, `bid_assembly.freeze`, `bid_assembly.export`. Freeze does not follow from platform-admin status or write permission. Every aggregate, version, manifest item, finding, artifact, snapshot and source resolver enforces tenant ownership. Cross-tenant assembly, section, artifact and source binding return deny/not-found.

Append-only audit events: assembly create, revision create, manifest change, source bind/replace/remove, artifact upload/verify, validation requested/completed, warning acknowledged, review decision, freeze, export and download. Freeze audit includes actor principal, version, validation digest, package digest and source-pin digest.

## 6. AI boundary

AI may propose structure/bindings and advisory findings. AI output is stored as recommendation/provenance only. It cannot supply authoritative actor identity, mark a source valid, acknowledge a warning, remove/override a blocker, freeze a package, fabricate an attachment/signature/qualification, or mutate analysis/solution/selection/quote facts.

## 7. Migration, rollout and rollback

Use additive migration `137001_bid_document_assembly` with `down_revision=136001_product_selection` after the corrective-spec CI is green. Create only the necessary new tables and permissions; do not alter or delete legacy tables or any Phase 33–35 authority. Start with canonical APIs/UI dark-launched while legacy remains read/write compatible. Explicitly link/import selected legacy material references; do not dual-write. Cutover requires replacement coverage and a separate seal checkpoint. Rollback disables canonical writes/UI while preserving formal artifacts operationally; destructive cleanup is never part of application rollback.

## 8. Test and Browser E2E gates

Tests must prove lifecycle/authority continuity, immutable snapshots/artifacts, upstream-status rejection, no pricing recalculation, deterministic findings, warning acknowledgement, blocker denial, forged actor denial, cross-tenant denial for every resource/link, digest verification, export reproducibility, and migration up/down/re-upgrade on SQLite and PostgreSQL.

Browser E2E must use real HTTP and authenticated tenant RBAC to build a manifest, bind confirmed/locked/final upstream sources, upload and verify an attachment, observe structured blockers, resolve them through legitimate source changes, review, freeze, export/download, create v2, fail v2 freeze while v1 remains authoritative, then successfully freeze v2. Navigation convergence is tested only after this replacement coverage passes.

## 9. Frozen invariants

```text
ASSEMBLY_REWRITES_UPSTREAM_FACT = 0
DRAFT_ANALYSIS_AS_FORMAL_ASSEMBLY_INPUT = 0
DRAFT_QUOTE_AS_FORMAL_ASSEMBLY_INPUT = 0
DRAFT_SELECTION_AS_FORMAL_ASSEMBLY_INPUT = 0
AI_DRAFT_AS_FINAL_SOLUTION_INPUT = 0
ASSEMBLY_AS_PRICING_AUTHORITY = 0
LIVE_PRODUCT_AS_FROZEN_PRODUCT_EVIDENCE = 0
CLIENT_TRUSTED_FREEZE_ACTOR = 0
CLIENT_TRUSTED_SOURCE_DIGEST = 0
CROSS_TENANT_ASSEMBLY_ACCESS = 0
CROSS_TENANT_SOURCE_BINDING = 0
CROSS_TENANT_ARTIFACT_ACCESS = 0
FROZEN_PACKAGE_IN_PLACE_MUTATION = 0
AUTHORITATIVE_PACKAGE_GAP = 0
BLOCKER_IGNORED_WITHOUT_GOVERNANCE = 0
BLOCKER_OVERRIDE_IMPLEMENTED = 0
FABRICATED_ARTIFACT_EVIDENCE = 0
LEGACY_DOCUMENT_DUAL_WRITE = 0
FORMAL_DOCX_ARTIFACT_FAKE_SUCCESS = 0
EPHEMERAL_PATH_AS_ARTIFACT_AUTHORITY = 0
```

## 10. Explicitly out of scope

External procurement-platform login/upload/submit, CA/e-signature automation, deadline notifications, opening logistics, production/cloud changes, Phase 37+, and destructive legacy cleanup are not part of Phase 36.
