# C3 业务文件落盘兼容核对 Runbook（部署前只读检查）

> 对应遗留项 **R1**：旧 `deploy/local-prod/docker-compose.yml` 在 C3 之前把
> `BID_ARTIFACT_ROOT=/data/bid-artifacts` 作为业务根（`template_library._root()` /
> `import_intel_service.artifact_root()` 均裸读该变量），可能把模板/导入原件落在
> `/data/bid-artifacts/templates|imports`；C3 之后改读 `BID_DATA_ROOT`（默认 `/data`），
> 落点变为 `/data/templates|imports`。
>
> 本 runbook 的检查是**纯只读**：只读取目录元数据，不创建/修改/删除文件，不连接数据库，
> 不调用 Docker API，不触发迁移。

## 1. 检查脚本

`scripts/ops/check_c3_business_data_layout.py`（仅标准库，Python 3.10+，可独立运行）。

```bash
python scripts/ops/check_c3_business_data_layout.py \
  --artifact-root /data/bid-artifacts \
  --data-root /data \
  [--json] [--max-files 5000]
```

默认值即 C3 推荐的 local-prod 双根配置（`/data/bid-artifacts` 与 `/data`）。

### 退出码与判定

| 退出码 | verdict | 含义与动作 |
|---|---|---|
| `0` | `OK_NO_MIGRATION` | 旧位置 `<artifact_root>/templates|imports` 无文件；升级后按 `BID_DATA_ROOT` 读取，无需迁移 |
| `2` | `LEGACY_DATA_PRESENT` | 旧位置存在文件，新位置可能为空/不全 → 部署前必须处理（见 §3），**不要直接升级** |
| `2` | `ROOTS_IDENTICAL` | `BID_ARTIFACT_ROOT` 与 `BID_DATA_ROOT` 解析后相同（Settings 会拒绝启动）；先修正配置 |
| `1` | — | 参数错误或运行期 I/O 错误（查看 stderr） |

`--json` 输出机器的可审计报告：`verdict`、`exit_code`、`message`、`roots`、`summary`、
四个目录（旧/新 × templates/imports）的 `file_count`、`total_bytes`、`tenant_dirs`、`errors`。
`--max-files` 可限制每棵树统计文件数（默认 5000），超限置 `truncated=true`，不会破坏只读性。

## 2. 如何把脚本指向真实数据（三选一，均需相应权限）

1. **宿主机已有卷目录路径**（最安全）：直接把 `--artifact-root` / `--data-root` 指向该卷的
   实际路径，例如备份挂载点或从卷导出的只读副本。
2. **只读副本核对**：由运维在维护窗口把 `bid-platform-local-prod-appdata` 卷复制到临时
   只读目录后运行脚本（复制操作不在本任务授权内，另行执行）。
3. **容器内只读执行**（需单独授权，且务必先确认不会触发自动迁移/重建）：
   ```bash
   # 仅示意；执行前确认 daemon 启动不会让 local-prod 容器自动 alembic upgrade head
   docker compose -f deploy/local-prod/docker-compose.yml -p bid-platform-local-prod \
     run --rm --no-deps --entrypoint python \
     -v "$PWD/scripts/ops/check_c3_business_data_layout.py:/tmp/check_layout.py:ro" \
     api /tmp/check_layout.py --artifact-root /data/bid-artifacts --data-root /data --json
   ```
   > 禁止在未确认 `restart` / `BID_AUTO_MIGRATE` 策略前启动 Docker daemon 或重建容器。

## 3. `LEGACY_DATA_PRESENT` 的处置（人工决策，脚本不代做）

> 注意：**不能**把 `BID_DATA_ROOT` 直接设为 `BID_ARTIFACT_ROOT`（如都设 `/data/bid-artifacts`），
> 因为 C3 的 `Settings._validate_storage_roots` 会在两值相同时拒绝启动。

可接受路径（按优先级）：

1. **停机窗口内迁移业务文件（推荐）**：把
   `<BID_ARTIFACT_ROOT>/templates/`、`<BID_ARTIFACT_ROOT>/imports/` 下的内容**复制**到
   `<BID_DATA_ROOT>/templates/`、`<BID_DATA_ROOT>/imports/`（保持 `templates/<tenant>/…`、
   `imports/<tenant>/…` 层级不变），校验文件数与字节数后，再升级并验证模板/导入可读。
   迁移与回滚方案另行审批；本仓库代码**不做**自动迁移。
2. **清点确认无需保留**：核对旧目录内仅为测试/废弃数据，经确认后可不动旧文件直接升级
   （旧文件仍在卷内，不会自动删除）。
3. **调整部署配置**：仅当同时重新安排制品根与业务根且不破坏历史制品读取路径时才考虑，
   必须由运维与架构评审共同确认，不得单方面改 env。

## 4. 核对记录模板

```text
执行时间：YYYY-MM-DD HH:MM (+0800)
目标环境：local-prod / 卷名 bid-platform-local-prod-appdata
artifact_root=/data/bid-artifacts  data_root=/data
命令：python scripts/ops/check_c3_business_data_layout.py --artifact-root /data/bid-artifacts --data-root /data --json
退出码：0 / 2 / 1
verdict：OK_NO_MIGRATION / LEGACY_DATA_PRESENT / ROOTS_IDENTICAL
legacy_templates: files=? bytes=? tenants=[...]
legacy_imports  : files=? bytes=? tenants=[...]
current_templates: files=? bytes=? tenants=[...]
current_imports  : files=? bytes=? tenants=[...]
结论与后续动作：
```
