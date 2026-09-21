# Phase 27 — Post-bid Knowledge Deposit

Status: ACCEPTED / SEALED (`2ecda47`, blocking CI green)

External-attempt knowledge deposit is rejected unless an accepted `ResultReview` with
a real `final_version` exists for the package-bound job. Deposit reuses the existing
Flywheel/RAG path, then records `source_type=external_attempt`, `source_id=attempt.id`
and the submission digest for tenant-safe provenance. Repeated deposit is idempotent.
