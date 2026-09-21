# Phase 25 — External Task Dispatch Contract

Status: ACCEPTED / SEALED

`AITaskPackage` remains the authorized task content. `ExternalDispatch` and append-only
`ExternalExecutionAttempt` own lifecycle, claim lease, executor identity, retries and
submission digest. Repeating the same result for one attempt is idempotent; a different
payload conflicts. Claim never expands the package's tenant/task scope.

Acceptance baseline `a542133` passed test, test-postgres, frontend-test, browser-e2e and docker-build.
This proves the platform contract and simulated test path only; no real WorkBuddy executor was connected.
