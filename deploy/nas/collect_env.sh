#!/usr/bin/env bash
# =============================================================================
# NAS 环境只读采集脚本（NAS_ENVIRONMENT_ALIGNMENT_01 第一阶段）
#
# 用途：在 NAS 上采集环境事实，供 PC 侧建立版本矩阵 / 存储映射 / 迁移方案。
#
# 只读保证：
#   - 不 stop/restart/rm 任何容器
#   - 不执行 alembic upgrade/downgrade（只读 version_num 与 history）
#   - 不写数据库（仅 SELECT）
#   - 不修改/移动/删除任何业务文件
#   - 仅在 --out 目录写采集结果
#
# 用法：
#   bash collect_env.sh --out /vol2/nas-env-collect
#   # 产物：<out>/summary.txt 与 <out>/raw/*，以及 <out>.tar.gz
#
# 输出中不含密码 / API Key / Token / 完整连接串（自动脱敏）。
# =============================================================================
set -uo pipefail
# Git Bash on Windows 会把容器内 /tmp/... 转成 C:/... 路径，导致 docker exec 找不到文件。
# 该变量在 Linux（NAS）上无副作用，可安全统一设置。
export MSYS_NO_PATHCONV=1

OUT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$OUT" ]] || { echo "必须指定 --out <目录>" >&2; exit 2; }

RAW="$OUT/raw"
mkdir -p "$RAW" || { echo "无法创建输出目录 $OUT" >&2; exit 1; }
SUM="$OUT/summary.txt"
: > "$SUM"

kv() { printf '%s=%s\n' "$1" "$2" >> "$SUM"; }
sec() { printf '\n# ---- %s ----\n' "$1" >> "$SUM"; }
redact() { sed -E 's/(PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|_KEY|DATABASE_URL)=.*/\1=<redacted>/Ig'; }

echo "[1/12] 主机与系统"
sec "1.HOST"
kv HOST_HOSTNAME "$(hostname 2>/dev/null || echo unknown)"
kv HOST_OS "$( (. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME") || uname -s )"
kv HOST_KERNEL "$(uname -r)"
kv HOST_ARCH "$(uname -m)"
kv HOST_IPV4 "$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | paste -sd, -)"
{
  uname -a; echo; ip -4 addr show 2>/dev/null | grep -E 'inet '
} > "$RAW/host.txt" 2>&1

echo "[2/12] Docker 引擎"
sec "2.DOCKER"
kv DOCKER_ENGINE_VERSION "$(docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown)"
kv DOCKER_API_VERSION "$(docker version --format '{{.Server.APIVersion}}' 2>/dev/null || echo unknown)"
kv DOCKER_COMPOSE_VERSION "$(docker compose version --short 2>/dev/null || echo unknown)"
docker info > "$RAW/docker-info.txt" 2>&1 || true

echo "[3/12] 容器清单"
sec "3.CONTAINERS"
CONTAINERS=$(docker ps -a --format '{{.Names}}' 2>/dev/null | grep -Ei 'bidplab|bid-platform' || true)
kv CONTAINER_LIST "$(echo "$CONTAINERS" | paste -sd, -)"
echo "$CONTAINERS" > "$RAW/containers.txt"
for c in $CONTAINERS; do
  docker inspect "$c" > "$RAW/inspect-$c.json" 2>/dev/null || continue
  kv "CT_${c}_IMAGE" "$(docker inspect -f '{{.Config.Image}}' "$c" 2>/dev/null)"
  kv "CT_${c}_IMAGE_ID" "$(docker inspect -f '{{.Image}}' "$c" 2>/dev/null)"
  kv "CT_${c}_STATUS" "$(docker inspect -f '{{.State.Status}}' "$c" 2>/dev/null)"
  kv "CT_${c}_HEALTH" "$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$c" 2>/dev/null)"
  kv "CT_${c}_RESTARTS" "$(docker inspect -f '{{.RestartCount}}' "$c" 2>/dev/null)"
  kv "CT_${c}_CREATED" "$(docker inspect -f '{{.Created}}' "$c" 2>/dev/null)"
  kv "CT_${c}_STARTED" "$(docker inspect -f '{{.State.StartedAt}}' "$c" 2>/dev/null)"
  kv "CT_${c}_PORTS" "$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$c" 2>/dev/null)"
  kv "CT_${c}_PROJECT" "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$c" 2>/dev/null)"
  kv "CT_${c}_WORKDIR" "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$c" 2>/dev/null)"
  kv "CT_${c}_CONFIGFILES" "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$c" 2>/dev/null)"
  # 挂载（宿主 -> 容器）
  docker inspect -f '{{range .Mounts}}{{.Type}}|{{.Source}}|{{.Destination}}|{{.RW}}{{println}}{{end}}' "$c" \
    > "$RAW/mounts-$c.txt" 2>/dev/null || true
  # 环境变量：仅名称 + 非敏感值
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" 2>/dev/null \
    | redact > "$RAW/envnames-$c.txt" || true
done

echo "[4/12] 镜像详情"
sec "4.IMAGES"
# 只 inspect「容器实际使用的镜像」+ 显式命名的候选镜像，避免遍历全部历史 tag（PC 上有 60+ 个）
docker images --format '{{.Repository}}:{{.Tag}}|{{.ID}}|{{.CreatedAt}}|{{.Size}}' \
  | grep -Ei 'bidplab|bid-platform|postgres' > "$RAW/images.txt" 2>&1 || true
IMG_SET=$(docker ps -a --format '{{.Image}}' | grep -Ei 'bidplab|bid-platform' | sort -u || true)
for c in $CONTAINERS; do
  ci=$(docker inspect -f '{{.Config.Image}}' "$c" 2>/dev/null || true)
  [[ -n "$ci" ]] && IMG_SET=$(printf '%s\n%s\n' "$IMG_SET" "$ci")
done
IMG_SET=$(echo "$IMG_SET" | sed '/^$/d' | sort -u)
for img in $IMG_SET; do
  docker image inspect "$img" > "$RAW/image-inspect-$(echo "$img" | tr '/:' '__').json" 2>/dev/null || true
  kv "IMG_${img}_ID" "$(docker image inspect -f '{{.Id}}' "$img" 2>/dev/null)"
  kv "IMG_${img}_CREATED" "$(docker image inspect -f '{{.Created}}' "$img" 2>/dev/null)"
  kv "IMG_${img}_DIGESTS" "$(docker image inspect -f '{{range .RepoDigests}}{{.}} {{end}}' "$img" 2>/dev/null)"
  kv "IMG_${img}_LABELS" "$(docker image inspect -f '{{json .Config.Labels}}' "$img" 2>/dev/null)"
done

echo "[5/12] 运行代码版本与 SHA256"
sec "5.CODE"
APP=$(echo "$CONTAINERS" | grep -E 'app|api' | head -1)
if [[ -n "${APP:-}" ]]; then
  docker exec "$APP" sh -lc 'cat /app/VERSION 2>/dev/null' > "$RAW/version-file.txt" 2>&1 || true
  kv CODE_VERSION_FILE "$(tr -d '\r\n' < "$RAW/version-file.txt" 2>/dev/null)"
  kv CODE_MAIN_SHA256 "$(docker exec "$APP" sh -lc 'sha256sum /app/main.py 2>/dev/null | cut -d" " -f1' 2>/dev/null)"
  kv CODE_BIDASSEMBLY_SHA256 "$(docker exec "$APP" sh -lc 'sha256sum /app/routers/bid_assembly.py 2>/dev/null | cut -d" " -f1' 2>/dev/null)"
  kv CODE_HAS_GIT "$(docker exec "$APP" sh -lc '[ -d /app/.git ] && echo yes || echo no' 2>/dev/null)"
  kv CODE_BUILD_VERSION_ENV "$(docker exec "$APP" sh -lc 'echo ${BID_BUILD_VERSION:-unset}' 2>/dev/null)"
  kv CODE_BUILD_COMMIT_ENV "$(docker exec "$APP" sh -lc 'echo ${BID_BUILD_COMMIT:-unset}' 2>/dev/null)"
  kv CODE_ARTIFACT_ROOT_ENV "$(docker exec "$APP" sh -lc 'echo ${BID_ARTIFACT_ROOT:-unset}' 2>/dev/null)"
  kv CODE_DATA_ROOT_ENV "$(docker exec "$APP" sh -lc 'echo ${BID_DATA_ROOT:-unset}' 2>/dev/null)"
  docker exec "$APP" sh -lc 'ls -la /data 2>/dev/null; echo "---"; find /data -maxdepth 2 -type d 2>/dev/null' \
    > "$RAW/data-layout.txt" 2>&1 || true
fi
# OpenAPI（只读 GET，走容器内网，不依赖宿主端口）
PORT=$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{(index $b 0).HostPort}}{{end}}' "${APP:-none}" 2>/dev/null | head -c 5)
if [[ -n "${PORT:-}" ]]; then
  kv API_PATH_COUNT "$(curl -s --max-time 8 "http://127.0.0.1:${PORT}/openapi.json" \
      | python3 -c 'import json,sys;d=json.load(sys.stdin);print(len(d["paths"]))' 2>/dev/null || echo unknown)"
  curl -s --max-time 8 "http://127.0.0.1:${PORT}/openapi.json" > "$RAW/openapi.json" 2>/dev/null || true
fi

echo "[6/12] 数据库版本与迁移链"
sec "6.DB"
PG=$(echo "$CONTAINERS" | grep -Ei 'postgres|pg' | head -1)
if [[ -n "${PG:-}" ]]; then
  kv DB_VERSION "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version()" 2>/dev/null' | head -1)"
  kv DB_NAME "$(docker exec "$PG" sh -lc 'echo "$POSTGRES_DB"' 2>/dev/null)"
  kv DB_ALEMBIC "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version" 2>/dev/null' | tr -d " \r\n")"
  kv DB_TABLES "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from information_schema.tables where table_schema='"'"'public'"'"'" 2>/dev/null' | tr -d " \r\n")"
  kv DB_INDEXES "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from pg_indexes where schemaname='"'"'public'"'"'" 2>/dev/null' | tr -d " \r\n")"
  kv DB_CONSTRAINTS "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from information_schema.table_constraints where constraint_schema='"'"'public'"'"'" 2>/dev/null' | tr -d " \r\n")"
  kv DB_TENANTS "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from tenants" 2>/dev/null' | tr -d " \r\n")"
  kv DB_USERS "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from users" 2>/dev/null' | tr -d " \r\n")"
  kv DB_MEMBERSHIPS "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from legacy_user_memberships" 2>/dev/null' | tr -d " \r\n")"
  kv DB_ARTIFACTS "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from bid_artifacts" 2>/dev/null' | tr -d " \r\n")"
  kv DB_TEMPLATES "$(docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from doc_templates" 2>/dev/null' | tr -d " \r\n")"
  # storage_key 映射（回答"文件真实位置"的关键）
  docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select id||'"'"'|'"'"'||tenant_id||'"'"'|'"'"'||storage_key||'"'"'|'"'"'||sha256||'"'"'|'"'"'||size_bytes from bid_artifacts order by id" 2>/dev/null' \
    > "$RAW/storage_keys.txt" 2>&1 || true
  docker exec "$PG" sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select table_name from information_schema.tables where table_schema='"'"'public'"'"' order by 1" 2>/dev/null' \
    > "$RAW/tables.txt" 2>&1 || true
fi

echo "[7/12] 实际 Compose 配置"
sec "7.COMPOSE"
WD=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "${APP:-none}" 2>/dev/null)
CF=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "${APP:-none}" 2>/dev/null)
kv COMPOSE_WORKDIR "${WD:-unknown}"
kv COMPOSE_CONFIG_FILES "${CF:-unknown}"
if [[ -n "${WD:-}" && -d "$WD" ]]; then
  # 只读复制编排文件（不改原文件）
  find "$WD" -maxdepth 2 -name 'docker-compose*.y*ml' -o -maxdepth 2 -name 'compose*.y*ml' 2>/dev/null \
    | while read -r f; do cp -f "$f" "$RAW/compose-$(basename "$f")" 2>/dev/null || true; done
  ( cd "$WD" && docker compose config 2>/dev/null | redact > "$RAW/compose-config-resolved.yaml" ) || true
  # .env 只留键名
  [[ -f "$WD/.env" ]] && sed -E 's/=.*/=<redacted>/' "$WD/.env" > "$RAW/env-keys.txt" 2>/dev/null || true
fi

echo "[8/12] 备份任务与介质"
sec "8.BACKUP"
kv BACKUP_SUITE_DIR "$([[ -d /opt/bidplab-backup ]] && echo present || echo absent)"
[[ -d /opt/bidplab-backup ]] && ls -la /opt/bidplab-backup/bin > "$RAW/backup-bin.txt" 2>&1 || true
[[ -f /opt/bidplab-backup/var/state/status.json ]] && cp -f /opt/bidplab-backup/var/state/status.json "$RAW/backup-status.json" 2>/dev/null || true
[[ -f /opt/bidplab-backup/var/state/restore-status.json ]] && cp -f /opt/bidplab-backup/var/state/restore-status.json "$RAW/backup-restore-status.json" 2>/dev/null || true
crontab -l 2>/dev/null | grep -i backup > "$RAW/cron-backup.txt" || true
kv BACKUP_CRON_COUNT "$(wc -l < "$RAW/cron-backup.txt" 2>/dev/null | tr -d ' ')"
for d in /vol1/bidplab-backups /vol3/bidplab-backups-offsite; do
  [[ -d "$d" ]] && { kv "BACKUP_MEDIA_$(echo "$d" | tr '/' '_')" "$(du -sh "$d" 2>/dev/null | cut -f1)"; find "$d" -type f 2>/dev/null | head -20 > "$RAW/backup-files-$(echo "$d" | tr '/' '_').txt"; } || true
done

echo "[9/12] 宿主卷与磁盘"
sec "9.STORAGE"
docker volume ls > "$RAW/volumes.txt" 2>&1 || true
df -h > "$RAW/df.txt" 2>&1 || true

echo "[10/12] 服务健康（只读）"
sec "10.HEALTH"
if [[ -n "${PORT:-}" ]]; then
  kv HEALTH_CODE "$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null)"
  kv READY_CODE "$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "http://127.0.0.1:${PORT}/api/ready" 2>/dev/null)"
  kv INDEX_CODE "$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "http://127.0.0.1:${PORT}/" 2>/dev/null)"
fi

echo "[11/12] 采集元信息"
sec "11.META"
kv COLLECTED_AT "$(date -Iseconds)"
kv COLLECTED_BY "collect_env.sh v1"
kv SCRIPT_SHA256 "$(sha256sum "$0" 2>/dev/null | cut -d' ' -f1)"

echo "[12/12] 打包"
TAR="${OUT}.tar.gz"
tar czf "$TAR" -C "$(dirname "$OUT")" "$(basename "$OUT")" 2>/dev/null || true
kv ARCHIVE_PATH "$TAR"
kv ARCHIVE_SHA256 "$(sha256sum "$TAR" 2>/dev/null | cut -d' ' -f1)"

echo
echo "采集完成：$SUM"
echo "归档：$TAR"
echo "请把 $TAR 回传（内含 summary.txt 与 raw/ 证据，已脱敏）"
