# TASK-027 — Production / SaaS Docker 骨架
# 后端 FastAPI 服务镜像。
# 说明：默认 DATABASE_URL 指向 SQLite（本地零安装运行）；
# 生产接入 PostgreSQL 时通过环境变量 DATABASE_URL 注入。
FROM python:3.13-slim

WORKDIR /app

# AI Provider / Model / Routing 配置（packages/config）
# 【V1.0-18】必须随镜像分发：backend/ai/config_loader.py 需要 packages/config，
# 缺失会导致 AI Provider/Model 装配失败。容器内可用 BID_CONFIG_DIR 覆盖。
COPY packages/ /app/packages/

# 后端依赖
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 后端源码
COPY backend/ /app/

EXPOSE 8000

# 健康检查（DB 连通性）
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
