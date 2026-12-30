#!/usr/bin/env bash
# =============================================================================
# 统一发布脚本（PC 与 NAS 共用核心逻辑，差异全部来自环境配置文件）
#
# 用法：
#   ./deploy/scripts/promote.sh --target pc  --image bid-platform:rel-x            # dry-run
#   ./deploy/scripts/promote.sh --target pc  --image bid-platform:rel-x --apply
#   ./deploy/scripts/promote.sh --target nas --image bid-platform:rel-x --env /vol2/bid-platform-nas-lab/.env --apply
#
# 设计：
#   * 默认 dry-run，绝不静默改生产
#   * 迁移用「候选镜像 + 一次性容器」执行，目标 revision 显式指定（默认 144025）
#   * 失败只回滚镜像，不自动降级数据库
#   * PC 目标直接委托既有 deploy/local-prod/upgrade.sh（已验收路径，不重写）
# =============================================================================
set -uo pipefail
# Git Bash on Windows 会把容器内 /tmp/... 转成 C:/... 路径，导致 docker exec 找不到文件。
# 该变量在 Linux（NAS）上无副作用，可安全统一设置。
export MSYS_NO_PATHCONV=1

TARGET=""
IMAGE=""
ENV_FILE=""
APPLY=0
DO_MIGRATE=1
TARGET_REV="${TARGET_REV:-144025}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    --env) ENV_FILE="$2"; shift 2 ;;
    --target-rev) TARGET_REV="$2"; shift 2 ;;
    --no-migrate) DO_MIGRATE=0; shift ;;
    --apply) APPLY=1; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { echo "ABORT: $*" >&2; exit 1; }

[[ -n "$TARGET" && -n "$IMAGE" ]] || die "必须指定 --target 与 --image"

# ---------------------------------------------------------------------------
# PC：委托既有已验收脚本（不复制逻辑，避免两条路径漂移）
# ---------------------------------------------------------------------------
if [[ "$TARGET" == "pc" ]]; then
  ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
  ARGS=(--image "$IMAGE")
  [[ "$DO_MIGRATE" -eq 0 ]] && ARGS+=(--no-migrate)
  [[ "$APPLY" -eq 1 ]] && ARGS+=(--apply)
  log "委托 deploy/local-prod/upgrade.sh ${ARGS[*]}"
  exec bash "$ROOT/deploy/local-prod/upgrade.sh" "${ARGS[@]}"
fi

# ---------------------------------------------------------------------------
# NAS：本机执行（不允许从 PC 远程操作）
# ---------------------------------------------------------------------------
[[ "$TARGET" == "nas" ]] || die "未知 target: $TARGET（仅支持 pc|nas）"
[[ -n "$ENV_FILE" && -f "$ENV_FILE" ]] || die "NAS 必须提供 --env <NAS .env 路径>"

PROJECT="${COMPOSE_PROJECT:-bid-platform-nas-lab}"
COMPOSE_FILE="${COMPOSE_FILE:-$(dirname "$ENV_FILE")/docker-compose.yml}"
APP_CONTAINER="${APP_CONTAINER:-bidplab-app}"
PG_CONTAINER="${PG_CONTAINER:-bidplab-postgres}"
PORT="${NAS_APP_PORT:-14003}"
BACKUP_DIR="${NAS_BACKUP_DIR:-/vol1/bidplab-backups}"

[[ -f "$COMPOSE_FILE" ]] || die "找不到编排文件：$COMPOSE_FILE（应由部署包提供）"

getenv() { grep -E "^$1=" "$ENV_FILE" | head -1 | cut -d= -f2-; }
PG_USER=$(getenv POSTGRES_USER); PG_USER=${PG_USER:-bid}
PG_DB=$(getenv POSTGRES_DB);     PG_DB=${PG_DB:-bidplab_db}
PG_PW=$(getenv POSTGRES_PASSWORD)
[[ -n "$PG_PW" ]] || die "无法从 $ENV_FILE 读取 POSTGRES_PASSWORD"

compose() { docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" -p "$PROJECT" "$@"; }
CAND_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}' 2>/dev/null) || die "镜像不存在：$IMAGE"
CUR_ID=$(docker inspect "$APP_CONTAINER" --format '{{.Image}}' 2>/dev/null || echo none)
STAMP=$(date +%Y%m%d-%H%M%S)
PREV_TAG="bidplab-app:pre-upgrade-$STAMP"

log "目标 NAS · 候选 ${CAND_ID:7:12} · 当前 ${CUR_ID:7:12} · 迁移=$([[ $DO_MIGRATE -eq 1 ]] && echo "是($TARGET_REV)" || echo 否)"

if [[ "$APPLY" -ne 1 ]]; then
  cat <<EOF

--- DRY RUN（未做任何变更）---
  1) 备份：/opt/bidplab-backup/bin/backup.sh --kind=manual（若存在）
  2) 迁移：$([[ $DO_MIGRATE -eq 1 ]] && echo "docker run --rm --network ${PROJECT}-net ${IMAGE} alembic upgrade ${TARGET_REV}" || echo "跳过（--no-migrate）")
  3) docker tag ${IMAGE} bidplab-app:local
  4) compose up -d --no-build app
  5) 健康轮询 http://127.0.0.1:${PORT}/api/ready
  6) 失败回滚到 ${PREV_TAG}
EOF
  exit 0
fi

# ---------- 1. 备份 ----------
if [[ -x /opt/bidplab-backup/bin/backup.sh ]]; then
  log "1/5 调用既有备份套件"
  /opt/bidplab-backup/bin/backup.sh --kind=manual || die "备份失败，终止"
  /opt/bidplab-backup/bin/status.sh 2>/dev/null | head -5 || true
else
  log "1/5 未发现备份套件，改用内联 pg_dump"
  mkdir -p "$BACKUP_DIR"
  docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" -d "$PG_DB" --no-owner --no-privileges \
    > "$BACKUP_DIR/manual-$STAMP.sql" || die "pg_dump 失败"
  [[ -s "$BACKUP_DIR/manual-$STAMP.sql" ]] || die "备份为空"
fi

PREV_REV=$(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -tAc "select version_num from alembic_version" | tr -d ' \r\n')
log "当前数据库版本：$PREV_REV"
docker tag "$CUR_ID" "$PREV_TAG" || die "回滚标签创建失败"
log "回滚标签：$PREV_TAG"

rollback() {
  echo "!! 升级失败，回滚镜像到 $PREV_TAG" >&2
  docker tag "$PREV_TAG" bidplab-app:local
  compose up -d --no-build app >/dev/null 2>&1 || true
  cat >&2 <<EOF
镜像已回滚。数据库若已迁移（$PREV_REV → 更高），需人工决定是否降级：
  docker run --rm --network ${PROJECT}-net -e DATABASE_URL=... ${IMAGE} sh -lc 'cd /app && alembic downgrade $PREV_REV'
EOF
  exit 1
}

# ---------- 2. 迁移 ----------
if [[ "$DO_MIGRATE" -eq 1 ]]; then
  log "2/5 迁移 → $TARGET_REV（候选镜像一次性容器）"
  if ! docker run --rm --network "${PROJECT}-net" \
        -e DATABASE_URL="postgresql://${PG_USER}:${PG_PW}@postgres:5432/${PG_DB}" \
        "$IMAGE" sh -lc "cd /app && alembic upgrade ${TARGET_REV}"; then
    rollback
  fi
  NEW_REV=$(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -tAc "select version_num from alembic_version" | tr -d ' \r\n')
  log "迁移完成：$PREV_REV → $NEW_REV"
  [[ "$NEW_REV" == "$TARGET_REV" ]] || { echo "目标版本不符（期望 $TARGET_REV 实得 $NEW_REV）" >&2; rollback; }
else
  log "2/5 跳过迁移（--no-migrate）"
fi

# ---------- 3. 换镜像 ----------
log "3/5 切换镜像并重建 app"
docker tag "$IMAGE" bidplab-app:local || rollback
compose up -d --no-build app || rollback

# ---------- 4. 健康检查 ----------
log "4/5 健康检查（最多 180s）"
ok=0
for i in $(seq 1 60); do
  cst=$(docker inspect "$APP_CONTAINER" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || echo missing)
  code=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:${PORT}/api/ready" 2>/dev/null || true)
  log "  第 $i/60 次：container=$cst http=${code:-000}"
  if [[ "$cst" == "healthy" ]] || [[ "$code" == "200" ]]; then ok=1; break; fi
  sleep 3
done
[[ "$ok" -eq 1 ]] || rollback

# ---------- 5. 版本核对 ----------
log "5/5 核对运行镜像与版本"
RUN_ID=$(docker inspect "$APP_CONTAINER" --format '{{.Image}}')
[[ "$RUN_ID" == "$CAND_ID" ]] || rollback
docker exec "$APP_CONTAINER" sh -lc 'echo "version=$BID_BUILD_VERSION commit=$BID_BUILD_COMMIT"' 2>/dev/null || true

cat <<EOF

升级完成
  镜像：$CAND_ID
  数据库：$PREV_REV → $(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -tAc "select version_num from alembic_version" | tr -d ' \r\n')
  回滚：docker tag $PREV_TAG bidplab-app:local && docker compose -p $PROJECT up -d --no-build app
EOF
