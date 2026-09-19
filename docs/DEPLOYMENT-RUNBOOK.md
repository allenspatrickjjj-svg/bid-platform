# 部署与运维手册（V1.0 Release）

> 适用版本：Phase 16（V1.0 Release Readiness）。覆盖从零到生产的部署、配置、健康、备份恢复、升级回滚与安全自检。
> 范围说明：本期**不含**云主机/CDN/TLS/反向代理（roadmap Phase 12 约定不在本期）；如需公网暴露，请在反向代理层终止 TLS。

---

## 1. 架构与端口

- 单镜像全栈：`Dockerfile` 多阶段构建，单端口 `8000` 同时托管 FastAPI（/api/*）与前端构建产物（/ 及静态资源）。
- 默认 SQLite（零外部依赖，数据卷持久化）；可切 PostgreSQL（环境变量注入）。
- 容器以固定非 root 身份运行（UID/GID 10001），`container_entrypoint.py` 负责兼容迁移旧卷所有权后降权。

---

## 2. 快速开始

### 2.1 本地开发（零安装）
```bash
cd backend
python -m uvicorn main:app --reload --port 18080
# 浏览器打开 http://localhost:18080
```
首次启动自动建表/迁移；演示账号（仅 `APP_ENV≠prod`）：`admin / manager / member`，口令均为 `123456`。

### 2.2 Docker 一键（SQLite，推荐）
```bash
docker compose up -d            # 构建并后台启动
# 访问 http://localhost:8000
```
数据持久化到卷 `appdata`（容器重建不丢）。`docker compose down` 不会删除卷。

### 2.3 生产（SQLite）
```bash
ADMIN_PASSWORD='强口令' SECRET_KEY='长随机串' \
  docker compose up -d --build
```
- `APP_ENV` 默认在 compose 中已设 `prod`：仅创建 `admin`，口令来自 `ADMIN_PASSWORD`；未注入则生成一次性随机口令并打印一次日志，且强制首登改密。
- **绝不创建 manager/member 演示账号**。

---

## 3. 环境变量清单

| 变量 | 必填(生产) | 说明 |
|---|---|---|
| `APP_ENV` | ✅ | `prod` / `dev`；prod 强制 `SECRET_KEY` 非空、仅建 admin |
| `SECRET_KEY` | ✅(prod) | 非空随机串；prod 缺失则启动校验失败 |
| `DATABASE_URL` | ⚪ | 默认 `sqlite:////data/bid_platform.db`；PG 时 `postgresql://user:pw@host:5432/db` |
| `ADMIN_PASSWORD` | ⚪(建议) | 生产 admin 初始口令；不注入则生成一次性随机 |
| `SESSION_TTL_HOURS` | ⚪ | 会话 TTL，默认 12；`0` 关闭（仅演示） |
| `CORS_ORIGINS` | ⚪ | 逗号分隔白名单；prod 留空则不放行任何跨域 |
| `LOGIN_FAIL_MAX` / `LOGIN_WINDOW_SECONDS` | ⚪ | 登录防爆破限流：同（IP+用户名）窗口内失败超限→429（默认 5 次/300 秒）。进程内存实现，**多进程/多副本部署时各进程独立计数**——如需集群级统一限流，应在反向代理层或 Redis 实现 |
| `BID_AUTO_MIGRATE` | ⚪ | `1` 启动自动 Alembic 迁移；`0` 关闭（手动 `alembic upgrade`） |
| `BID_SKIP_DEMO` | ⚪ | `1` 跳过飞轮示范数据 |
| `AI_PROVIDERS_FILE` / `AI_MODELS_FILE` / `AI_ROUTING_FILE` | ⚪ | 默认 `*.example.json`（仅 `env:` 引用，无明文） |
| `STARSEA_API_KEY` 等 | ⚪ | 经 Provider `api_key_ref: env:NAME` 取 OS 环境，仓库不落明文 |
| `REDIS_URL` / `WORKER_ENABLED` / `OBJECT_STORAGE_BUCKET` | ⚪ | 预留生产基础设施，默认关 |

完整字段见 `backend/.env.example` 与 `backend/config/__init__.py`。

---

## 4. 切换 PostgreSQL

```bash
docker compose --profile pg up -d --build
# 或显式注入：
POSTGRES_PASSWORD='强密码' \
DATABASE_URL='postgresql://bid:强密码@postgres:5432/bid' \
  docker compose --profile pg up -d --build
```
- 后端启动 `init_db()` 在全新 PG 上 `alembic upgrade head` 建全部业务表；CI `test-postgres` job 已实跑全链路。
- 详见 `docs/DB-MIGRATION-RUNBOOK.md`。

---

## 5. 健康检查

- 端点：`GET /api/health`（免鉴权），返回 `status` / `database` / `env` / `checks`。
- 容器：`Dockerfile` `HEALTHCHECK` 与 compose `healthcheck` 均轮询 `/api/health`（含 start_period/retries）。
- 冒烟：`docker run` 后 `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/api/health` 应返回 `200`。

---

## 6. 备份与恢复

> 模块：`backend/config/backup.py`。备份前建议暂停写入或接受一致性窗口（SQLite 单文件拷贝 / PG `pg_dump` 一致性快照）。

### 6.1 SQLite
```python
from config import backup
r = backup.backup_snapshot("/var/backups")      # 拷贝 bid_platform.db -> bid_platform_<时间戳>.db
r = backup.restore_snapshot("/var/backups/bid_platform_xxx.db")  # 拷回 DATABASE_URL 指向文件
```

### 6.2 PostgreSQL
```python
r = backup.backup_snapshot("/var/backups")        # 调用 pg_dump -> bid_platform_<时间戳>.sql
r = backup.restore_snapshot("/var/backups/bid_platform_xxx.sql")  # 调用 psql -f 导入
```
- `pg_dump` / `psql` 需在生产镜像或主机安装 PostgreSQL 客户端。
- 口令经环境变量 `PGPASSWORD` 传递，命令以列表形式传参（无 shell，避免注入）。
- 失败返回 `ok=False` 并附原因（客户端缺失 / 非零返回码）。

---

## 7. 升级与回滚（Alembic）

- 升级：`BID_AUTO_MIGRATE=1`（默认）启动时自动 `alembic upgrade head`；或手动 `cd backend && alembic upgrade head`。
- 回滚：`alembic downgrade -1` / `alembic downgrade base`（已在 SQLite 与 PG 双库验证可清空重建）。
- 切回 SQLite：取消 `DATABASE_URL` 即回零配置路径，旧 SQLite 库不被删除。
- 详细迁移状态机见 `docs/DB-MIGRATION-RUNBOOK.md`。

---

## 8. 生产安全自检清单

- [ ] `APP_ENV=prod` 且 `SECRET_KEY` 非空（否则启动失败）。
- [ ] `ADMIN_PASSWORD` 已注入强口令，或已记录一次性随机口令并首登改密。
- [ ] `CORS_ORIGINS` 仅含可信前端来源（prod 不留空放行）。
- [ ] 真实 Provider 密钥仅经 `env:` 引用注入 OS 环境，仓库无明文。
- [ ] 容器以非 root（UID 10001）运行，`/data` 卷持久化且归属 10001。
- [ ] `/api/health` 返回 200，compose/Docker HEALTHCHECK 正常。
- [ ] 已配置定期备份（SQLite 拷贝 / PG `pg_dump`）并验证可恢复。
- [ ] 登录防爆破限流生效（`LOGIN_FAIL_MAX`/`LOGIN_WINDOW_SECONDS`）；多副本部署时在反向代理层补充集群级限流。
- [ ] 如前后端分离部署，已在反向代理层启用 HTTPS/TLS。

---

## 9. 故障排查

| 现象 | 可能原因 | 处置 |
|---|---|---|
| 启动报 `SECRET_KEY` 校验失败 | prod 未设 SECRET_KEY | 注入非空 SECRET_KEY |
| `/api/health` 非 200 | DB 不可达 / 配置装配失败 | 查容器日志 `docker logs`；核对 DATABASE_URL |
| SQLite 只读/启动失败 | `/data` 卷归属非 10001 | 容器入口已自动 chown；检查挂载权限 |
| PG 连接失败 | 口令/网络/未就绪 | 核对 DATABASE_URL；确保 postgres 健康后再起后端 |
| 升级后表结构异常 | 跳过迁移 | `BID_AUTO_MIGRATE=1` 或手动 `alembic upgrade head` |
