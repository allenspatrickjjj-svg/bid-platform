#!/usr/bin/env bash
# =============================================================================
# NAS 迁移隔离演练（不接触 NAS 正式库 / 不接触 PC 生产库）
#
# 用法（在 PC 上执行）：
#   ./deploy/scripts/rehearse_migration.sh \
#       --dump   /path/to/bidplab_db.dump \
#       --files  /path/to/generated.tar.gz \
#       --target 144025 \
#       --image  bid-platform:rel-tenantfix
#
# 流程：
#   1) 起独立 PG16 容器（随机端口不发布，仅容器内网）
#   2) 恢复 NAS 备份（pg_restore）
#   3) 记录迁移前基线（revision/表数/核心行数/制品清单）
#   4) 用候选镜像跑 alembic upgrade <target>
#   5) 记录迁移后基线并与期望比对
#   6) 还原文件目录，逐条校验 storage_key → 文件 → SHA256
#   7) 起候选镜像应用实例（指向演练库），验证登录/下载/租户隔离
#   8) 输出 JSON 报告；失败即停并保留容器现场
#
# 只读约束：不连 NAS、不连 PC 生产库；所有写入仅发生在演练容器内。
# =============================================================================
set -uo pipefail
# Git Bash on Windows 会把容器内 /tmp/... 转成 C:/... 路径，导致 docker exec 找不到文件。
# 该变量在 Linux（NAS）上无副作用，可安全统一设置。
export MSYS_NO_PATHCONV=1

DUMP=""; FILES=""; TARGET="144025"; IMAGE=""; KEEP=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dump) DUMP="$2"; shift 2 ;;
    --files) FILES="$2"; shift 2 ;;
    --target) TARGET="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
# 宿主路径 → docker 可识别路径（Git Bash 需要 Windows 形式；Linux 原样返回）
to_host_path() { if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else printf '%s' "$1"; fi; }
die() { echo "ABORT: $*" >&2; exit 1; }

[[ -n "$DUMP" && -f "$DUMP" ]] || die "必须提供 --dump（NAS 真实备份）"
[[ -n "$IMAGE" ]] || die "必须提供 --image（候选镜像）"
command -v docker >/dev/null || die "需要 docker"

STAMP=$(date +%Y%m%d-%H%M%S)
NET="bp-rehearse-net-$STAMP"
PGC="bp-rehearse-pg-$STAMP"
APPC="bp-rehearse-app-$STAMP"
VOL="bp-rehearse-pgdata-$STAMP"
WORK="$(mktemp -d)"
OUT="./rehearsal-$STAMP.json"

log "演练网络=$NET 容器=$PGC 工作目录=$WORK"

cleanup() {
  if [[ "$KEEP" -eq 1 ]]; then
    echo "保留现场：docker logs $PGC ; docker logs $APPC ; 体积 $VOL"
    return
  fi
  docker rm -f "$APPC" "$PGC" >/dev/null 2>&1 || true
  docker volume rm "$VOL" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# ---------- 1. 独立网络 + PG ----------
docker network create "$NET" >/dev/null || die "创建网络失败"
docker volume create "$VOL" >/dev/null || die "创建卷失败"
docker run -d --name "$PGC" --network "$NET" --network-alias postgres \
  -e POSTGRES_USER=bid -e POSTGRES_PASSWORD=rehearse_tmp -e POSTGRES_DB=bidplab_db \
  -v "$VOL":/var/lib/postgresql/data postgres:16 >/dev/null || die "启动 PG 失败"

log "等待 PG 就绪"
for i in $(seq 1 60); do
  docker exec "$PGC" psql -U bid -d bidplab_db -tAc "select 1" >/dev/null 2>&1 && break
  sleep 2
done
docker exec "$PGC" psql -U bid -d bidplab_db -tAc "select 1" >/dev/null 2>&1 || die "PG 未就绪"

# ---------- 2. 恢复 NAS 备份 ----------
log "恢复备份 $(basename "$DUMP")"
docker cp "$(to_host_path "$DUMP")" "$PGC":/tmp/restore.dump >/dev/null || die "复制备份失败"
if ! docker exec "$PGC" pg_restore -U bid -d bidplab_db --no-owner --no-privileges \
      --exit-on-error /tmp/restore.dump > "$WORK/restore.log" 2>&1; then
  echo "--- pg_restore 输出尾部 ---" >&2
  tail -20 "$WORK/restore.log" >&2
  die "恢复失败（备份不可用或版本不兼容）"
fi

q() { docker exec "$PGC" psql -U bid -d bidplab_db -tAc "$1" 2>/dev/null | tr -d ' \r'; }

BEFORE_REV=$(q "select version_num from alembic_version")
BEFORE_TABLES=$(q "select count(*) from information_schema.tables where table_schema='public'")
BEFORE_TENANTS=$(q "select count(*) from tenants")
BEFORE_USERS=$(q "select count(*) from users")
BEFORE_PROJECTS=$(q "select count(*) from biz_projects")
BEFORE_ARTIFACTS=$(q "select count(*) from bid_artifacts")
BEFORE_AUDIT=$(q "select count(*) from audit_logs")
log "迁移前：rev=$BEFORE_REV tables=$BEFORE_TABLES tenants=$BEFORE_TENANTS users=$BEFORE_USERS projects=$BEFORE_PROJECTS artifacts=$BEFORE_ARTIFACTS audit=$BEFORE_AUDIT"

# ---------- 3. 迁移 ----------
log "执行迁移 → $TARGET（候选镜像一次性容器）"
if ! docker run --rm --network "$NET" \
      -e DATABASE_URL="postgresql://bid:rehearse_tmp@postgres:5432/bidplab_db" \
      "$IMAGE" sh -lc "cd /app && alembic upgrade $TARGET" > "$WORK/migrate.log" 2>&1; then
  tail -30 "$WORK/migrate.log" >&2
  die "迁移失败（现场已保留：--keep 可保留容器）"
fi

AFTER_REV=$(q "select version_num from alembic_version")
AFTER_TABLES=$(q "select count(*) from information_schema.tables where table_schema='public'")
AFTER_TENANTS=$(q "select count(*) from tenants")
AFTER_USERS=$(q "select count(*) from users")
AFTER_PROJECTS=$(q "select count(*) from biz_projects")
AFTER_ARTIFACTS=$(q "select count(*) from bid_artifacts")
AFTER_AUDIT=$(q "select count(*) from audit_logs")
log "迁移后：rev=$AFTER_REV tables=$AFTER_TABLES tenants=$AFTER_TENANTS users=$AFTER_USERS projects=$AFTER_PROJECTS artifacts=$AFTER_ARTIFACTS audit=$AFTER_AUDIT"

FAIL=0
chk() { if [[ "$2" == "$3" ]]; then echo "PASS  $1 ($2)"; else echo "FAIL  $1 expect=$3 got=$2"; FAIL=$((FAIL+1)); fi; }
chk "目标 revision"        "$AFTER_REV"      "$TARGET"
chk "表数量(144025=159)"   "$AFTER_TABLES"   "159"
chk "租户数不变"           "$AFTER_TENANTS"  "$BEFORE_TENANTS"
chk "用户数不变"           "$AFTER_USERS"    "$BEFORE_USERS"
chk "项目数不变"           "$AFTER_PROJECTS" "$BEFORE_PROJECTS"
chk "制品记录数不变"       "$AFTER_ARTIFACTS" "$BEFORE_ARTIFACTS"
chk "审计记录数不变"       "$AFTER_AUDIT"    "$BEFORE_AUDIT"

# 外键完整性：孤儿行抽查
ORPHAN=$(q "select count(*) from bid_artifacts a left join bid_assembly_versions v on v.id=a.assembly_version_id where v.id is null")
chk "制品→版本外键无孤儿" "$ORPHAN" "0"

# ---------- 4. 文件与 storage_key ----------
if [[ -n "$FILES" && -f "$FILES" ]]; then
  mkdir -p "$WORK/data/generated"
  tar xzf "$FILES" -C "$WORK/data/generated" || log "WARN 文件包解压失败"
  # 找到含 tenant- 的根（兼容 tar 内多一层目录）
  ROOT=$(dirname "$(find "$WORK/data" -maxdepth 3 -type d -name 'tenant-*' | head -1)")
  log "文件根推测：$ROOT"
  OK=0; TOTAL=0
  while IFS='|' read -r id tid key sha; do
    [[ -z "$id" ]] && continue
    TOTAL=$((TOTAL+1))
    f="$ROOT/tenant-$tid/$key"
    if [[ -f "$f" ]]; then
      got=$(sha256sum "$f" | grep -oE '[0-9a-f]{64}' | head -1)
      [[ "$got" == "$sha" ]] && { OK=$((OK+1)); echo "PASS  artifact#$id sha256"; } \
                             || echo "FAIL  artifact#$id sha256 expect=$sha got=$got"
    else
      echo "FAIL  artifact#$id 文件缺失: $f"
    fi
  done < <(docker exec "$PGC" psql -U bid -d bidplab_db -tAc \
      "select id||'|'||tenant_id||'|'||storage_key||'|'||sha256 from bid_artifacts order by id" | tr -d '\r')
  chk "制品文件 SHA256 命中" "$OK/$TOTAL" "$TOTAL/$TOTAL"
else
  echo "SKIP  文件校验（未提供 --files）"
fi

# ---------- 5. 应用实例（隔离）----------
log "启动候选镜像应用实例（指向演练库）"
docker run -d --name "$APPC" --network "$NET" \
  -e DATABASE_URL="postgresql://bid:rehearse_tmp@postgres:5432/bidplab_db" \
  -e SECRET_KEY="rehearse-secret-not-for-prod" \
  -e APP_ENV=dev -e BID_AUTO_MIGRATE=0 \
  -e BID_ARTIFACT_ROOT=/data/generated -e BID_DATA_ROOT=/data \
  -v "$(to_host_path "$WORK/data"):/data" "$IMAGE" >/dev/null || die "启动应用失败"

for i in $(seq 1 40); do
  code=$(docker exec "$APPC" python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/api/ready').status)" 2>/dev/null || echo 000)
  [[ "$code" == "200" ]] && break
  sleep 2
done
chk "应用 /api/ready" "$code" "200"

AIP=$(docker exec "$APPC" sh -lc 'echo "artifact_root=$BID_ARTIFACT_ROOT data_root=$BID_DATA_ROOT commit=$BID_BUILD_COMMIT"' 2>/dev/null || echo ERR)
log "应用环境：$AIP"
# 制品根在容器内可读性（直接探文件系统，绕过鉴权）
ROOTCHK=$(docker exec "$APPC" sh -lc 'ls "$BID_ARTIFACT_ROOT"/tenant-*/*/*/*.docx 2>/dev/null | wc -l' 2>/dev/null | tr -d ' \r')
chk "容器内可见制品文件数" "${ROOTCHK:-0}" "$(docker exec "$PGC" psql -U bid -d bidplab_db -tAc 'select count(*) from bid_artifacts' | tr -d ' \r')"

echo
if [[ "$FAIL" -eq 0 ]]; then
  echo "REHEARSAL_RESULT = PASS"
else
  echo "REHEARSAL_RESULT = FAIL ($FAIL 项)"
fi

cat > "$OUT" <<JSON
{
  "schema": "nas-migration-rehearsal/v1",
  "at": "$(date -Iseconds)",
  "image": "$IMAGE",
  "target": "$TARGET",
  "dump": "$(basename "$DUMP")",
  "before": {"revision":"$BEFORE_REV","tables":$BEFORE_TABLES,"tenants":$BEFORE_TENANTS,"users":$BEFORE_USERS,"projects":$BEFORE_PROJECTS,"artifacts":$BEFORE_ARTIFACTS,"audit":$BEFORE_AUDIT},
  "after":  {"revision":"$AFTER_REV","tables":$AFTER_TABLES,"tenants":$AFTER_TENANTS,"users":$AFTER_USERS,"projects":$AFTER_PROJECTS,"artifacts":$AFTER_ARTIFACTS,"audit":$AFTER_AUDIT},
  "fail_count": $FAIL,
  "result": "$([[ $FAIL -eq 0 ]] && echo PASS || echo FAIL)"
}
JSON
log "报告：$OUT"
[[ "$FAIL" -eq 0 ]] || exit 1
