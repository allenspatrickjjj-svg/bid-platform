# Phase 19.4 — Staging/DR Dry-Run and Go-Live Checklist

## Isolated dry-run sequence

1. Select a non-production Staging/DR sandbox and synthetic dataset.
2. Freeze the candidate application SHA and migration head.
3. Verify the encrypted backup object checksum/version and record its age.
4. Restore into the sandbox; do not connect to production endpoints or secrets.
5. Run `/api/live`, `/api/ready`, authentication, tenant isolation, RBAC and
   representative read/write smoke checks.
6. Measure restore duration and observed data loss against RTO ≤8h / RPO ≤24h.
7. Preserve redacted evidence and obtain human sign-off.

## Go-live checklist (authorization gate)

- [ ] Governance baseline approved and recorded.
- [ ] Cloud/provider/region and external storage selected by an authorized owner.
- [ ] Production and staging secret stores populated and rotation owners assigned.
- [ ] Immutable release tag and artifact digest verified.
- [ ] Migration plan, backup age/checksum and restore evidence verified.
- [ ] TLS/DNS/WAF and network policy approved externally.
- [ ] Primary/Secondary/escalation channel filled with real contacts.
- [ ] Rollback owner and change window approved.
- [ ] Production deployment authorization recorded.

Until every item is checked by the responsible human, status is
`READY FOR PRODUCTION INFRASTRUCTURE DECISION`, not production-ready.
