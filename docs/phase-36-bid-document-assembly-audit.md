# Phase 36 — Bid Document Assembly Read-only Audit

Status: **AUDIT COMPLETE**

Baseline: `c81c9cb2c170039aaea4d207554ba3de630d4924`
Migration head: `136001_product_selection`
Scope: repository facts only; no Phase 36 implementation is included.

## 1. Executive finding

The repository has useful upstream authorities and a V1.1 execution-document foundation, but it does not yet have a canonical Bid Assembly aggregate. `DocumentsCenter` is API-backed and can register material references, create a JSON `SubmissionSnapshot`, and record result evidence. It does not persist an ordered manifest, pin authoritative Phase 33/34/35 versions, validate completeness or cross-domain consistency, freeze a human-reviewed bid package, store binary artifacts, or export a generated DOCX/PDF/package.

Therefore:

- `DocumentsCenter`: **PARTIAL / LEGACY FOUNDATION**.
- `BidDocument`: **LEGACY parser record**, not a package authority.
- `SubmissionSnapshot`: **reusable immutable JSON evidence**, but not a Phase 36 package model.
- Phase 33 confirmed analysis, Phase 34 locked quote, Phase 35 confirmed selection/snapshot, and human-accepted final solution content are reusable authoritative inputs.
- Navigation convergence is not eligible until API, UI, RBAC, artifact, validation, freeze, and Browser E2E replacement coverage exists.

## 2. Capability matrix

| Capability | Current UI | API / service | Model / table | File / artifact | Tenant / RBAC / audit | Tests / E2E | Status | Reusable / action |
|---|---|---|---|---|---|---|---|---|
| Documents workspace | `DocumentsCenter.tsx` | `/api/v11/projects/*` | `BidDocumentArtifact`, snapshots/evidence | references only | tenant membership; coarse authenticated writes; client actor fields remain | adjacent V1.1 coverage | PARTIAL | reuse UI concepts; replace with canonical assembly workspace |
| Legacy bid document | BidDocAnalysis | `/api/biddoc/analyze`, `/apply` | `bid_documents` | extracted/truncated text in DB | legacy tenant path | parser/RAG tests and E2E | LEGACY | read compatibility only |
| Tender source document | TenderCenter | tender APIs/service | `tender_documents`, `tender_sections` | extracted text in DB | tenant-scoped | tender tests | PARTIAL | authoritative source reference, not binary store |
| Document parser | upload UI | `docparse.extract_text` | parser output persisted by callers | PDF/DOCX/TXT bytes processed in memory | endpoint auth | parser/biddoc tests | COMPLETE for extraction | reuse; it is not generation/export |
| Requirements | analysis/tender UI | tender/analysis services | `requirements`, `analysis_items`, `analysis_evidences` | DB evidence metadata | tenant/RBAC in canonical analysis | Phase 33 tests/E2E | COMPLETE upstream | consume current CONFIRMED analysis only |
| Score response | scoring/strategy UI | scoring/strategy APIs | `score_cards`, `score_items_v2`, strategy/link tables | DB | tenant/RBAC | scoring/strategy tests/E2E | COMPLETE upstream | pin explicit card/items/approved strategy versions |
| Solution content | SolutionWorkspace | workspace/solution/review services | `solutions`, chapters, sections, `solution_contents`, versions | DB text | Human Accept path requires identity bridge + `review.accept`; audited review | solution/review E2E | COMPLETE upstream with gate | only `content_type=final`, `source=human` from accepted review |
| Product selection | SelectionWorkspace | selection API/service | selection aggregate + immutable `selected_product_snapshots` | DB JSON/text digest fields | tenant + selection RBAC + server actor | Phase 35 tests/E2E | COMPLETE upstream | consume current CONFIRMED and immutable snapshot |
| Pricing | PricingWorkspace | pricing API/service | `quotes`, versions/items, submission/product quote snapshots | DB snapshot/digest | tenant + pricing RBAC + server actor | Phase 34 tests/E2E | COMPLETE upstream | consume current LOCKED version/snapshot; never recalculate |
| Material registration | DocumentsCenter | V1.1 artifact endpoints | `bid_document_artifacts` | `content_ref`/`source_ref` strings | tenant check; no dedicated assembly RBAC/audit | V1.1 tests | PARTIAL | migrate/bridge references; not binary authority |
| Qualification materials | material kind=`commercial` | generic artifact API | no qualification-specific model/verification | reference strings | no verification permission/state | no dedicated E2E | PARTIAL | manifest item + verified artifact binding required |
| Attachments | material record form | generic artifact API | no upload object | no upload/storage/download | no artifact RBAC/audit | missing | MISSING | add tenant-owned artifact metadata/storage contract |
| Submission snapshot | DocumentsCenter | `/api/v11/projects/{id}/submit` | `submission_snapshots` | immutable JSON + SHA-256 | tenant checked; `submitted_by` client supplied | V1.1 tests | PARTIAL | evidence foundation; not canonical frozen package |
| Ordered manifest/volumes | none | none | none | none | none | none | MISSING | canonical manifest required |
| Section source binding | manual reference strings | none | no typed source/version/digest relation | none | no cross-domain binding guard | none | MISSING | typed, tenant-safe binding required |
| Completeness validation | progress-like UI elsewhere | no assembly validator | none | none | none | none | MISSING | structured findings required |
| Consistency validation | solution review has text checks | `review.py` solution-only heuristics | review results | none | review pipeline | review tests | PARTIAL / not assembly | reuse issue vocabulary, build deterministic assembly checks |
| AI review | AI review/simulation UI | existing Review/Simulation | `review_results`, simulations | none | Recommendation ≠ Final | tests/E2E | PARTIAL reusable | advisory findings only; never freeze/clear blocker |
| Templates | TemplatesCenter / SchemeCenter | workflow/template and legacy module services | template/knowledge records | DB content | authenticated paths | template tests/E2E | PARTIAL | structure/source material only, never project authority |
| Knowledge citations | analysis/AI surfaces | RAG validator | knowledge docs/chunks | DB text/metadata | authorized recall + server citation validation | citation tests | COMPLETE reusable | preserve verified citation provenance in source binding |
| DOCX input | upload controls | `python-docx` extraction | no output model | bytes read in memory | endpoint auth | parser coverage | COMPLETE input only | generation is missing |
| PDF input | upload controls | `pypdf` extraction | no output model | bytes read in memory | endpoint auth | parser coverage | COMPLETE input only | generation/merge is missing |
| DOCX generation | none | none | none | none | none | none | MISSING | Phase 36 formal output candidate |
| PDF generation/merge | none | none | none | none | none | none | MISSING | defer unless an approved renderer is introduced |
| Export/download/package | product CSV export only | no bid package endpoint | none | no stable package binary | none | none | MISSING | add authenticated artifact download/export |
| Inquiry / BidTask | legacy pages | CRUD | `inquiries`, `bid_tasks` | DB | legacy tenant paths | business E2E | LEGACY/PARTIAL | optional manifest/reference inputs only |
| Result evidence | DocumentsCenter/results | V1.1 result API | `submission_evidence` | reference string | tenant checked; client `recorded_by` | result E2E | PARTIAL downstream | outside pre-submission freeze authority |
| AuditLog | no assembly view | generic audit helper | `audit_logs` | DB | available architecture | broad tests | PARTIAL | all assembly transitions must record events |
| Navigation | `/documents` | route exists | n/a | n/a | visible | route/business E2E partial | LEGACY | do not hide before replacement coverage |

## 3. File and artifact boundary

The application serves compiled frontend assets with `StaticFiles`/`FileResponse`, but that is deployment static content, not tenant business-artifact storage. Uploaded tender files are parsed in memory and only extracted text/JSON is stored. `BidDocumentArtifact` stores `content_ref` and `source_ref` strings without filename, media type, byte size, object key, digest, storage backend, verification state, or a protected download endpoint. No repository code performs formal DOCX/PDF generation, merging, or package download.

Package authority must therefore not be represented by a temporary local path or an unverified string reference.

## 4. Security findings

- Canonical Phase 33–35 services provide tenant isolation, RBAC and server-derived actors suitable for reuse.
- V1.1 document endpoints validate tenant/project ownership, but use generic authenticated access and accept `created_by`, `submitted_by`, `decided_by`, and `recorded_by` from the client. They cannot be reused as the formal freeze authority.
- There are no `bid_assembly.*` permissions, no assembly-specific cross-tenant source-binding guard, and no freeze audit event.
- Formal assembly must resolve `User → Identity Bridge → TenantUser → RBAC` and derive the actor server-side.

## 5. Gaps that block canonical replacement

No canonical aggregate/version lifecycle; no ordered manifest; no typed/pinned source binding; no stable binary artifact contract; no deterministic validation findings; no human review/freeze transaction; no authoritative-version continuity; no formal export/download; no dedicated RBAC/audit; and no end-to-end browser proof. Consequently, no legacy navigation or API cutover is authorized.
