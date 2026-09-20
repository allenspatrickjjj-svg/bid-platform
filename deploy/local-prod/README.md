# Local production-like deployment

This compose project is intentionally separate from the development compose project
and from `AI-Platform`. It owns only the `bid-platform-local-prod-*` volumes and
`bid-platform-local-prod-net` network. It is not a cloud or internet production
deployment.

Create a runtime-only env file outside this repository (for example
`D:\bid-platform-local-prod\.env`) containing strong generated values for
`POSTGRES_PASSWORD`, `SECRET_KEY`, and `ADMIN_PASSWORD`, then run:

```powershell
docker compose -f deploy/local-prod/docker-compose.yml -p bid-platform-local-prod --env-file D:\bid-platform-local-prod\.env up -d --build
```

The reverse proxy is available at `http://127.0.0.1:18080`. Never commit the env
file, database volume contents, or backup files.
