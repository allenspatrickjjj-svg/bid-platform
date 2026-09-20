# Phase 18.3 — Observability Operations

## Probe contract

| Endpoint | Meaning | Dependency access | Failure status |
|---|---|---|---|
| `/api/live` | Application process can serve HTTP | None | Process/network failure |
| `/api/ready` | Application may receive business traffic | Required database check | HTTP 503 |
| `/api/health` | Backward-compatible diagnostic summary | Database/config checks | Diagnostic body; HTTP 200 retained |

Container liveness may continue using `/api/health` for backward compatibility.
Traffic routers and deployment rollout gates should use `/api/ready`; process
restart policy should use `/api/live`.

## External sink contract

- Logs are single-line JSON and must be shipped from stdout/stderr without
  parsing request bodies, authorization headers, cookies, or query strings.
- Preserve `timestamp`, `level`, `logger`, `message`, `request_id`, `trace_id`,
  `status_code`, and `duration_ms`; enforce retention and access externally.
- Metrics and alerts remain tenant-authorized application APIs. An external
  collector must authenticate normally and must not bypass tenant/RBAC checks.
- Alert delivery integrations must be idempotent, rate limited, and must not
  include secrets or customer content. No external destination is configured in
  this repository because credentials and routing require operator approval.

## Suggested operating signals

- Readiness failure count and duration.
- HTTP 5xx rate and p95 latency from structured request logs.
- AI error rate, p95 latency and cost alerts from the existing tenant API.
- Database connection failures and migration/startup failures.
- Backup drill age and last successful restore evidence.

## Boundary

This phase defines stable probe and export contracts. It does not provision an
external logging platform, monitoring account, pager destination, or production
credential.
