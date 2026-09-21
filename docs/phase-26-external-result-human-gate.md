# Phase 26 — External Result → Review → Simulation → Human Accept

Status: ACCEPTED / SEALED (`2ecda47`, blocking CI green)

Submitting a leased attempt writes its recommendation into the package-bound `AIJob`
and moves it to `awaiting_review`. Processing reuses `result_pipeline.process_result`
for existing AI Review and Score Simulation. Existing `ResultReview.human_review`
remains the only Accept/Reject/Revise gate and the only route that can create Final.

The external submission response explicitly reports `external_result_is_final=false`.
