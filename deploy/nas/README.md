# NAS 测试环境部署清单（未执行，需 NAS 侧授权）

> 当前仓库只在此目录提供编排与脚本。**本机进程没有 NAS 访问权限**，
> 所有 NAS 操作需由能登录 NAS 的执行方完成。

## 前置
- NAS 已装 Docker / Compose
- 准备目录（宿主机路径，示例仅示意，实际以 NAS 卷为准）：
  - `${NAS_PG_DATA}`：PostgreSQL 数据卷
  - `${NAS_ARTIFACT_ROOT}`：上传文件与成果包持久目录
  - `${NAS_BACKUP_DIR}`：数据库与文件备份目录

## 首次部署
1. 复制 `deploy/nas/docker-compose.yml` 与 `.env.example` 到 NAS 部署目录
2. 填写 `.env`（数据库口令、SECRET_KEY、ADMIN_PASSWORD、镜像 tag、路径）
3. 导入镜像（二选一）
   - `docker load -i bid-platform-<commit>.tar`
   - 或 `docker pull <registry>/bid-platform:<commit>`
4. 启动：`docker compose -p bid-platform-nas up -d`
5. 迁移（**显式执行**，不让容器自动迁移）：
   `docker exec bid-platform-nas-api-1 sh -lc 'cd /app && alembic upgrade head'`
6. 健康检查：`curl http://<NAS_IP>:<NAS_WEB_PORT>/api/health`
7. 版本核对：`curl -H "Authorization: Bearer $TOKEN" http://<NAS_IP>:<NAS_WEB_PORT>/api/platform/info`

## 升级
1. 备份：`./backup.sh`（pg_dump + 文件目录 tar）
2. 记录当前镜像 ID 与 alembic 版本
3. 导入新镜像 → `docker tag` 为 `BID_IMAGE`
4. `docker compose up -d --no-build api web`
5. 健康检查 + `/api/platform/info` 核对 commit 与 db_revision
6. 失败回滚：`docker tag <旧镜像ID> $BID_IMAGE && docker compose up -d --no-build`

## 回滚
- 镜像：保留上一版 tag（`bid-platform:<prev-commit>`）
- 数据库：`alembic downgrade <prev_revision>`（先确认该版本 downgrade 可逆）
- 数据：从备份 SQL 恢复

## 隔离要求
- NAS 与 PC 使用**独立** PostgreSQL 与文件目录，不做双向同步
- 迁移前必须备份，且不得在未授权情况下改动生产数据
