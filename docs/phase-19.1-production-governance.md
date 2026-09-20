# Phase 19.1 — Production Governance Planning

Status: `PRODUCTION GOVERNANCE DECISION REQUIRED`  
Scope: planning and non-production validation only. No production resource,
secret, DNS record, database, image registry, or customer data is touched.

## Decision matrix

| Decision | Recommended starting point | Alternatives | Impact | Owner decision required |
|---|---|---|---|---|
| RPO | 15 minutes for PostgreSQL; daily verified backup for SQLite | 1 hour / 24 hours | Tighter RPO increases write-ahead/backup frequency and storage cost | Yes — acceptable data loss |
| RTO | 60 minutes for service restore; 4 hours for full DR promotion | 15 minutes with warm standby / next business day | Faster RTO requires standby capacity, automation and on-call coverage | Yes — outage tolerance and budget |
| DR topology | Warm standby PostgreSQL in a separate failure domain; object storage backups | Cold restore only / active-active | Warm standby costs more but makes the proposed RTO measurable | Yes — infrastructure and residency |
| Encrypted backup storage | Versioned, immutable object storage with KMS-managed encryption and lifecycle retention | Managed database backups / encrypted filesystem | Determines retention, recovery speed and compliance evidence | Yes — provider/account and retention |
| Recovery drill environment | Dedicated staging/DR clone with synthetic or scrubbed data | Ephemeral isolated restore per drill | Dedicated environment makes repeatable RTO measurement possible | Yes — environment ownership/cost |
| Incident response | Named primary/secondary on-call, severity matrix and escalation SLA | Outsourced pager / business-hours only | Determines whether RTO is operationally achievable | Yes — people and contact channels |

The values above are recommendations, not approved production settings.

## Minimum questions to unblock governance

1. What maximum data loss (RPO) is acceptable: 15 minutes, 1 hour, or another value?
2. What maximum restoration time (RTO) is acceptable: 1 hour, 4 hours, or another value?
3. Which approved cloud/provider and region may host PostgreSQL, backups and DR?
4. Who owns primary/secondary on-call and the incident escalation channel?
5. Is a dedicated non-production DR environment approved for restore drills?

Until these are answered, the repository may prepare artifacts but must stop
before provisioning or using external production infrastructure.
