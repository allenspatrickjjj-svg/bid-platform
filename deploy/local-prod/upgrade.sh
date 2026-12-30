#!/usr/bin/env bash
# local-prod 升级脚本：备份 → 迁移 → 换镜像 → 健康检查 → 失败自动回滚
#
# 用法：
#   ./upgrade.sh --image bid-platform:rel-1130              # 只打印计划（dry-run）
#   ./upgrade.sh --image bid-platform:rel-1130 --apply      # 真正执行
#   ./upgrade.sh --image ... --apply --no-migrate           # 只换镜像不改库
#
# 设计要点：
#   * 默认 dry-run，绝不静默改生产
#   * 迁移用「一次性容器 + 新镜像」执行，不依赖运行中的旧容器
#   * BID_AUTO_MIGRATE=0 由 compose.release.yml 固定，容器启动不会自动迁移
#   * 任一步失败 → 换回旧镜像并重建容器；数据库升级需人工 downgrade（脚本会打印命令）
set -euo pipefail

COMPOSE_DIR="${COMPOSE_DIR:-deploy/local-prod}"
COMPOSE_FILES=(-f "${COMPOSE_DIR}/docker-compose.yml" -f "${COMPOSE_DIR}/compose.noautomigrate.yml" -f "${COMPOSE_DIR}/compose.release.yml")
PROJECT="${COMPOSE_PROJECT:-bid-platform-local-prod}"
ENV_FILE="${ENV_FILE:-D:/bid-platform-local-prod/.env}"
API_CONTAINER="${API_CONTAINER:-bid-platform-local-prod-api-1}"
PG_CONTAINER="${PG_CONTAINER:-bid-platform-local-prod-postgres-1}"
WEB_PORT="${WEB_PORT:-18080}"
HEALTH_URL="http://127.0.0.1:${WEB_PORT}/api/health"
PG_USER="${PG_USER:-bid}"
PG_DB="${PG_DB:-bid}"
BACKUP_DIR="${BACKUP_DIR:-./.tmp/pre-upgrade}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-180}"

IMAGE=""
APPLY=0
DO_MIGRATE=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image) IMAGE="$2"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    --no-migrate) DO_MIGRATE=0; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

log()  { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die()  { echo "ABORT: $*" >&2; exit 1; }
compose() { docker compose "${COMPOSE_FILES[@]}" -p "$PROJECT" --env-file "$ENV_FILE" "$@"; }

[[ -n "$IMAGE" ]] || die "必须指定 --image <镜像名>"
docker image inspect "$IMAGE" >/dev/null 2>&1 || die "镜像不存在：$IMAGE"

CAND_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
CUR_ID=$(docker inspect "$API_CONTAINER" --format '{{.Image}}' 2>/dev/null || echo "none")
[[ "$CAND_ID" == "$CUR_ID" ]] && die "候选镜像与当前运行镜像相同，无需升级"

# 迁移网络：compose 自建网络，名字以项目名为前缀
NET=$(docker network ls --format '{{.Name}}' | grep -m1 "^${PROJECT}" || true)
[[ -n "$NET" ]] || die "找不到 compose 网络（${PROJECT}*），请先确认栈已启动"

PG_PW=$(grep -E '^POSTGRES_PASSWORD=' "$ENV_FILE" | cut -d= -f2-) || true
[[ -n "$PG_PW" ]] || die "无法从 $ENV_FILE 读取 POSTGRES_PASSWORD"

STAMP=$(date +%Y%m%d-%H%M%S)
PREV_TAG="bid-platform:pre-upgrade-$STAMP"
DUMP="$BACKUP_DIR/bid-$STAMP.sql"

log "候选镜像 ${CAND_ID:7:12} / 当前 ${CUR_ID:7:12}"
log "网络 $NET · 项目 $PROJECT · 健康检查 $HEALTH_URL"

if [[ "$APPLY" -ne 1 ]]; then
  cat <<EOF

--- DRY RUN（未做任何变更）---
将要执行：
  1) pg_dump → $DUMP（并校验大小与 sha256）
  2) 迁移：docker run --rm --network $NET -e DATABASE_URL=... $IMAGE alembic upgrade head
     （--no-migrate 可跳过；当前是否执行：$([[ $DO_MIGRATE -eq 1 ]] && echo 是 || echo 否)）
  3) docker tag $IMAGE bid-platform:local-prod
  4) compose up -d --no-build --force-recreate api
  5) 轮询 $HEALTH_URL（最多 ${HEALTH_TIMEOUT}s）
  6) 失败自动回滚到 $PREV_TAG
EOF
  exit 0
fi

# ---------- 1. 备份 ----------
mkdir -p "$BACKUP_DIR"
log "1/5 备份数据库 → $DUMP"
docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" -d "$PG_DB" --no-owner --no-privileges > "$DUMP"
[[ -s "$DUMP" ]] || die "备份文件为空，终止升级"
DUMP_SHA=$(sha256sum "$DUMP" | cut -d' ' -f1)
log "备份 $(stat -c %s "$DUMP") 字节 sha256=${DUMP_SHA:0:16}…"

PREV_REV=$(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -t -c "select version_num from alembic_version;" | tr -d ' \n')
log "当前数据库版本：$PREV_REV"
docker tag "$CUR_ID" "$PREV_TAG"
log "回滚镜像标签：$PREV_TAG"

rollback() {
  echo "!! 升级失败，回滚镜像到 $PREV_TAG" >&2
  docker tag "$PREV_TAG" bid-platform:local-prod
  compose up -d --no-build --force-recreate api >/dev/null 2>&1 || true
  cat >&2 <<EOF
回滚动作已执行（镜像已还原）。
注意：数据库若已完成迁移（当前 $PREV_REV → 更高版本），需人工决定是否降级：
  docker exec $API_CONTAINER sh -lc 'cd /app && alembic downgrade $PREV_REV'
备份文件：$DUMP（sha256=$DUMP_SHA）
EOF
  exit 1
}

# ---------- 2. 迁移 ----------
if [[ "$DO_MIGRATE" -eq 1 ]]; then
  log "2/5 执行数据库迁移（用候选镜像，一次性容器）"
  if ! docker run --rm --network "$NET" \
        -e DATABASE_URL="postgresql://${PG_USER}:${PG_PW}@postgres:5432/${PG_DB}" \
        "$IMAGE" sh -lc 'cd /app && alembic upgrade head'; then
    rollback
  fi
  NEW_REV=$(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -t -c "select version_num from alembic_version;" | tr -d ' \n')
  log "迁移完成：$PREV_REV → $NEW_REV"
else
  log "2/5 跳过迁移（--no-migrate）"
  NEW_REV="$PREV_REV"
fi

# ---------- 3. 换镜像 ----------
log "3/5 切换镜像并重建 api"
docker tag "$IMAGE" bid-platform:local-prod
compose up -d --no-build --force-recreate api || rollback

# ---------- 4. 健康检查 ----------
log "4/5 健康检查（最多 ${HEALTH_TIMEOUT}s）"
ok=0
tries=$(( HEALTH_TIMEOUT / 3 ))
for i in $(seq 1 "$tries"); do
  # 容器自身健康状态优先（不依赖 nginx 上游缓存），再用 HTTP 兜底
  cst=$(docker inspect "$API_CONTAINER" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || echo missing)
  code=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$HEALTH_URL" 2>/dev/null || true)
  log "  第 $i/$tries 次：container=$cst http=${code:-000}"
  if [[ "$cst" == "healthy" ]] || [[ "$code" == "200" ]]; then ok=1; break; fi
  sleep 3
done
[[ "$ok" -eq 1 ]] || rollback

# ---------- 5. 版本核对 ----------
log "5/5 核对运行版本"
RUN_ID=$(docker inspect "$API_CONTAINER" --format '{{.Image}}')
[[ "$RUN_ID" == "$CAND_ID" ]] || rollback
# 版本信息需要登录令牌；未提供 BID_TOKEN 时跳过，避免打印 401 噪音
if [[ -n "${BID_TOKEN:-}" ]] && command -v curl >/dev/null; then
  INFO=$(curl -s "${BASE_URL:-http://127.0.0.1:${WEB_PORT}}/api/platform/info" \
          -H "Authorization: Bearer ${BID_TOKEN}" 2>/dev/null || true)
  [[ -n "$INFO" ]] && echo "  $INFO"
fi

cat <<EOF

升级完成
  镜像：$CAND_ID
  数据库：$PREV_REV → $NEW_REV
  备份：$DUMP（sha256=${DUMP_SHA}）
  回滚：docker tag $PREV_TAG bid-platform:local-prod && compose up -d --no-build --force-recreate api
EOF
