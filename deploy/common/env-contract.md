# 环境变量契约（PC 与 NAS 共用语义）

> 目标：**语义统一、取值按环境注入**。任何路径拼接只允许发生一次，禁止 `generated/generated`。
> 本文件是 `deploy/common` 的唯一权威说明；`.env` 模板据此生成。

---

## 1. 三个存储根（互斥、不得复用）

| 变量 | 语义 | 谁在用 | 拼接规则 |
|---|---|---|---|
| `BID_ARTIFACT_ROOT` | **制品根**（正式成果包 docx 等） | `artifact_store.LocalArtifactStore` | `<BID_ARTIFACT_ROOT>/tenant-<id>/<storage_key>` |
| `BID_DATA_ROOT` | **业务文件根**（模板原件、导入原件） | `template_library`、`import_intel_service` | `<BID_DATA_ROOT>/templates/<tenant>/…`<br>`<BID_DATA_ROOT>/imports/<tenant>/…` |
| `LLM_CONFIG_PATH` | **AI 配置文件的完整路径**（文件，不是目录） | `llm.resolve_config_path()` | 直接使用，不再拼接 |

### 历史上踩过的坑

- 三者曾共用 `BID_ARTIFACT_ROOT`：制品要 `/data/bid-artifacts`，模板要 `/data` → 改一边坏另一边。
- PC 曾把 `BID_ARTIFACT_ROOT` 设成 `/data`，实际文件在 `/data/bid-artifacts/tenant-N/…`
  → 读取路径变 `/data/tenant-N/…` → **全部下载 409**。
- NAS 模板 `deploy/nas/docker-compose.yml` 旧版写 `${NAS_ARTIFACT_ROOT}:/data` + `BID_ARTIFACT_ROOT=${NAS_ARTIFACT_ROOT}`
  → 若 `NAS_ARTIFACT_ROOT=/vol2/…/generated` 则容器内变成 `/data/generated`，而根又指向 `/data/generated`
  → **双层 `generated/generated`**。本版已改为逐目录 bind，根与挂载点一一对应。

---

## 2. 各环境取值（当前）

| 变量 | PC Docker 18080 | NAS 14003 |
|---|---|---|
| `BID_ARTIFACT_ROOT` | `/data/bid-artifacts` | `/data/generated` |
| `BID_DATA_ROOT` | `/data` | `/data` |
| `LLM_CONFIG_PATH` | 未设置（`/data/llm_config.json` 落在 `/data` 卷上，已持久） | `/data/config/llm_config.json`（新挂载，修复容器层不持久问题） |
| 宿主（制品） | 卷 `bid-platform-local-prod-appdata` | `/vol2/bid-platform-nas-lab/generated` |
| 宿主（数据） | 同上（`/data` 整卷） | 逐目录 bind（见 §3） |

> 取值不同但**语义一致**：两者都满足 `<制品根>/tenant-N/<storage_key>`。
> NAS 保留 `/data/generated` 是为了**零文件搬迁**（6 份既有制品已在 `generated/tenant-1|3/` 下）。

---

## 3. NAS 挂载表（逐目录 bind，不再整卷挂载）

| 容器路径 | 宿主路径 | 用途 | 状态 |
|---|---|---|---|
| `/data/generated` | `/vol2/bid-platform-nas-lab/generated` | 制品根 | 既有 6 文件 |
| `/data/uploads` | `/vol2/bid-platform-nas-lab/uploads` | 旧版上传位 | 空（保留兼容） |
| `/data/files` | `/vol2/bid-platform-nas-lab/files` | 旧版业务文件位 | 空（保留兼容） |
| `/data/logs` | `/vol2/bid-platform-nas-lab/logs` | 日志 | 6 文件 |
| `/data/backups` | `/vol2/bid-platform-nas-lab/backups` | 平台旧备份位 | 空 |
| `/data/config` | `/vol2/bid-platform-nas-lab/config` | **新增**：AI 配置持久化 | 迁移 `llm_config.json` 至此 |
| `/var/lib/postgresql/data` | `/vol2/bid-platform-nas-lab/database/pgdata` | PG 数据 | 不动 |

`BID_DATA_ROOT=/data` 下新建的 `templates/`、`imports/` 会落在容器层——
因此 **必须**再补两个 bind（首启由 `nas_deploy.sh --ensure-dirs` 自动创建并挂载）：

| 容器路径 | 宿主路径 |
|---|---|
| `/data/templates` | `/vol2/bid-platform-nas-lab/templates` |
| `/data/imports` | `/vol2/bid-platform-nas-lab/imports` |

---

## 4. 必填 / 可选

### 必填（缺失即 fail closed）

| 变量 | 说明 |
|---|---|
| `POSTGRES_PASSWORD` | 数据库口令 |
| `SECRET_KEY` | 会话签名密钥（`APP_ENV=prod` 时非空校验） |
| `ADMIN_PASSWORD` | 首次引导管理员口令 |
| `BID_SYSTEM_BOOTSTRAP_TOKEN` | 系统引导令牌 |
| `BID_IMAGE` | 镜像引用（必须带 tag，见 §5） |
| `BID_ARTIFACT_ROOT` | 制品根（容器内绝对路径） |
| `BID_DATA_ROOT` | 业务文件根（容器内绝对路径） |

### 可选

| 变量 | 默认 | 说明 |
|---|---|---|
| `BID_AUTO_MIGRATE` | `0` | **生产/lab 必须 0**，迁移显式执行 |
| `BID_SKIP_DEMO` | `1` | 不写示范数据 |
| `APP_ENV` | `prod` | |
| `OBSERVABILITY_ENABLED` | `1` | |
| `LLM_CONFIG_PATH` | 空 | 空则回退 `/data/llm_config.json` |
| `BID_CONFIG_DIR` | 空 | Provider 配置目录（PC 用 `/data/packages/config`） |

---

## 5. 版本三件套（唯一可信来源）

| 来源 | 用途 |
|---|---|
| 镜像 ID + `BID_BUILD_COMMIT` + `BID_BUILD_VERSION` | 唯一版本依据 |
| Alembic `version_num` | 数据库版本依据 |
| `information_schema` 表数 | 交叉校验 |

**禁止**再用 `/openapi.json` 的 `version`、`VERSION` 文件、`frontend/package.json` 判定版本
（三处均硬编码 `1.4.0`，PC 跑 1.6.3 时也报 1.4.0）。

镜像构建必须写标签：

```dockerfile
LABEL org.opencontainers.image.version="$BID_BUILD_VERSION" \
      org.opencontainers.image.revision="$BID_BUILD_COMMIT" \
      org.opencontainers.image.created="<RFC3339>"
```

---

## 6. 密钥处理

- 只经 `.env`（`chmod 600`）或容器环境注入，**不写进 compose 字面量**。
- 备份含 `.env` 时整体 `600`，异地复制前必须加密（见 NAS R9）。
- 任何报告/日志不得输出口令、`SECRET_KEY`、`API Key`、完整 `DATABASE_URL`。
- `llm_config.json` 含 Provider Key：迁移时只做文件搬运 + `chmod 600`，**不打印内容**。
