# Changelog

All notable changes to Bid Platform are recorded here. Versions follow Semantic
Versioning; release tags use the matching `vMAJOR.MINOR.PATCH` form.

## [1.0.0] - 2026-09-19

### Added

- Tenant-isolated bidding operations, scoring, strategy, solution, result, and retrospective workflows.
- Provider/model-separated AI Gateway, Agent tools, workflow orchestration, RAG, and server-verified citations.
- Human confirmation gates for final results, knowledge deposit, and write-capable Agent tools.
- PostgreSQL/Alembic migration support, real backup/restore workflow, structured observability, and browser E2E coverage.

### Security

- System-level `platform_admin` isolation, tenant RBAC, identity bridge fail-closed behavior, and MCP task scope enforcement.
- Production password lifecycle, session expiry, login brute-force protection, secret references, least-privilege CI, and non-root containers.

### Verification

- Blocking backend, PostgreSQL, frontend, browser E2E, and Docker runtime CI gates.

[1.0.0]: https://github.com/allenspatrickjjj-svg/bid-platform/releases/tag/v1.0.0
