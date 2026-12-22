# 投标作战管控大数据一张图平台 —— 单镜像全栈部署（前端 + 后端 API）
#
# 多阶段构建：
#   Stage 1 (node)  : 构建 React 前端，产出 /build/dist
#   Stage 2 (python): FastAPI 运行时，单端口同时托管 API 与前端静态产物
# 默认 DATABASE_URL 指向 SQLite（本地零安装，数据卷持久化）；
# 生产接入 PostgreSQL 时通过环境变量 DATABASE_URL 注入（见 docker-compose pg profile）。

# ---------- Stage 1: 构建前端 ----------
FROM node:22-slim AS frontend
WORKDIR /build
# 先拷依赖清单以利用 Docker 层缓存（package-lock 保证可复现安装）
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
# 拷源码并构建（vite 输出 dist/；宿主 node_modules / dist 由 .dockerignore 排除，
# 镜像内的 node_modules 由上面的 npm ci 干净生成）
COPY frontend/ ./
RUN npm run build

# ---------- Stage 2: 后端运行时 ----------
FROM python:3.13-slim

WORKDIR /app

# 镜像内默认 SQLite 必须落在持久化且可写的 /data；外部注入 PostgreSQL URL 时会覆盖。
# 这也使裸 `docker run` 与 docker-compose 的默认存储语义一致。
ENV DATABASE_URL=sqlite:////data/bid_platform.db

# 固定运行身份。入口脚本会以 root 兼容迁移既有 /data 命名卷的所有权，
# 随后在启动 uvicorn 前永久降权到该 UID/GID；应用进程本身不以 root 运行。
RUN groupadd --system --gid 10001 bid-platform \
    && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent \
       --shell /usr/sbin/nologin bid-platform \
    && mkdir -p /data \
    && chown 10001:10001 /data

# PostgreSQL 客户端（pg_dump / psql）：config.backup 的备份与恢复依赖它们。
# 缺失时 backup_snapshot() 只能返回 ok=False（「pg_dump 未安装」），
# 生产备份能力形同虚设 —— 故随镜像安装，保证备份/恢复可在容器内自足完成。
#
# 版本对齐（关键）：pg_dump 17 生成的文件含 `SET transaction_timeout`，
# 导入到 PG 16 服务端会报 unrecognized configuration parameter 而**完全无法恢复**。
# 而反向兼容（16 客户端 → 16 服务端、17 客户端 → 16 服务端）并不成立，
# 因此这里锁定与运行中服务端一致的 16 客户端：
# 备份文件必须能被同一大版本服务端导入，否则「备份成功」是假的安全感。
# 若后续把 postgres 镜像升级到 17，此处必须同步改为 postgresql-client-17。
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

# AI Provider / Model / Routing 配置（packages/config）
# 必须随镜像分发：config_loader 需要 packages/config，缺失会导致 Provider/Model 装配失败。
# 容器内可用 BID_CONFIG_DIR 覆盖；packages/config 仅含 api_key_ref:env:... 引用，无明文密钥。
COPY packages/ /app/packages/

# 后端依赖：镜像安装精确锁文件以保证可复现（requirements.lock 传递锁定）；
# requirements.txt 是声明的版本区间源，一并拷入便于溯源。
# CI 的 test job 仍安装 requirements.txt 以持续验证前向兼容。
COPY backend/requirements.txt backend/requirements.lock /app/
RUN pip install --no-cache-dir -r /app/requirements.lock

# 后端源码
COPY backend/ /app/

# 前端构建产物：main.py 位于 /app/main.py，其 FRONTEND_DIST 解析为 /frontend/dist，
# 单端口（8000）同时提供 API（/api/*）与 SPA 前端（/ 及静态资源）。
COPY --from=frontend /build/dist /frontend/dist

# 镜像来源元数据（NEXT-05 统一版本/镜像口径）：
# 构建时注入，写入 OCI labels，使「源码 commit → 镜像 digest → 实例 → DB revision」可追溯。
# 均带默认值 unknown，保证裸 `docker build` 仍可用；不要用 VERSION 文件 / OpenAPI version
# 反推部署版本（二者锁定在已封印的产品基线 1.4.0）。
ARG BID_BUILD_VERSION=unknown
ARG BID_BUILD_COMMIT=unknown
ARG BID_BUILD_CREATED=unknown
LABEL org.opencontainers.image.title="bid-platform" \
      org.opencontainers.image.version="${BID_BUILD_VERSION}" \
      org.opencontainers.image.revision="${BID_BUILD_COMMIT}" \
      org.opencontainers.image.created="${BID_BUILD_CREATED}"

EXPOSE 8000

# 健康检查（DB 连通性 + 应用装配）
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ready')" || exit 1

ENTRYPOINT ["python", "/app/container_entrypoint.py"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
