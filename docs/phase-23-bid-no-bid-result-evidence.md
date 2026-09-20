# Phase 23 — Bid/No-Bid and Result Evidence

Status: IMPLEMENTED (V1.1 foundation)

`bid_decisions` stores every Bid/No-Bid decision, reason, confirmer, timestamp and superseded decision. A submission is rejected until a Bid decision exists. `submission_evidence` records won/lost, rank, bid/award amounts, procuring unit, agency and reference; it is not represented by a generic project status string. The workspace exposes decision and result forms backed by the API.
