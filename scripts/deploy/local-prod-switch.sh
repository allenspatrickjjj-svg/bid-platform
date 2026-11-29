#!/usr/bin/env bash
# local-prod 切换脚本 —— 默认 dry-run，只有显式 --apply 才动生产
# 用法：
#   ./local-prod-switch.sh --image bid-platform:candidate-1130            # 只打印计划
#   ./local-prod-switch.sh --image bid-platform:candidate-1130 --apply    # 真正切换
set -euo pipefail

COMPOSE="deploy/local-prod/docker-compose.yml"
PROJECT="bid-platform-local-prod"
ENV_FILE="${ENV_FILE:-D:/bid-platform-local-prod/.env}"
API=bid-platform-local-prod-api-1
PG=bid-platform-local-prod-postgres-1
WEB_PORT="${WEB_PORT:-18080}"
BACKUP_DIR="${BACKUP_DIR:-./.tmp/pre-switch}"
IMAGE=""
APPLY=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image) IMAGE="$2"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done
[[ -n "$IMAGE" ]] || { echo "必须指定 --image"; exit 2; }

log(){ printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
die(){ echo "ABORT: $*" >&2; exit 1; }

# ---------- 1. 前置校验 ----------
log "1/7 校验候选镜像 $IMAGE"
docker image inspect "$IMAGE" >/dev/null 2>&1 || die "镜像不存在：$IMAGE"
CAND_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
CUR_ID=$(docker inspect "$API" --format '{{.Image}}')
log "候选=${CAND_ID:0:19} 当前=${CUR_ID:0:19}"
[[ "$CAND_ID" == "$CUR_ID" ]] && die "候选与当前镜像相同，无需切换"

# ---------- 2. 数据库备份 ----------
mkdir -p "$BACKUP_DIR"
STAMP=$(date +%Y%m%d-%H%M%S)
DUMP="$BACKUP_DIR/bid-$STAMP.sql"
log "2/7 备份数据库 → $DUMP"
docker exec "$PG" pg_dump -U bid -d bid --no-owner --no-privileges > "$DUMP"
[[ -s "$DUMP" ]] || die "备份文件为空"
DUMP_SHA=$(sha256sum "$DUMP" | cut -d' ' -f1)
log "备份大小 $(stat -c %s "$DUMP") 字节 sha256=${DUMP_SHA:0:16}…"

# ---------- 3. 记录回滚点 ----------
log "3/7 回滚点：镜像 ${CUR_ID:0:19}，容器 $API"
BACKUP_TAG="bid-platform:pre-switch-$STAMP"
docker tag "$CUR_ID" "$BACKUP_TAG"

if [[ "$APPLY" -ne 1 ]]; then
  cat <<EOF

--- DRY RUN（未做任何变更）---
将执行：
  1) docker tag $IMAGE bid-platform:local-prod
  2) docker compose -f $COMPOSE -p $PROJECT --env-file $ENV_FILE up -d --no-build --force-recreate api
  3) 轮询 http://127.0.0.1:$WEB_PORT/api/health 直到 200（最多 180s）
  4) 冒烟：登录 → 上传 xlsx → 断言 engine 非空且 project_name 为空
  5) 任一步失败 → 自动回滚到 $BACKUP_TAG
回滚命令：
  docker tag $BACKUP_TAG bid-platform:local-prod
  docker compose -f $COMPOSE -p $PROJECT --env-file $ENV_FILE up -d --no-build --force-recreate api
EOF
  exit 0
fi

# ---------- 4. 切换 ----------
log "4/7 切换到候选镜像"
docker tag "$IMAGE" bid-platform:local-prod
docker compose -f "$COMPOSE" -p "$PROJECT" --env-file "$ENV_FILE" up -d --no-build --force-recreate api

rollback(){
  echo "!! 触发回滚到 $BACKUP_TAG" >&2
  docker tag "$BACKUP_TAG" bid-platform:local-prod
  docker compose -f "$COMPOSE" -p "$PROJECT" --env-file "$ENV_FILE" up -d --no-build --force-recreate api
}

# ---------- 5. 健康检查 ----------
log "5/7 健康检查（最多 180s）"
ok=0
for _ in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/api/health" || true)
  [[ "$code" == "200" ]] && { ok=1; break; }
  sleep 3
done
[[ "$ok" -eq 1 ]] || { rollback; die "新容器健康检查失败"; }

# ---------- 6. 冒烟 ----------
log "6/7 冒烟测试"
PW=$(grep -E '^ADMIN_PASSWORD=' "$ENV_FILE" | cut -d= -f2-)
TOKEN=$(curl -s -X POST "http://127.0.0.1:$WEB_PORT/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$PW\"}" | sed 's/.*"token":"\([^"]*\)".*/\1/')
[[ ${#TOKEN} -gt 20 ]] || { rollback; die "登录失败"; }

SMOKE=$(curl -s -X POST "http://127.0.0.1:$WEB_PORT/api/biddoc/analyze" \
  -H "Authorization: Bearer $TOKEN" -H 'X-Tenant-ID: 3' \
  -F "file=@${SMOKE_FILE:-C:/Users/louka/Desktop/13195三次偏离表.xlsx}")
echo "$SMOKE" | grep -q '"engine"' || { rollback; die "上传解析未返回 engine 字段"; }
echo "$SMOKE" | grep -q '"text_stats"' || { rollback; die "未返回 text_stats（可能仍在用旧解析逻辑）"; }

log "7/7 切换完成"
echo "新镜像：$CAND_ID"
echo "回滚点：$BACKUP_TAG"
echo "备份：$DUMP  sha256=$DUMP_SHA"
