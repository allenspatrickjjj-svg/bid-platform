# 开发规范 — 投标作战一张图

> 本文件是**强制约束**。任何架构升级、功能开发、重构都必须遵守。
> 违反「七项禁止」的改动，视为不可接受。

---

## 1. 最高原则

> ### 先增加新的平台层，再逐步迁移旧业务。

现阶段目标不是"继续做一个投标软件"，而是把现有投标系统
**渐进式升级为「AI Platform Core + 投标业务应用」**。

现有全部业务功能已冻结为 **V0.1 基线**，受本规范保护。

---

## 2. 七项禁止（红线）

| # | 禁止行为 | 正确做法 |
| --- | --- | --- |
| 1 | ❌ **直接重写 `llm.py`** | ✅ 新建 `ai/adapters/`，让 `llm.py` 内部逐步改为调用 Adapter，对外签名不变 |
| 2 | ❌ **直接重写所有 AI 调用** | ✅ 3 处调用点（`biddoc.py:248`、`ai.py:148`、`ai.py:214`）**逐个切换**，切一个验一个 |
| 3 | ❌ **直接修改所有业务 Router** | ✅ 一次只改一个 Router，改完立即回归 |
| 4 | ❌ **一次性替换数据库** | ✅ 先 Alembic 基线迁移 → 双写验证 → 灰度切换 → 保留回滚 |
| 5 | ❌ **一次性重构整个 backend** | ✅ 按 Phase 分层推进，每层独立可验证 |
| 6 | ❌ **一次性修改整个 frontend** | ✅ 按页面 / 模块渐进，前端 UI 在基线阶段冻结 |
| 7 | ❌ **为架构升级推倒重写** | ✅ 新增优先于修改；旧代码确认无引用后才可移除 |

---

## 3. 迁移范式

### 3.1 标准演进路径

```
旧：业务 Router ──────────────► llm.chat_json()
                                       │
新：业务 Router ─► AI Service ─► AI Gateway ─► Model Router
                                                    │
                                       Provider Registry ─► Provider Adapter ─► 模型 API
```

### 3.2 每个 Phase 的四步法

| 步骤 | 动作 | 验收 |
| --- | --- | --- |
| **1. 新增** | 在 `backend/ai/` 下新增层/文件 | 新代码可被独立导入，不影响旧路径 |
| **2. 接入** | 让旧代码内部调用新层（**对外签名不变**） | 旧调用方零感知 |
| **3. 验证** | 跑冒烟 + 对比改造前后行为 | 行为完全一致 |
| **4. 收口** | 确认无引用后，标记旧代码 deprecated | 有明确移除计划 |

### 3.3 铁律

> **迁移过程中，旧功能必须继续运行。**
> 任何时刻都不允许存在"改到一半、新旧都不可用"的中间态。

---

## 4. 受保护的核心业务文件

以下文件承载核心业务逻辑，**不得随意重构**。确需修改必须说明原因并最小化改动范围。

| 文件 | 行数 | 保护理由 |
| --- | --- | --- |
| `backend/routers/crud.py` | 413 | **通用 CRUD + 业务联动重算 + CSV 导入导出**，业务价值最高 |
| `backend/models.py` | 189 | 12 张表的数据契约，改一处牵全身 |
| `backend/seed.py` | 184 | 业务种子数据 + `ensure_default_users()` |
| `backend/routers/biddoc.py` | 279 | 招标文件解析（含 1 处 AI 调用） |
| `backend/routers/ai.py` | 242 | AI 能力路由（含 2 处 AI 调用） |
| `backend/routers/search.py` | 123 | 全局跨项目检索 |
| `backend/auth.py` | 99 | 认证与权限基础设施 |
| `backend/database.py` | 51 | 数据库连接与 `ensure_columns()` |
| `backend/docparse.py` | 71 | PDF / DOCX 文档解析 |
| `frontend/src/App.jsx` | 179 | 前端路由与登录态门控 |
| `frontend/src/api.js` | 103 | 前端 API 统一封装 |
| `frontend/src/components.jsx` | 364 | 共享组件 + AI 设置弹窗 |

### 4.1 业务联动重算逻辑（**最高保护等级**）

`crud.py` 中三个派生字段重算函数是平台核心资产：

```python
_recalc_scores()      # L53  → project.estimated_score
_recalc_cost()        # L57  → cost_quotes.gross_profit / gross_margin
_recalc_completion()  # L71  → project.completion
_sync_project()       # L88  → 统一分派入口
```

**任何情况下不得破坏这四条链路的触发时机与计算结果。**

### 4.2 AI 双通道回退（**必须保留**）

```
engine = "llm"        →  真实大模型
engine = "simulated"  →  规则化模拟（兜底，不抛 500）
```

该机制保证 AI 故障时业务不中断，是系统的可用性基石。
目标架构中应升级为 Gateway 的 **Fallback 策略**，而非删除。

---

## 5. 可清理 / 临时文件

| 文件 | 行数 | 性质 | 建议 |
| --- | --- | --- | --- |
| `backend/_smoke.py` | 49 | 写接口冒烟测试脚本（TestClient） | Phase 0 后移入 `tests/` 或删除 |
| `backend/_fake_llm_server.py` | 66 | 假 OpenAI 兼容服务，用于验证真实调用分支 | Phase 1 后可复用为测试 fixture，否则删除 |

> 二者均已误提交进 Git。清理前需确认无引用。
> 约定：**下划线前缀 `_*.py` = 临时/实验文件，不得被业务代码 import。**

---

## 6. 基线冻结约束（V0.1）

以下约束在基线阶段及 Phase 1–4 **强制生效**：

| # | 约束 |
| --- | --- |
| 1 | 不修改核心业务逻辑 |
| 2 | 不修改数据库表结构 |
| 3 | 不替换 SQLite |
| 4 | 不引入 PostgreSQL |
| 5 | 不引入 Redis |
| 6 | 不修改前端 UI |
| 7 | 不重写现有业务模块 |
| 8 | 不删除现有功能 |

---

## 7. 开发工作流

### 7.1 环境

```bash
# Python（Windows venv 用 Scripts/，不是 bin/）
C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe

# 后端启动（端口 18080，注意 cwd 必须是 backend/）
cd backend && uvicorn main:app --host 127.0.0.1 --port 18080

# 前端开发
cd frontend && npm run dev      # 5173，/api 代理到 18080

# 前端构建（产物由 FastAPI 托管，单端口 18080 访问）
cd frontend && npm run build
```

> ⚠️ 端口 18080 而非 8123 —— 8123 被系统占用，属历史遗留，勿改。

### 7.2 Git 规范

| 类型 | 前缀 | 示例 |
| --- | --- | --- |
| 基线/工程 | `chore:` | `chore: establish bid-platform v0.1 baseline` |
| 新功能 | `feat:` | `feat: add openai_compat provider adapter` |
| 缺陷修复 | `fix:` | `fix: crud recalc completion when task deleted` |
| 文档 | `docs:` | `docs: add ai-architecture.md` |
| 重构 | `refactor:` | `refactor: route llm.py through ai.gateway` |
| 测试 | `test:` | `test: add smoke tests for crud write endpoints` |

**提交纪律**：
- 一个提交只做一件事
- 提交前确认 `git status` 无意外文件
- **发现用户未完成的修改：不覆盖、不删除、不自动回滚，只报告**
- **发现 Git 配置 / 远程 / 历史问题：只报告，不擅自处理**

### 7.3 已忽略文件（`.gitignore`）

```
*.db                 # 数据库
llm_config.json      # 含 API Key
node_modules/  frontend/dist/
__pycache__/  _test_*.py
```

> **严禁**将 API Key、密码、Token 写入任何文件，或在对话/文档中输出。

---

## 8. 代码约定

### 8.1 后端

| 项 | 约定 |
| --- | --- |
| 语言 | Python 3.13，无类型注解强制要求（现状：部分有） |
| ORM | SQLAlchemy 2.0，会话经 `get_db` 依赖注入 |
| 路由 | 按业务域拆分 Router，前缀统一 `/api/<domain>` |
| 权限 | 写操作必须挂 `require_write`；管理配置挂 `require_admin` |
| 异常 | 业务防呆用 `HTTPException(400)`，权限用 `403`，认证失败用 `401` |
| 序列化 | 统一走 `database.serialize()` |
| 新模块 | 平台能力放 `backend/ai/`，业务放 `backend/routers/`，**不得混放** |

### 8.2 前端

| 项 | 约定 |
| --- | --- |
| 语言 | **纯 JavaScript / JSX**（暂不引入 TypeScript） |
| 状态 | 组件内 `useState` / `useEffect`，暂不引入状态库 |
| 样式 | 手写 `styles.css`，CSS 变量为主 |
| 请求 | **所有请求必须走 `api.js` 封装**，禁止裸 `fetch` |
| 新页面 | 在 `pages/` 下新建，并在 `App.jsx` 的 `MODULES` + `Route` 注册 |

### 8.3 命名规范（V1.0 权威）

| 场景 | 使用 |
| --- | --- |
| 登录页主标题 / 浏览器标签 / API title / 文档标题 | 投标作战管控大数据一张图平台 |
| 侧边栏品牌区 / 面包屑 / 导航 | 投标作战一张图 |
| 副标题 / 一句话介绍 | 企业级投标全过程智能作战与数据资产平台 |
| 所有 AI 能力对外表述 | 企业投标智能中枢 |
| Logo 用字 | 一张图 |

**已废弃命名（禁止再出现）**：
- ❌ AI 投标作战管理平台 / AI 投标作战平台
- ❌ Bidding Ops Platform / Bidding Operations Platform
- ❌ 任何英文副标题

---

## 9. 变更检查清单

每次改动前逐项确认：

- [ ] 是否触碰了受保护文件（§4）？→ 若是，说明原因并最小化范围
- [ ] 是否违反七项禁止（§2）？
- [ ] 是否破坏业务联动重算（§4.1）？
- [ ] 是否破坏 AI 双通道回退（§4.2）？
- [ ] 是否修改了数据库结构（§6 禁止）？
- [ ] 是否修改了前端 UI（§6 禁止）？
- [ ] 是否泄露敏感信息（API Key / 密码 / Token）？
- [ ] 是否有对应的 Git 提交与回归验证？
- [ ] 旧功能在改动后是否仍完整可用？

---

## 10. 文档维护

| 文件 | 维护时机 |
| --- | --- |
| `architecture.md` | 架构发生实际变化时更新 |
| `current-status.md` | 每个 Phase 开始与结束时更新 |
| `roadmap.md` | 阶段状态变化时更新 |
| `ai-architecture.md` | AI 层设计调整时更新 |
| `development.md` | 规范新增或修订时更新 |

> 文档与代码不一致时，**先修文档再改代码**。
