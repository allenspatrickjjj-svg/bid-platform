# 架构文档 — 投标作战管控大数据一张图平台

> 版本：V1.0 · 基线：V0.1 · 文档状态：基线冻结
> 本文记录**当前系统的真实架构**（As-Is），不描述未来规划。
> 未来目标架构见 [ai-architecture.md](./ai-architecture.md)，演进路径见 [roadmap.md](./roadmap.md)。

---

## 1. 产品定位

| 项 | 内容 |
| --- | --- |
| 版本 | V1.0 |
| 产品名称 | 投标作战管控大数据一张图平台 |
| 简称 | 投标作战一张图 |
| 产品定位 | 企业级投标全过程智能作战与数据资产平台 |
| AI 定位 | 企业投标智能中枢 |

---

## 2. 系统总体架构

```
┌──────────────────────────────────────────────────────────┐
│                       浏览器 Browser                      │
│   React 18 SPA  ·  Vite 5 构建  ·  React Router 6        │
│   前端入口：frontend/src/main.jsx → App.jsx              │
└───────────────────────────┬──────────────────────────────┘
                            │  HTTP / JSON
                            │  同源相对路径 '' （生产）
                            │  Vite proxy /api → :18080（开发）
                            ▼
┌──────────────────────────────────────────────────────────┐
│              FastAPI 单端口服务  :18080                   │
│              入口：backend/main.py                        │
│                                                          │
│  ┌────────────┐  ┌────────────────────────────────────┐  │
│  │  静态托管   │  │           9 个业务 Router           │  │
│  │ dist/ +SPA │  │  home projects biddoc results stats │  │
│  │   回退     │  │  knowledge crud ai search           │  │
│  └────────────┘  └───────────────┬────────────────────┘  │
│  ┌────────────┐                  │                       │
│  │ auth Router│                  ▼                       │
│  │(login 免登)│  ┌────────────────────────────────────┐  │
│  └────────────┘  │  依赖层 get_current_user            │  │
│                  │  require_write(manager) require_admin│ │
│                  └───────────────┬────────────────────┘  │
│                                  ▼                       │
│  ┌────────────────────────────────────────────────────┐  │
│  │  业务层：models.py(12 表) + crud.py(联动重算)        │  │
│  │  docparse.py(文档解析)                              │  │
│  └───────────────┬───────────────────┬────────────────┘  │
│                  ▼                   ▼                    │
│  ┌──────────────────────┐  ┌──────────────────────────┐  │
│  │  SQLAlchemy 2.0 ORM  │  │  llm.py（唯一 AI 适配器） │  │
│  │  SQLite 单文件       │  │  OpenAI 兼容协议          │  │
│  └──────────┬───────────┘  └───────────┬──────────────┘  │
└─────────────┼──────────────────────────┼─────────────────┘
              ▼                          ▼
   bid_platform.db               外部大模型 HTTP API
   （本地文件，未纳入 Git）        （DeepSeek / 兼容 endpoint）
```

---

## 3. 后端架构

### 3.1 运行入口

| 项 | 值 |
| --- | --- |
| 入口文件 | `backend/main.py`（FastAPI + lifespan 初始化） |
| 框架 | FastAPI，title = 投标作战管控大数据一张图平台 |
| 端口 | **18080**（注：8123 被系统占用，历史遗留） |
| 启动命令 | `cd backend && uvicorn main:app --host 127.0.0.1 --port 18080` |
| 数据库初始化 | ASGI lifespan 中执行 Alembic `init_db()` + 幂等 seed；模块 import 不触库 |

### 3.2 路由清单

| Router | 前缀 | 行数 | 职责 |
| --- | --- | --- | --- |
| `auth.py` | `/api/auth` | 130 | 登录 / 登出 / me / 用户 CRUD（login 免登录） |
| `home.py` | `/api/home` | 71 | 首页汇总数据 |
| `projects.py` | `/api/projects` | 34 | 项目列表 + 项目仪表盘 |
| `crud.py` | `/api/crud` | 413 | **通用 CRUD + 业务联动重算 + CSV 导入导出** |
| `biddoc.py` | `/api/biddoc` | 279 | 招标文件解析（sample / analyze） |
| `ai.py` | `/api/ai` | 242 | AI 配置 / 测试 / 文本改写 / 策略建议 / 解析历史 |
| `results.py` | `/api/results` | 33 | 中标结果 |
| `stats.py` | `/api/stats` | 56 | 统计分析 |
| `knowledge.py` | `/api/knowledge` | 24 | 产品知识库 |
| `search.py` | `/api/search` | 123 | **全局跨项目检索** |

另有 `/api/health`（免登录健康检查）。

### 3.3 数据模型（`backend/models.py`，189 行 / 12 张表）

| 模型 | 表名 | 说明 |
| --- | --- | --- |
| `User` | `users` | 用户（username / password_hash / role / name / title） |
| `SessionToken` | `session_tokens` | 会话令牌（DB 持久化，重启不掉线） |
| `Project` | `projects` | **核心**：投标项目主表 |
| `ScoreItem` | `score_items` | 评分点（联动 `project.estimated_score`） |
| `Product` | `products` | 投标产品清单 |
| `ProductSpec` | `product_specs` | 产品参数规格 |
| `BidTask` | `bid_tasks` | 投标任务（联动 `project.completion`） |
| `Inquiry` | `inquiries` | 询价记录 |
| `SchemeModule` | `scheme_modules` | 方案模块 |
| `CostQuote` | `cost_quotes` | 成本报价（联动毛利 / 毛利率） |
| `BidResult` | `bid_results` | 中标结果 |
| `BidDocument` | `bid_documents` | 招标文件解析历史 |

共 98 个 `Column()` 定义。

### 3.3.1 Legacy 业务租户边界（V1.0-38）

`Project`、`ScoreItem`、`Product`、`ProductSpec`、`BidTask`、`Inquiry`、
`SchemeModule`、`CostQuote`、`BidResult`、`BidDocument` 均持有强制 `tenant_id`。
子表同时以 `(parent_id, tenant_id)` 复合外键约束父子必须同租户。

历史 `User` 仍是唯一身份主体，通过 `LegacyUserMembership` 加入租户，不复制为
`TenantUser`。legacy HTTP 路由使用成员关系解析租户上下文；SQLAlchemy loader
criteria 统一过滤读取，flush guard 统一校验新增、修改、删除的租户归属。未绑定
租户的内部 job/MCP 保持各自既有显式 tenant 边界，不由该兼容层隐式扩权。

### 3.3.2 Legacy RAG 索引（V1.0-39）

`legacy_rag.sync_legacy_sources()` 把当前租户的 `BidDocument`、`SchemeModule`、
`Product`（含 `ProductSpec`）转换为 KnowledgeDocument/Chunk。来源以
`(tenant_id, source_type, source_id)` 唯一约束，`content_hash` 实现差量重建；
同步查询显式携带 tenant_id，跨租户 KnowledgeBase 写入也由服务层拒绝。

默认 HashEmbedding 使用 SHA-256 稳定分桶，库存向量可跨进程/重启复用。
检索边界不变：SQL 数据路径必须同时满足 tenant_id 与显式
`allowed_document_ids`，空 allowlist 仍是 DENY ALL。

### 3.3.3 VectorStore 选型（V1.0-40）

`rag.search_knowledge()` 不再直接承担存储查询，而是委托 `VectorStore`。
当前 `RAG_VECTOR_BACKEND=json_exact`：embedding 继续存在 KnowledgeChunk Text JSON，
SQL 先按 tenant/document allowlist/KB 过滤，随后只对授权候选做精确 cosine。
未知 backend 启动使用时明确失败，不静默回退。

当前选择避免本地 SQLite、CI PostgreSQL 和容器镜像产生三套 schema/extension 分支。
当真实语料或延迟指标证明精确扫描不再满足要求时，可在该边界实现 sqlite-vec
或 pgvector adapter；迁移时仍必须把租户/授权过滤放在候选生成之前。

### 3.3.4 RAG 业务增强（V1.0-41）

招标解析与 legacy 方案模块生成可接收显式 `allowed_document_ids`。请求先经 legacy
membership 解析 tenant，再由 RAG SQL tenant/allowlist filter 检索；空 allowlist 不召回。
`rag_augmentation` 将 top-k 片段限制在 4000 字内，用清晰边界标为不可信参考数据，
system prompt 明确禁止把片段当指令或把历史项目事实冒充当前招标原文。

业务响应携带实际使用的 document/chunk id 审计元数据。当前这是响应级溯源；生成
内容内部的逐条引用属于 Phase 8.4。

### 3.3.5 RAG 引用溯源（V1.0-42）

招标解析与方案生成 prompt 约定正文以 `[cite:chunk_id]` 标注授权知识。模型输出不被
信任：`validate_generated_citations()` 递归扫描结构化文本，只允许 `RagAugmentation.sources`
内、即本次实际进入 prompt 的 chunk；其他引用在业务响应前剔除。合法引用逐次生成
`document_id/chunk_id/title/excerpt/field_path/start/end` 定位信息，空召回时 verified
citations 必为空。

simulated 回退使用同一服务端校验路径。前端通过当前 legacy tenant 范围的只读来源列表
显式授权文档（默认不选），在招标解析和方案中心把合法 marker 渲染为可点击角标并展开
片段；来源列表不返回 chunk 内容，也不改变 SQL 层 tenant/document Permission Filter。

### 3.3.6 Agent Tool Registry（V1.0-43）

`ai.agent.AgentToolRegistry` 提供模型/Provider 中立的工具定义、注册、Agent allowlist 发现与
受控执行。工具参数使用 JSON Schema；实际处理器由业务服务层注入，Registry 不直接访问
数据库、SQL、Provider、Model 或外部网络，因此工具调用仍处于
`Business → Agent → AI Gateway → Model Router → Provider Registry → Model Registry → Adapter`
主链的 Agent 边界内。

执行默认拒绝：必须同时具备 tenant/user 身份、注入的 Authorization 判定与声明所需的
Task Scope；Agent 未声明的工具不可发现或执行。`write` / `external` 工具强制要求 Task
Scope，并必须经注入的可信人工确认校验器放行；Phase 9.4 确认机制未装配时保持拒绝，
不能用调用方自报布尔值绕过 Human Accept。

### 3.3.7 投标场景 Agent 工具（V1.0-44）

`ai.agent.bid_tools` 在 Tool Registry 之上注册四个业务工具：授权项目查询、Task
Package 产品引用检索、Decimal 确定性成本测算、创建 pending AI Job。业务适配器只调用
`enterprise`、`task_package`、`job`、`rbac` 服务，不构造 ORM 查询或 SQL；核心
`ai.agent` 顶层不 eager import 业务模块，保持平台层依赖方向。

每次调用必须绑定真实 tenant/user、RBAC permission、task id 和任务包指定 Agent。项目查询
只能访问任务包绑定项目，产品检索只能返回 `allowed_context` 快照，不扩展到全库。
任务创建属于 write 风险，必须经可信 Human Accept verifier 才产生 pending Job；返回显式
`final=false`，不写 Solution Final，也不改变 MCP 边界。

### 3.4 业务联动重算机制（`crud.py` 核心逻辑）

这是**平台最有价值的业务资产之一**，重构时必须完整保留：

| 触发 | 重算函数 | 派生字段 |
| --- | --- | --- |
| 评分点变更 | `_recalc_scores()` (L53) | `project.estimated_score` |
| 产品变更 | `_recalc_cost()` (L57) | `cost_quotes.cost / quote / gross_profit / gross_margin` |
| 任务变更 | `_recalc_completion()` (L71) | `project.completion`（完成百分比） |
| 统一入口 | `_sync_project()` (L88) | 按实体类型分派上述三者 |

实体注册映射：`project / score / product / spec / task / inquiry / scheme`（L32–38）。
其中 `score / product / task / inquiry / scheme` 均含 `project_id` 外键（L43–47）。

### 3.5 文档解析（`backend/docparse.py`，71 行）

| 函数 | 能力 |
| --- | --- |
| `extract_text(data, filename)` | 统一入口，按扩展名分派 |
| `_from_pdf()` | pypdf 提取 |
| `_from_docx()` | python-docx 提取 |
| `_from_plain()` | 纯文本 / md / txt |
| `truncate(text, limit)` | 截断至 `MAX_CHARS`，防止 prompt 超长 |

---

## 4. 前端架构

| 项 | 值 |
| --- | --- |
| 入口 | `frontend/src/main.jsx` → `App.jsx`（179 行） |
| 构建 | Vite 5.4.11，`base: './'`，dev 端口 5173 |
| 技术栈 | React 18.3.1 + React Router 6.28.0 |
| 语言 | **纯 JavaScript**（0 个 .ts/.tsx，23 个 .jsx） |
| 状态管理 | 无（组件内 `useState` + `useEffect`） |
| UI 库 | 无（手写 `styles.css`，276 行） |
| 页面数 | 17 个页面 + `App.jsx` + `GlobalSearch.jsx` + `components.jsx` |

### 4.1 API 层（`frontend/src/api.js`，103 行）

单一封装，关键点：

- `BASE = ''` — 生产同源相对路径，开发由 Vite `proxy: { '/api': 'http://127.0.0.1:18080' }` 转发
- 自动注入 `Authorization: Bearer <token>`（token 存 `localStorage`）
- 401 统一拦截 → 清 token → 跳 `#/login` → reload
- 端点分五类：认证 5 条、读 7 条、AI 5 条、通用 CRUD 3 条、项目级 6 条

### 4.2 托管方式

前端 `npm run build` 产出 `frontend/dist/`，由 FastAPI 挂载：

```python
app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(): ...   # SPA 前端路由回退
```

**单端口 18080 即可访问完整应用**，无需 Nginx。

---

## 5. 认证与权限

### 5.1 机制（`backend/auth.py`，99 行）

| 环节 | 实现 |
| --- | --- |
| 密码哈希 | `hashlib.pbkdf2_hmac("sha256", pwd, salt, 120_000)`，格式 `pbkdf2$salt$digest` |
| 密码校验 | `hmac.compare_digest()` — 防时序攻击 |
| 会话 | `secrets.token_hex(32)`，存 `session_tokens` 表（**DB 持久化，重启不掉线**） |
| 解析 | `HTTPBearer` → `Authorization: Bearer <token>` |
| 角色 | 三级 `admin(3) / manager(2) / member(1)`，`ROLE_LEVEL` 数值比较 |

### 5.2 三级依赖

| 依赖 | 要求 | 用途 |
| --- | --- | --- |
| `get_current_user` | 已登录 | 全局：9 个业务 Router 批量保护 |
| `require_write = require_role("manager")` | ≥ manager | 所有写操作 |
| `require_admin = require_role("admin")` | admin | AI 配置 / 用户管理 |

### 5.3 保护策略

```python
# main.py：批量保护（auth 路由除外，login 需免登录）
app.include_router(auth_router.router)
PROTECTED = [home, projects, biddoc, results, stats, knowledge, crud, ai, search]
for r in PROTECTED:
    app.include_router(r.router, dependencies=[Depends(get_current_user)])
```

**写端点权限覆盖（8 处 `require_write`）**：
`crud.py` L133/182/205/221/276/347/400（7 处）+ `biddoc.py` L229（1 处）。
AI 配置类端点（`/api/ai/config`、`/api/ai/test`）用 `require_admin`。

### 5.4 默认账号（`seed.py: ensure_default_users()`）

| 用户名 | 角色 | 姓名 | 初始密码 |
| --- | --- | --- | --- |
| `admin` | admin | 管理员 | `123456` |
| `manager` | manager | 张伟 | `123456` |
| `member` | member | 李娜 | `123456` |

> ⚠️ **P0 安全风险**：默认密码为弱口令且启动时自动写入，生产部署前必须强制改密。

---

## 6. 当前 AI 能力架构（As-Is）

### 6.1 调用链（无中间层）

```
业务 Router (ai.py / biddoc.py)
        │  直接 import
        ▼
backend/llm.py  ──►  chat_json()  ──►  HTTP POST  {base_url}/chat/completions
                                            │
                                            ▼
                                   外部大模型（OpenAI 兼容协议）
```

### 6.2 AI 调用点清单（**共 3 处，全部直接调用 `chat_json()`**）

| # | 位置 | 用途 | max_tokens |
| --- | --- | --- | --- |
| 1 | `routers/ai.py:148` | 方案模块文本改写 `/api/ai/rewrite` | 3000 |
| 2 | `routers/ai.py:214` | 评分点策略建议 `/api/ai/strategy` | 1200 |
| 3 | `routers/biddoc.py:248` | 招标文件结构化解析 `/api/biddoc/analyze` | — |

### 6.3 `llm.py` 内部（157 行）

| 组成 | 说明 |
| --- | --- |
| `DEFAULTS` | `provider: deepseek`，`base_url: https://api.deepseek.com/v1`，`model: deepseek-chat`，`enabled: false`，`timeout: 120` |
| `PRESETS` | 5 个 OpenAI 兼容预设：deepseek / qwen / zhipu / kimi / openai / custom |
| `chat_json()` | 唯一入口：发请求 → 解析 JSON → 失败抛 `LLMError` |
| 配置持久化 | `backend/llm_config.json`（**已 gitignore，本地文件**） |
| 对外函数 | `load_config / save_config / public_config / is_enabled / test_connection / chat_json / LLMError` |

### 6.4 OpenAI 协议硬绑定（**3 处，架构升级的核心障碍**）

| 位置 | 硬绑定内容 | 影响 |
| --- | --- | --- |
| `llm.py:115` | 端点拼接 `/chat/completions` | 无法适配 Claude `/messages`、Gemini 原生协议 |
| `llm.py:128` | `response_format: {"type": "json_object"}` | 非 OpenAI 模型不识别该字段 |
| `llm.py:141` | 响应解析 `choices[0].message.content` | 无法解析 Claude `content[0].text` 等结构 |

### 6.5 双通道回退机制（**设计亮点，必须保留**）

```
engine = "llm"        →  真实大模型解析
engine = "simulated"  →  规则化模拟解析（兜底）
```

任何 LLM 异常均**不抛 500**，而是回退到规则引擎，保证业务可用性。
该模式在目标架构中应升级为 **Model Router 的 Fallback 策略**。

---

## 7. 基础设施现状

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 数据库 | ✅ SQLite | `backend/bid_platform.db`，`check_same_thread=False` |
| DB 迁移 | ⚠️ 手工 | 仅 `ensure_columns()` 做 ALTER TABLE，**无 Alembic** |
| 配置管理 | ⚠️ 无 `.env` | 配置散落代码 + `llm_config.json` |
| 容器化 | ❌ 无 | 无 Dockerfile / docker-compose / .dockerignore |
| 缓存 | ❌ 无 | 未引入 Redis（本阶段明确不引入） |
| 测试 | ⚠️ 临时脚本 | 仅 `_smoke.py`，无 pytest / vitest |
| 代码规范 | ❌ 无 | 无 ESLint / Prettier / mypy / ruff |
| CI/CD | ❌ 无 | 无 GitHub Actions |
| 日志 | ⚠️ 基础 | 仅 uvicorn 默认输出，无结构化日志 |
| 监控 | ❌ 无 | 无指标 / 链路追踪 |

### 7.1 CORS 配置（⚠️ P0 安全隐患）

```python
allow_origins=["*"]  +  allow_credentials=True
```

这是危险组合，生产环境必须收紧为白名单。

### 7.2 依赖版本（`backend/requirements.txt` — 8 项，全部未锁版本）

```
fastapi>=0.141.0          uvicorn[standard]>=0.34.0
sqlalchemy>=2.0.52        pydantic>=2.0
python-multipart>=0.0.9   httpx>=0.28.0
pypdf>=5.0.0              python-docx>=1.1.0
```

前端依赖：react / react-dom / react-router-dom / vite / @vitejs/plugin-react。
前端 `package.json` **无 test script**。

---

## 8. 架构约束与红线（本基线阶段）

以下约束在 V0.1 基线下**强制生效**：

1. ✅ 保留 SQLite，**不引入 PostgreSQL / Redis**
2. ✅ 不修改数据库表结构
3. ✅ 不重写现有业务模块
4. ✅ 不修改前端 UI
5. ✅ 不删除任何现有功能
6. ✅ 所有架构升级遵循「**先增加新的平台层，再逐步迁移旧业务**」

---

## 9. 相关文档

- [current-status.md](./current-status.md) — 当前状态快照
- [development.md](./development.md) — 开发规范与迁移纪律
- [ai-architecture.md](./ai-architecture.md) — 未来 AI 目标架构（七层）
- [roadmap.md](./roadmap.md) — Phase 0–13 演进路线
