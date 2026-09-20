# Phase 20 Local Production-Like Runbook

Use `D:\bid-platform-local-prod\.env` as a runtime-only file with generated
`POSTGRES_PASSWORD`, `SECRET_KEY` (at least 32 characters), and
`ADMIN_PASSWORD`. Never place it in the repository.

```powershell
$f = 'D:\bid-platform\deploy\local-prod\docker-compose.yml'
$e = 'D:\bid-platform-local-prod\.env'
docker compose -f $f -p bid-platform-local-prod --env-file $e up -d --build
docker compose -f $f -p bid-platform-local-prod ps
python scripts/ops/local_prod_acceptance.py
```

Back up without touching the running volume:

```powershell
New-Item -ItemType Directory -Force D:\bid-platform-backup\bid-platform-local-prod
docker compose -f $f -p bid-platform-local-prod exec -T postgres pg_dump -U bid -d bid > D:\bid-platform-backup\bid-platform-local-prod\latest.sql
Get-FileHash D:\bid-platform-backup\bid-platform-local-prod\latest.sql -Algorithm SHA256
```

Restore only into an isolated disposable PostgreSQL container and validate it
before any application cutover. Do not run `docker system prune`, remove unnamed
volumes, or use the restore file against the development or AI-Platform database.

```powershell
docker compose -f $f -p bid-platform-local-prod restart api web postgres
docker compose -f $f -p bid-platform-local-prod logs --tail 100 api postgres web
```

Rollback is an application image rollback to a previously verified local image;
database rollback is restore-to-isolated-target first. Production deployment,
cloud resources, DNS, production secrets, and customer data are outside this
runbook and require their separate authorization.
