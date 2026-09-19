# 投标作战管控大数据一张图平台（V1.0）

企业级投标全过程智能作战与数据资产平台 · AI「企业投标智能中枢」。

FastAPI + SQLAlchemy（后端）／ Vite + React 18（前端）／ SQLite（默认，零依赖）或 PostgreSQL（生产可切换）。单镜像全栈部署，单端口同时托管 API 与前端。

---

## 快速开始

```bash
# 开发（零安装）
cd backend && python -m uvicorn main:app --reload --port 18080

# Docker 一键（SQLite，数据持久化到卷）
docker compose up -d
# 访问 http://localhost:8000

# 生产（SQLite）
ADMIN_PASSWORD='强口令' SECRET_KEY='长随机串' docker compose up -d --build
```

> 演示账号仅存在于 `APP_ENV≠prod`：`admin` / `manager` / `member`，口令均为 `123456`。
> 生产环境（`APP_ENV=prod`）只创建 `admin`，口令来自 `ADMIN_PASSWORD` 或一次性随机口令，且强制首登改密。

---

## 文档索引

| 主题 | 文档 |
|---|---|
| 部署与运维（推荐首读） | [docs/DEPLOYMENT-RUNBOOK.md](docs/DEPLOYMENT-RUNBOOK.md) |
| 数据库迁移运维 | [docs/DB-MIGRATION-RUNBOOK.md](docs/DB-MIGRATION-RUNBOOK.md) |
| V1.0 发布就绪盘点（16.1） | [docs/v1-release-readiness.md](docs/v1-release-readiness.md) |
| 版本发布 | [docs/RELEASE-RUNBOOK.md](docs/RELEASE-RUNBOOK.md) |
| 变更记录 | [CHANGELOG.md](CHANGELOG.md) |
| 演进路线图 | [docs/roadmap.md](docs/roadmap.md) |
| 架构总览 | [docs/architecture.md](docs/architecture.md) |
| AI 架构 | [docs/ai-architecture.md](docs/ai-architecture.md) |
| 开发指南 | [docs/development.md](docs/development.md) |
| 当前进展 | [docs/current-status.md](docs/current-status.md) |

---

## 工程纪律（摘要）

- **真实验证优先**：本地绿 ≠ 最终绿；以 CI 真实 runner 为门禁。
- **密钥治理**：Provider/Model 配置只存 `api_key_ref: env:NAME`，仓库不落明文。
- **安全门禁**：认证 pbkdf2 + 会话 TTL；RBAC；身份桥全 fail-closed；容器非 root；prod 强制 `SECRET_KEY`。
- **迁移状态机**：`init_db()` 自动 Alembic 升级，旧库 stamp 不丢数据。

---

## CI

每次 push/PR 执行五道门禁（GitHub Actions）：`test` · `test-postgres` · `frontend-test` · `browser-e2e`（阻塞）· `docker-build`。全部 success 方可合并。
