#!/usr/bin/env bash
# =============================================================================
# 统一回滚脚本（PC / NAS）
#
# 用法：
#   ./deploy/scripts/rollback.sh --target pc  --tag bid-platform:pre-upgrade-20261202-110936
#   ./deploy/scripts/rollback.sh --target nas --env /vol2/bid-platform-nas-lab/.env \
#                                --tag bidplab-app:pre-upgrade-20261202-XXXXXX --apply
#
# 原则：
#   * 默认 dry-run
#   * 只回滚镜像；数据库不自动 downgrade（打印人工命令）
#   * 回滚后必做健康检查；失败则如实报错，不掩盖
# =============================================================================
set -uo pipefail
# Git Bash on Windows 会把容器内 /tmp/... 转成 C:/... 路径，导致 docker exec 找不到文件。
# 该变量在 Linux（NAS）上无副作用，可安全统一设置。
export MSYS_NO_PATHCONV=1

TARGET=""; TAG=""; ENV_FILE=""; APPLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --env) ENV_FILE="$2"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { echo "ABORT: $*" >&2; exit 1; }

[[ -n "$TARGET" && -n "$TAG" ]] || die "必须指定 --target 与 --tag"
docker image inspect "$TAG" >/dev/null 2>&1 || die "回滚镜像不存在：$TAG"
TAG_ID=$(docker image inspect "$TAG" --format '{{.Id}}')

if [[ "$TARGET" == "pc" ]]; then
  ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
  ENVF="${ENV_FILE:-D:/bid-platform-local-prod/.env}"
  log "PC 回滚到 $TAG（$TAG_ID）"
  [[ "$APPLY" -eq 1 ]] || { echo "DRY RUN：将 docker tag $TAG bid-platform:local-prod && compose up -d --no-build --force-recreate api"; exit 0; }
  docker tag "$TAG" bid-platform:local-prod || die "打标签失败"
  docker compose -f "$ROOT/deploy/local-prod/docker-compose.yml" \
                 -f "$ROOT/deploy/local-prod/compose.noautomigrate.yml" \
                 -f "$ROOT/deploy/local-prod/compose.release.yml" \
                 -p bid-platform-local-prod --env-file "$ENVF" \
                 up -d --no-build --force-recreate api || die "重建容器失败"
  for i in $(seq 1 20); do
    c=$(curl -s -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:18080/api/health || true)
    [[ "$c" == "200" ]] && { log "回滚完成，health=200"; exit 0; }
    sleep 2
  done
  die "回滚后健康检查未通过，请检查容器日志"
fi

if [[ "$TARGET" == "nas" ]]; then
  [[ -n "$ENV_FILE" && -f "$ENV_FILE" ]] || die "NAS 必须提供 --env"
  PROJECT="${COMPOSE_PROJECT:-bid-platform-nas-lab}"
  COMPOSE_FILE="${COMPOSE_FILE:-$(dirname "$ENV_FILE")/docker-compose.yml}"
  PORT="${NAS_APP_PORT:-14003}"
  log "NAS 回滚到 $TAG（$TAG_ID）"
  [[ "$APPLY" -eq 1 ]] || { echo "DRY RUN：将 docker tag $TAG bidplab-app:local && compose up -d --no-build app"; exit 0; }
  docker tag "$TAG" bidplab-app:local || die "打标签失败"
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" -p "$PROJECT" up -d --no-build app || die "重建容器失败"
  for i in $(seq 1 30); do
    c=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:${PORT}/api/ready" || true)
    [[ "$c" == "200" ]] && { log "回滚完成，ready=200"; exit 0; }
    sleep 2
  done
  die "回滚后健康检查未通过"
fi

die "未知 target: $TARGET"
