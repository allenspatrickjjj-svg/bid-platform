# Phase 21 — V1.1 Product Gap Discovery & Roadmap

Status: `V1.1 ROADMAP READY / PRODUCT REVIEW REQUIRED`

This is a repository-evidence audit, not a claim that every screen is a
production workflow. Status is assigned only from code, API, database, browser
E2E, and real-run evidence. A simulated engine or a historical one-off external
session is not treated as a repeatable product integration.

## Capability matrix

| Capability | Status | Evidence and gap |
|---|---|---|
| Tender/project/enterprise master data | PARTIAL | `enterprise.py`, `tender.py`, `routers/bidops.py`, `EnterpriseCenter`, `BidProjectCenter`, E2E project/tender specs. No complete intake-to-close state machine. |
| Tender file import and parsing | PARTIAL | `POST /api/biddoc/analyze`, `BidDocAnalysis`, `TenderDocument`; parser supports uploaded text/PDF/DOCX and sample mode. Sample/failed-AI paths are simulated; no durable file package/worker pipeline. |
| Commercial/technical/price interpretation | PARTIAL | `AnalysisCenter`, `BidDocAnalysis`, score categories and analysis APIs exist. Interpretation is rule/sample oriented and lacks a unified evidence-backed review artifact. |
| Score decomposition and scoring cards | COMPLETE | `ScoreCard`, `BizScoreItem`, evidence APIs, `ScoringWorkspace`, `ScoreCenter`, `biddoc-score-closed-loop.spec.ts`; real CRUD and weighted calculation are covered. |
| Question list / inquiry letter | PARTIAL | `Inquiry`, CRUD routes, `InquiryCenter`, E2E coverage; lifecycle exists but delivery/export/tracking to tenderer is absent. |
| Tender strategy and SWOT | COMPLETE | strategy service/routes, `StrategyWorkspace`, score/capability provenance, versioning/approval, E2E strategy coverage. |
| Construction content / solution authoring | PARTIAL | `Solution`, chapters/sections/content, `SolutionWorkspace`, `SchemeCenter`, `scheme-closed-loop.spec.ts`; document-wide assembly and controlled release are not complete. |
| Product/technical/functional/performance indicator library | PARTIAL | `Product`, `ProductSpec`, `KnowledgeBase`, CSV import/export, search; no explicit versioned indicator catalog with approval/trace to each requirement. |
| Module authoring and historical template rewrite | PARTIAL | `SchemeCenter` real CRUD/template rewrite E2E; `/api/ai/rewrite` is real only when configured and otherwise explicitly `simulated`; no template governance/version diff. |
| Sourcing and multi-brand comparison | PARTIAL | `SourcingCenter`, product/supplier APIs, `sourcing-closed-loop.spec.ts`; comparison/selection is not a complete auditable award decision. |
| Cost and quotation | PARTIAL | `CostQuote`, project cost API, `CostCenter`, `pricing.spec.ts`; no final quote lock, approval, tax/price version, or export package. |
| AI review of solution | COMPLETE (internal/simulated scope) | `review.py`, `/api/solutions/{id}/review`, `SolutionWorkspace`; strategy alignment and simulation are recommendation-only. Default UI explicitly calls `execution_mode=simulated`. |
| Score simulation | COMPLETE (recommendation scope) | `simulation.py`, `/simulate`, `ScoreSimulation`, UI and tests; does not produce Final or replace human decision. |
| Human accept / Final | PARTIAL | `/api/jobs/{id}/review`, result review tables, `AITaskCenter`; real accept requires an existing awaiting-review job. No product-triggered external job creation in UI. |
| Bid execution / submission | MISSING | `ProjectCenter` has stage labels including “正式投标”; `DocumentsCenter` is static status data. No real upload/submission workflow or submission receipt. |
| Off-site opening / printing / packaging / transport planning | MISSING | No corresponding persistent models, APIs, or E2E flows found. |
| Bid/no-bid decision | PARTIAL | Project status has `进行中/中标/未中标/已暂停`; no explicit governed bid/no-bid decision record or approval. |
| Win/loss/rank/amount result | PARTIAL | `BidResult`, `ResultsCenter`, `AnalyticsCenter`, `results` routes and E2E result flow exist; no source-document/result import or immutable award evidence package. |
| Procuring/agency organizations | PARTIAL | Tender fields and enterprise/org models exist; no dedicated relationship/lifecycle and UI evidence for agency role. |
| Bid product brand/model/manufacturer/cost | PARTIAL | Product/ProductSpec and cost/sourcing screens exist; no locked selected-product snapshot linked to final quote/submission. |
| Retrospective and knowledge deposit | PARTIAL | `RetrospectiveCenter`, flywheel and knowledge routes exist; UI explicitly says knowledge is not deposited before human confirmation. No complete win/loss-to-approved knowledge workflow. |
| AI Gateway / Router / Provider + Model registries | PARTIAL | `backend/ai/*`, platform config UI, observability and tests prove routing/config boundaries. Router records `external_ai` but does not execute it. |
| Agent + MCP security boundary | COMPLETE (boundary/tool scope) | `mcp_transport.py`, `mcp_tools.py`, `routers/agents.py`, confirmation and tenant/RBAC tests; no arbitrary SQL or direct DB access. |
| AITaskPackage minimum-context packaging | COMPLETE | `task_package.py`, `AITaskPackage`, workflow-created scoped package, sensitive-key guard and tests. |
| Platform one-click external task creation | MISSING | No UI/API endpoint that selects an approved solution, creates an external job, dispatches it, and tracks a callback. Workflow creates run-scoped packages but is not an external executor. |
| External WorkBuddy/Doubao execution and callback | EXTERNAL_INTEGRATION_REQUIRED | `mcp_transport.py` is a real protocol boundary and historical `V1.0-03-R` records one real WorkBuddy session, but repository runtime has no repeatable outbound dispatch/callback/webhook contract; `ai-architecture.md` says external runtime is schema-only. |
| External result → AI Review → Score Simulation → Human Accept | PARTIAL | `result_pipeline.py`, review/simulation services and AITaskCenter provide downstream pieces; the upstream external result must already exist and cannot be created from the browser. |
| Observability/audit of AI execution | COMPLETE (internal evidence) | `AITrace`, audit, metrics/alerts, `Observability`; external delivery/sink remains outside local product. |

## Repeated/dead/placeholder findings

- `DocumentsCenter.tsx` is a static `DOC_TYPES` array with hard-coded statuses and
  “草稿 v1”; it does not call a document assembly API.
- Several pages share the generic CRUD surface while domain-specific lifecycle
  semantics are absent; this is not evidence of a complete bid workflow.
- `LoginPage.tsx` contains demo-account UI for development. Production seed skips
  demo users, so the UI must not be interpreted as production capability.
- AI screens visibly label fallback output as `simulated`; this is safe and must
  remain distinct from a real provider result.
- `execution_mode=external_ai` is a routing decision/record. Tests explicitly
  assert the router does not trigger MCP or external execution.

## External AI closure verdict

The security boundary is real and tested, and an historical real WorkBuddy MCP
session is documented. The repeatable product loop

`platform trigger → minimum package → external execution → automatic callback → AI Review → Score Simulation → Human Accept`

is **not complete** because platform-triggered dispatch and callback ingestion are
missing. This is an `EXTERNAL_INTEGRATION_REQUIRED` hard pointer, not permission to
invent a fake callback or mark simulated execution as real.

## V1.1 hard-pointer backlog

Ordered by dependency and user-operable closure, not screen count:

1. **V1.1-01 Bid Execution Document Workspace** — replace static DocumentsCenter
   with persisted document artifacts, section status, assembly/version/lock,
   export and submission receipt contracts.
2. **V1.1-02 Bid/No-Bid + Result Evidence** — governed bid/no-bid decision,
   procuring/agency roles, opening/result import, rank/amount evidence and
   immutable outcome snapshot.
3. **V1.1-03 Product/Indicator/Quote Snapshot** — versioned indicator library,
   selected brand/model/manufacturer/cost snapshot, quote approval/lock and
   trace to score requirements.
4. **V1.1-04 External Task Dispatch Contract** — product-triggered creation of
   approved-context AITaskPackage, signed callback/webhook or MCP result ingress,
   idempotency, replay protection and status transitions. Requires external
   executor availability for real acceptance.
5. **V1.1-05 External Review Flywheel** — wire callback result to existing review,
   simulation and human-accept surfaces with verified execution provenance; no
   Final without Human Accept.
6. **V1.1-06 Post-bid Knowledge Deposit** — approved retrospective/result evidence
   to knowledge chunks with provenance, review and tenant isolation.
7. **V1.1-07 Operational external integration** — real provider/executor,
   credentials, callback endpoint exposure and delivery observability; blocked
   until integration owner and credentials are available.

## Minimum product decisions required

1. Is the V1.1 first release expected to support actual electronic submission, or
   only assemble/export a package with a human-operated submission receipt?
2. Which result source is authoritative (manual entry, tenderer notice upload, or
   external procurement integration) for rank/amount/win status?
3. Which external executor and callback ownership are approved for V1.1 (WorkBuddy,
   豆包/Volcengine, or another provider), and who supplies non-production test
   credentials and endpoint availability?
4. Are bid/no-bid, quote lock, and result acceptance required human approvals, and
   which roles may perform them?

## Conclusion

`V1.1 ROADMAP READY / PRODUCT REVIEW REQUIRED`. Phase 0–20 and `v1.0.0` remain
sealed. No V1.1 business implementation is included in this discovery commit.
