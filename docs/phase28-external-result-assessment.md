# Phase 28 — External Result Assessment Repair

Status: engineering repair; Human Accept remains a separate authenticated human action.

## Root cause

`process_result` previously resolved `solution_id` from AIJob, then called the
existing Solution review/simulation on stored Solution text. The real WorkBuddy
submission was in `AIJob.result_json`, not in that Solution; for Job #23 the
Solution text was empty. Thus Review #12 and Simulation #12 describe an empty
Solution and are **not** assessments of the submitted external result. They
remain historical records and are not relabeled or overwritten.

## Repair contract

- The rule review consumes the submitted result's `content` (or `final`)
  directly, without writing any Solution draft or Final.
- The resulting `ReviewResult` stores `source_job_id` and the canonical JSON
  SHA-256 digest. `ScoreSimulation.review_id` points to that exact review.
- Reprocessing the same result returns the same review/simulation; changed
  result or mismatched submitted-attempt digest fails closed.
- A submitted external attempt cannot be Human Accepted until the matching
  review and simulation exist. Authentication, Identity Bridge and tenant RBAC
  remain independent required gates.
- Review and score execution modes remain `simulated`: these are deterministic
  rules applied to a **real** external result, not a real AI review or an
  evidence-backed tender score. Zero score without mapped score items is not a
  credible score estimate.
- The reviewer UI exposes full external content, result provenance, review
  issues and simulation/risk details before the Accept action is shown.

## Phase 28 live evidence constraints

`dispatch_id=1` / `attempt_id=1` must remain historical WorkBuddy evidence.
Job #23 can receive a new append-only sourced review/simulation after its
stored result digest is checked against attempt #1. Do not edit attempt #1,
submit again, perform Human Accept, create Final, or deposit knowledge as part
of the engineering repair.

The original WorkBuddy task context exposed only objective and ID references,
not the full tender text. The human reviewer must treat any document-specific
claims as unverified and may request revision rather than Accept.
