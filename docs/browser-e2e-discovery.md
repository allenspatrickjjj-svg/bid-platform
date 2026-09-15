# Browser E2E Test System — Read-Only Discovery

> 状态：**Discovery 完成，无架构 blocker**（结论见 §10）
> 性质：**只读审计产物**，本次未修改任何业务代码、测试、CI、依赖。
> 依据：真实仓库 hard pointer `80a773d`（HEAD），工作树 clean，远程 == 本地（已核 `git ls-remote`）。
> 纪律约束：不得修改业务语义；不得为测试绕过 Identity / RBAC / Human Confirmation。

---

## 0. 结论速览（TL;DR）

| 决策点 | 结论 | 推荐默认方案 |
| --- | --- | --- |
| 真实浏览器测试框架 | 仓库零 Playwright/Cypress；现有资产为 **CDP 直驱本机 Chrome** | **Playwright**（新依赖，理由 §3） |
| 测试环境生命周期 | 后端 uvicorn 单端口托管 API+SPA | `webServer` 托管后端 + 预构建 `frontend/dist` |
| 数据库隔离 | 后端测试用内存 SQLite + StaticPool | E2E 用**专用临时文件 SQLite** + `BID_SKIP_DEMO=1` |
| 登录/租户/RBAC | 渲染级守卫；token 存 `localStorage.token`；租户走 URL/body 非 header | 复用真实登录接口，**不绕过**；单租户自动推断 |
| 外部 AI mock/real 分层 | `execution_mode` ∈ {internal_model, external_ai, simulated} | 默认 **simulated 降级**跑核心链路，真实 AI 走 opt-in 标签 |
| CI 浏览器运行方式 | CI 现有 4 道 job，无任何浏览器测试 | 新增独立 `browser-e2e` job，Playwright 官方 action 装浏览器 |
| 核心用户旅程 | 31 页全 `.tsx`，模块菜单 5 组 | 分层：先登录/权限/项目·招标基链，再扩作战域 |

---

## 1. 仓库现状：现有浏览器测试资产

**目录** `scripts/e2e/`（5 个 `.mjs`）：

| 文件 | 用途 |
| --- | --- |
| `browser_e2e.mjs` | CDP E2E 模板（登录 + auth guard 验证） |
| `login_debug.mjs` | 登录流程调试 |
| `retro_e2e.mjs` / `retro_click.mjs` / `retro_chain.mjs` | 复盘（Retrospective）域点击级 E2E |

**驱动方式（事实）**：CDP（Chrome DevTools Protocol）直驱本机 Chrome + `--remote-debugging-port` + Node 内置 `WebSocket`。

- `browser_e2e.mjs:9-11`：`CHROME = env.CHROME_BIN || 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'`、`PORT = env.E2E_CDP_PORT || 9877`
- `browser_e2e.mjs:90`：`` `--remote-debugging-port=${PORT}` ``
- `browser_e2e.mjs:107`：`fetch(http://127.0.0.1:PORT/json/version)`
- `browser_e2e.mjs:115`：`new WebSocket(tgt.webSocketDebuggerUrl)`（Node 22+ 内置，无第三方库）
- React 受控输入：原生 setter + `input` 事件；主内容区 `.content` 选择器

**能力边界**：这是一套**手搓 CDP harness**——自行管理 Chrome 进程生命周期、`/json/new` 建 tab、WebSocket 帧协议、CDP 域方法调用。无断言库、无自动等待、无 trace/截图/视频、无跨浏览器、无并行 worker、依赖**硬编码本机 Chrome 路径**（Windows 专用）。

**复用价值**：登录流程、`.content` 选择器、React 受控输入的 setter 技巧、retro 域的点击序列——这些**领域知识**可移植到 Playwright selector；harness 本身不建议作为 CI gate 的基座（见 §3）。

---

## 2. CI 现状

`.github/workflows/` 共 2 个 workflow、4 道 job：

### `ci.yml`（on: push master + PR）
| Job | runs-on | 关键步骤 |
| --- | --- | --- |
| `test` | ubuntu-latest | setup-python 3.13 → `pip install -r backend/requirements.txt` → `pytest tests`（含 `-W error` 严格告警）+ `compileall` |
| `test-postgres` | ubuntu-latest + service `postgres:16` | `DATABASE_URL=postgresql://bid@localhost:5432/bid` → `python pg_smoke.py` |
| `frontend-test` | ubuntu-latest | setup-node 22 → `npm ci` → `tsc --noEmit` → `vitest` |

### `docker-build.yml`（on: push master + PR）
| Job | 关键步骤 |
| --- | --- |
| `docker-build` | buildx 构建多阶段镜像 `bid-platform-api:ci` → `docker run -d -p 8000:8000 -e BID_SKIP_DEMO=1` → 轮询 `curl /api/health` 至 200 |

**关键事实**：CI **无任何浏览器测试步骤**；`ubuntu-latest` runner 不预装 Chrome（Playwright 可用 `npx playwright install --with-deps chromium` 自带浏览器与系统依赖）。docker-build 已示范「起容器 + 轮询 health」模式，可被 browser-e2e job 复用其服务启动思路。

---

## 3. 真实浏览器测试框架选型（决策点 1）

**事实**：全仓库（排除 node_modules）**零 Playwright / 零 Cypress** 依赖、配置、import。前端 devDeps 仅 react/types/vite/vitest/zustand；后端 requirements 无浏览器库。

| 候选 | 优势 | 风险/成本 |
| --- | --- | --- |
| **A. Playwright（推荐）** | 自带浏览器下载（CI 免预装）；自动等待；trace/截图/视频；跨 Chromium/Firefox/WebKit；`webServer` 托管服务；TS 原生；并行 worker | 新增 devDep + 浏览器二进制下载（CI 缓存可解） |
| B. Cypress | DX 好、调试面板强 | 单浏览器内核历史包袱；跨域/多 tab 限制；CI 浏览器同样需装 |
| C. 沿用现有 CDP harness | 零新依赖；已有 retro 资产 | 需自建断言/等待/trace/并行/跨平台；硬编码 Windows Chrome 路径不可上 ubuntu CI；维护成本高 |

**推荐：A. Playwright**。理由：CI `ubuntu-latest` 无 Chrome，Playwright 的 `install --with-deps` 是唯一自带浏览器+系统依赖的选项；`webServer` 配置可直接托管后端进程；现有 CDP 脚本的选择器/登录知识可直接迁移。这不是绕过，而是把手搓 harness 升级为工业级 runner。

**[PENDING→默认] 测试目录**：新建 `frontend/tests-e2e/`（与 `frontend/tests/` 单测隔离），Playwright 配置 `frontend/playwright.config.ts`。默认推荐，不改业务代码。

---

## 4. 测试环境生命周期（决策点 2）

**后端启动（事实）**：
- 本地：`uvicorn` 端口 **18080**；容器/compose：**8000** 单端口托管 API + `frontend/dist` SPA 回退。
- `backend/main.py` lifespan：`init_db`(Alembic) → `ensure_default_users` → `purge_expired_sessions` → `ensure_system_rbac` → flywheel demo（`BID_SKIP_DEMO=1` 可跳过）。
- CORS 环境驱动白名单。

**前端启动（事实）**：
- dev：`npm run dev` → Vite 5173，proxy `/api` → `http://127.0.0.1:18080`（`vite.config.js:10-15`，字符串简写，无 changeOrigin）。
- prod：`npm run build` → `frontend/dist`，由后端单端口托管。

**E2E 生命周期设计（推荐）**：
1. **预构建前端**：E2E 前先 `npm run build` 产出 `frontend/dist`（避免 Vite dev server 的 HMR 不确定性，与 prod 同形态）。
2. **后端单端口托管**：Playwright `webServer` 启动 `uvicorn main:app --port <e2e_port>`，后端同时服务 API + SPA。`baseURL` 指向该端口。
3. **健康门**：复用 `/api/health` 轮询（docker-build 已示范）。
4. **进程清理**：Playwright `webServer` 自动管理子进程退出；失败时保留 trace/截图。

**[PENDING→默认] 端口**：默认用独立 E2E 端口（如 18180），避免与本地 18080 冲突。默认推荐，可配。

---

## 5. 数据库隔离（决策点 3）

**后端测试隔离（事实）**：`backend/tests/conftest.py` 用内存 SQLite + `StaticPool` + monkeypatch，局部引擎变量名 `tmp_engine`；`TestClient` 通过 `app.dependency_overrides[get_db]` 注入。**这是单进程内存模式，不适合真实浏览器跨进程 E2E**（浏览器命中的是独立 uvicorn 进程）。

**E2E 数据库隔离设计（推荐）**：
- 用**专用临时文件 SQLite**（如 `BID_DATABASE_URL=sqlite:///<tmpdir>/e2e.db`），每个 E2E run 一个干净文件，run 前删除重建。
- 启动后端时注入 `BID_SKIP_DEMO=1` 跳过 flywheel demo 数据污染。
- Alembic `init_db` 在 lifespan 自动建表 → `ensure_default_users` 种子 admin/manager/member（密码 123456，dev）→ `ensure_system_rbac` 种 RBAC。
- 测试间隔离：优先**每 worker 独立 DB 文件**（Playwright 并行 worker 各自起后端实例）；次选单库 + 数据前缀隔离。

**纪律红线**：E2E 直连真实 DB 文件，**禁止** monkeypatch 业务逻辑；只用配置（env）驱动隔离，不改业务语义。

---

## 6. 登录 / 租户 / RBAC（决策点 4）

**登录（事实）**：
- `POST /api/auth/login` `{username,password}` → `{token,user,expires_at}`。
- 前端 `api.js:59-63` 登录后 `localStorage.setItem('token', token)`；`api.js:29-30` 每次请求注入 `Authorization: Bearer <token>`。
- **登录守卫是渲染级而非路由级**（`App.jsx:144-156`）：`authState !== 'ready'` 时整个 `<Routes>` 不渲染，条件渲染 `<LoginPage>` 或 `<ForceChangePassword>`。**无 `/login` 路由**；401 时 `gotoLogin()` → `window.location.href='/'`。
- 登录成功 `navigate('/')` + `onLoggedIn()` 触发 `validate()`（`authStore.validate()` 调 `api.me()`）。

**租户（事实）**：
- 前端**不主动设 `X-Tenant-ID` header**（全 src grep 无匹配）。租户经 **URL 路径 / query / body** 传递（如 `/api/tenants/${id}/enterprises`、`?tenant_id=`、body `{tenant_id:1,...}`）。
- `tenantStore.currentTenantId` 默认 `DEFAULT_TENANT_ID = 1`。
- 后端 `require_legacy_tenant` 用 `X-Tenant-ID` 或**单租户自动推断**；`legacy_tenant_access.before_flush` 自动为新 User 加 `LegacyUserMembership(role_code=member)`；demo 租户 code=`mcp-demo`。跨租户 → `LegacyTenantDenied` → 404。

**RBAC（事实）**：侧边栏 `MODULES` 按 `user?.role === 'admin'` 过滤「平台管理」组（`App.jsx:79,102`）；双身份平面 legacy `User`（HTTP 会话）+ `TenantUser`（RBAC 主体），身份桥 `LegacyUserMembership.tenant_user_id`。

**E2E 设计（推荐）**：
- **复用真实登录 UI**：Playwright 走 `page.goto('/')` → 渲染级守卫出 `<LoginPage>` → 填用户名/密码 → 提交 → 断言进入 `.content`。这是**真实用户路径，不绕过 Identity**。
- **storageState 加速**：首测登录后 `context.storageState()` 存 `localStorage.token`，后续测试复用（Playwright 标准做法，token 由真实登录产生，非伪造）。
- **租户**：单租户环境**依赖自动推断**，不显式设 header（与前端真实行为一致）；如需多租户用例，走真实 `X-Tenant-ID`，不 mock。
- **RBAC 用例**：admin 见「平台管理」菜单、member 不见——断言菜单可见性（真实 UI 差异）。

**纪律红线**：不得绕过 Human Confirmation（Phase 9.4）——AI 确认面板用例必须真实点击「确认/拒绝」，不可直接改后端状态跳过。

---

## 7. 外部 AI 的 mock / real 分层（决策点 5）

**事实**：`execution_mode ∈ {internal_model, external_ai, simulated}`；无路由/失败时降级 `simulated`（规则引擎，**不产生 fake 数据**），`degraded_strategy` 默认 `simulated`。测试 fixture 提供 `FakeProviderAdapter` / `FakeHttpTransport` 分层 mock（helpers.py）。多通道：starsea（STARSEA_API_KEY，主）+ volcark（备）。

**E2E 分层设计（推荐）**：

| 层 | 触发 | 说明 |
| --- | --- | --- |
| **L0 默认（simulated）** | 不设任何 AI 密钥 | 无密钥 → 自动降级规则引擎，可安全跑通核心链路（登录/项目/招标/评分/策略等）。**CI 默认层** |
| **L1 opt-in 真实 AI** | `E2E_REAL_AI=1` + 提供密钥 | 真实调外部 AI，验证 AI Review / Score Simulation 链路真实返回。用 Playwright `test.describe` 标签隔离，CI 设为非阻塞或定时跑 |

**纪律红线**：L0 用真实后端降级逻辑（`simulated` 是业务内置路径，非 mock）；不引入 `FakeProviderAdapter` 到 E2E 进程（那是单测注入手段）。**绝不为了让测试变绿而永久 mock AI**。

---

## 8. 核心用户旅程（分层）

**路由事实（`App.jsx:168-201`）**：31 个路由全在 `.content` 内渲染；侧边栏 `Sidebar` 用 `<button className="nav-item">` + `navigate(path)`（非 NavLink），激活态按 `location.pathname.startsWith(path)`。菜单 5 组：作战驾驶舱 / 投标作战域 / 投标业务 / 企业资产 / 平台管理（adminOnly）。

**分层（推荐，按依赖序）**：

**P0 — 最小 E2E foundation（先做）**
1. 登录（有效/无效凭证、登录后 `.content` 出现）
2. 权限（admin 见平台管理菜单、member 不见；401 自动回登录页）
3. 项目中心（`/projects` 列表渲染）+ 招标中心（`/tenders`）基本链路

**P1 — 作战域扩展**
4. Scoring（`/score-cards` ScoringWorkspace）→ 评分拆解（`/scores` ScoreCenter）
5. Strategy（`/tender-strategies` StrategyWorkspace → `/strategy` StrategyCenter）
6. Solution（`/solution-workspace`）→ 技术方案（`/schemes`）

**P2 — AI 闭环**
7. AI Review（`/ai-tasks`）
8. Score Simulation（评分仿真）
9. Human Confirmation（AI 确认面板真实点击）

**选择器策略（推荐）**：
- 优先 **role/text 语义选择器**（`getByRole('button', {name})`、菜单文本），与 TD-13 收敛后的语义类前缀（swk-/bda-/obv-/sc-/wfd- 等）配合。
- 主容器锚点 `.content`（稳定，`styles.css:149`）。
- **[PENDING→默认]** 是否给关键交互元素加 `data-testid`：默认推荐**优先用语义选择器**，仅在语义不稳定处少量补 `data-testid`（需用户确认是否允许在页面加测试属性——这属于改页面，需用户裁决）。

---

## 9. CI 浏览器运行方式（决策点 6）

**推荐设计**：新增独立 job（不动现有 4 道）。

```yaml
browser-e2e:
  runs-on: ubuntu-latest
  steps:
    - checkout
    - setup-python 3.13 + pip install -r backend/requirements.txt
    - setup-node 22 + npm ci (frontend)
    - npm run build (frontend)                 # 产出 dist
    - npx playwright install --with-deps chromium   # 自带浏览器+系统依赖
    - npm run test:e2e                          # Playwright webServer 自动起 uvicorn
    - uses: actions/upload-artifact (trace/video on failure)
```

**要点**：
- `ubuntu-latest` 无 Chrome → 必须 `playwright install --with-deps`。
- Playwright `webServer` 托管后端进程（含 `BID_SKIP_DEMO=1` + 临时 SQLite），health 轮询就绪后开测。
- 失败上传 trace/截图/视频 artifact。
- **[PENDING→默认]** 是否设为**阻塞 gate**：默认推荐先非阻塞（`continue-on-error`）观察稳定性，稳定后转阻塞。需用户裁决。

---

## 10. 架构 Blocker 评估（结论）

| 检查项 | 结果 |
| --- | --- |
| 是否需改业务语义才能测？ | **否** — 登录/租户/RBAC/AI 均有真实可测路径 |
| 是否需绕过 Identity/RBAC/Human Confirmation？ | **否** — 真实登录 + 真实菜单 + 真实确认点击 |
| 后端能否独立起服务供浏览器？ | **能** — uvicorn 单端口 + lifespan 自动建表种子 |
| 外部 AI 是否阻塞核心链路？ | **否** — `simulated` 降级是业务内置路径，可无密钥跑通 |
| CI 能否跑浏览器？ | **能** — Playwright 自带浏览器+依赖 |
| 数据库隔离是否可行？ | **能** — 临时 SQLite 文件 + env 驱动，不动业务 |

> **结论：无架构 blocker。** 可自动进入最小 E2E foundation（P0）。

---

## 11. 已明确 vs 待定（confirmed vs pending）

### 已明确（confirmed，基于事实）
- 仓库零 Playwright/Cypress；现有 CDP harness 可作选择器/登录知识来源，不作 CI 基座。
- 登录为渲染级守卫，无 `/login` 路由；token 存 `localStorage.token`；租户走 URL/body 非 header。
- 后端单端口托管 API+SPA；CI 现 4 道 job 无浏览器测试；ubuntu runner 无 Chrome。
- 外部 AI 三层 execution_mode，无密钥自动 simulated 降级。

### 待定（pending，需用户裁决 + 默认推荐）

| # | 待定项 | 默认推荐 |
| --- | --- | --- |
| P-1 | 测试目录位置 | `frontend/tests-e2e/`（与单测隔离） |
| P-2 | E2E 端口 | 18180（避开本地 18080） |
| P-3 | 是否给页面加 `data-testid` | 优先语义选择器，仅不稳定处少量补（涉改页面，**需确认**） |
| P-4 | browser-e2e job 是否设为阻塞 gate | 先非阻塞观察，稳定后转阻塞 |
| P-5 | 真实 AI 层（L1）在 CI 的触发方式 | 非阻塞 + 定时/手动触发 |
| P-6 | 并行 worker 数据库策略 | 每 worker 独立临时 SQLite 文件 |

---

## 12. 下一步（无 blocker，按裁决自动推进）

1. **（P0）** 落地最小 E2E foundation：新增 `frontend/playwright.config.ts` + `frontend/tests-e2e/`，实现登录 + 权限 + 项目/招标基链用例（L0 simulated 层）。
2. **（P0）** 新增 `browser-e2e` CI job（先非阻塞）。
3. **（P1/P2）** 逐层扩展 Scoring/Strategy/Solution/AI Review/Score Simulation/Human Confirmation。
4. 全程纪律：真实启动验证、小批次、commit + push + CI 闭环、绝不假成功、绝不永久 mock。

> 本 Discovery 为只读产物，未改动任何业务/测试/CI/依赖文件。实施前请就 §11 待定项（尤其 P-3 涉改页面、P-4 gate 策略）给出裁决；未裁决项按默认推荐推进。
