# 生产化接入方向（TASK-027）

本项目当前为 FastAPI + SQLite（本地零安装即可运行，全部测试/业务不依赖生产基础设施）。
TASK-027 提供**生产化配置骨架与环境管理**，PostgreSQL / Redis / Worker / 云部署作为
可配置接入目标，不破坏现有架构。

## 环境管理（`backend/config/settings.py`）
- `APP_ENV`：dev / prod
- `DATABASE_URL`：默认 SQLite；生产切换 PostgreSQL，如
  `DATABASE_URL=postgresql://bid:bid@host:5432/bid`
- `REDIS_URL` / `WORKER_ENABLED`：Worker 接入方向
- `OBJECT_STORAGE_BUCKET`：对象存储接入方向
- `SECRET_KEY`：生产必须由环境注入（无默认密钥）
- `OBSERVABILITY_ENABLED`：可观测性开关

## 健康检查（`/api/health`）
DB 连通性 + 配置状态。

## Docker / Compose
- `Dockerfile`：后端镜像（默认 SQLite 运行）
- `docker-compose.yml`：后端 + 生产基础设施骨架（PostgreSQL/Redis/Worker 默认注释）

## CI/CD
- `.github/workflows/ci.yml`：每个提交执行 测试 → Strict → compile

## 备份 / 监控
- `backend/config/backup.py`：backup_snapshot（SQLite 拷贝；PostgreSQL 方向 pg_dump）
- `monitoring_metrics`：基础监控指标

## 生产化路线（后续）
1. SQLite → PostgreSQL（DATABASE_URL 切换 + Alembic 迁移）
2. Worker（Redis 队列）
3. Object Storage（文档/证据存储）
4. Reverse Proxy（TLS / 域名）
5. 云部署（Cloud Deployment）
