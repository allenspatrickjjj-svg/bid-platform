# Incident Response and Escalation Template

## Ownership (must be filled; never invent contacts)

- Primary on-call: `USER ACTION REQUIRED`
- Secondary on-call: `USER ACTION REQUIRED`
- Escalation channel: `USER ACTION REQUIRED`
- Service owner: `USER ACTION REQUIRED`

## Incident record

- Incident ID / severity:
- Start time / detection source:
- Affected environment:
- Suspected release SHA / migration head:
- Customer impact summary (no sensitive payloads):
- Current RPO observation / last verified backup:
- Current RTO clock:

## Response

1. Declare severity and page Primary; escalate to Secondary if unacknowledged.
2. Protect evidence and stop unsafe writes when data integrity is uncertain.
3. Check `/api/live`, `/api/ready`, database health, structured logs and alerts.
4. Choose rollback or restore only under the approved change window.
5. Record decisions, timestamps, checksums and human approvals.
6. Close with impact, measured RPO/RTO, root cause and corrective actions.
