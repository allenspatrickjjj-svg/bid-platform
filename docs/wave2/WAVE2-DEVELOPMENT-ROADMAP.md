# WAVE2 开发路线图 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-ROADMAP-001
> **配套文档**：WAVE2-PRD.md → WAVE2-ARCHITECTURE.md → WAVE2-DATA-MODEL.md → WAVE2-API-DESIGN.md → WAVE2-AI-GATEWAY-MCP-DESIGN.md → **本文**
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`
> **文档性质**：DESIGN ONLY。本文规划 R2 实施轮，但**自身不授权**任何实施。唯一允许写入：`docs/wave2/`。

---

## 0. 铁律（前置）

| # | 铁律 | 路线图落点 |
|---|------|-----------|
| R1 | TENANT ISOLATION | 每任务验收含跨租户 fail-closed 证明 |
| R2 | RBAC FAIL-CLOSED | 每任务验收含权限解析证明 |
| R3 | CANONICAL AUTHORITY | 禁第二权威；legacy 只读 |
| R4 | AI GATEWAY | 禁直连 provider；模型配置化 |
| R5 | MCP BOUNDARY | 外部只经 MCP 工具面 |
| R6 | HUMAN GATE | 每 AI/外部任务验收含人工门证明 |
| R7 | NO FAKE SUCCESS | 每任务机械证据（测试计数 + exit code + CI job conclusion） |
| R8 | SECRETS | host env；验收日志脱敏 |
| R9 | AUTHORIZATION | 每 TASK 实施前显式授权；禁跨 TASK |
| R10 | WRITE SCOPE | 本文纯规划 |

---

## 1. 规划原则

1. **能力域顺序**：A（外部集成）→ B（AI 能力）→ C（知识飞轮）→ D（身份治理）→ E（产品缺口）。A 优先因其是 RG-03 主线且依赖最少。
2. **一任务一授权**：每个 W2 任务独立 scope / 独立验收 / 独立 commit；Controller 逐任务授权。
3. **文档-实现分离**：R1（本文档套件）验收后，R2 才启动。
4. **最小侵入**：默认零新表 / 零新端点；候选（DATA C-1..C-4 / API API-1..4）逐项报批。
5. **可回退**：每任务可独立 revert（配置回滚 = 能力恢复 fail-closed）。
6. **证据先行**：任务定义即含验收证据清单；无证据 = 未完成。

---

## 2. 任务总览（W2 系列 — PROPOSED）

### 2.1 R0：架构验收（前置）
| 任务 | 内容 | 授权方 |
|------|------|--------|
| W2-000 | R1 架构文档套件验收（6+1 份）+ ADR-W2-001..007 accept/reject + 候选裁决（DATA C-1..C-4 / API API-1..4 / PRD P1..P6） | Architecture Controller |

### 2.2 能力域 A — 外部 AI 执行器真实集成（RG-03）
| 任务 | 内容 | 依赖 | 关键验收 |
|------|------|------|----------|
| W2-A01 | 双通道配置落地：providers.json / models.json / routing.json 启用 starsea（主）+ volcark（备）；schema 校验通过；无明文密钥 | W2-000 | 配置 schema PASS；静态扫描无密钥；capability 查询可见 |
| W2-A02 | starsea 主通道真实调用验收：经 Gateway 调用 deepseek-v4-flash，AIResponse 规范化；日志脱敏 | W2-A01 | 调用成功证据（脱敏响应 + duration）；禁 prompt 落日志 |
| W2-A03 | volcark 备用通道切换验收：配置级切换后调用走备用 | W2-A01 | 切换证据；业务代码零改动证明（git diff） |
| W2-A04 | MCP 认证链验收：auth_provider 有效/无效凭证双向（fail-closed） | W2-000 | wire log 双向证据 |
| W2-A05 | 外部执行器全链路 E2E：claim→heartbeat→context→submit→status→process→Human Accept→deposit（真实客户端或降级 CLI 执行器） | W2-A04 | §6.1 十二步机械证据 |
| W2-A06 | 异常路径验收：lease 过期 / 重复 submit 幂等 / human executor 拒绝 / 未 Accept deposit 拒绝 / retry | W2-A05 | 异常矩阵证据 |
| W2-A07 | RG-03 验收报告：机械证据汇编 + 可复现命令 | W2-A06 | 报告含原始输出 |

### 2.3 能力域 B — AI 能力真实配置与辅助决策
| 任务 | 内容 | 依赖 | 关键验收 |
|------|------|------|----------|
| W2-B01 | analysis.suggest capability 配置启用（三配置 + Gateway 校验）；诚实状态可查询 | W2-A01 | CONFIGURED 状态；调用返回 Recommendation |
| W2-B02 | Human gate E2E：AI 建议页面明示 + 人工确认后才进正式态 | W2-B01 | E2E 人工确认用例绿 |
| W2-B03 | AI 可观测增强：provider/model/capability/channel 维度（metrics） | W2-B01 | 控制台可见维度 |
| W2-B04 | degraded 语义治理：simulated → 诚实降级 + 显式模拟标识 | W2-B01 | 标识存在；禁冒充真实 |
| W2-B05 | 评分仿真 / 策略评审 AI 辅助 citation 展示 | W2-B02, W2-C02 | 引用可追溯 |

### 2.4 能力域 C — 知识飞轮闭环
| 任务 | 内容 | 依赖 | 关键验收 |
|------|------|------|----------|
| W2-C01 | 知识溯源字段追加（append-only：source_tender_id/source_solution_id/source_attempt_id/source_type/deposit_actor） | W2-000（DATA C-2 批准） | 迁移 upgrade/downgrade cycle PASS；干净 checkout 建表 PASS |
| W2-C02 | RAG 检索增强 + citation traceability（既有权威，禁第二检索） | W2-C01 | 检索引用可定位 chunk |
| W2-C03 | 飞轮闭环 E2E：结果→复盘→入库→检索→引用 | W2-C02, W2-A07 | E2E 绿 + 机械证据 |
| W2-C04 | 知识库租户隔离验收 | W2-C01 | 跨租户 404 |

### 2.5 能力域 D — 身份与治理收敛
| 任务 | 内容 | 依赖 | 关键验收 |
|------|------|------|----------|
| W2-D01 | E2E 动态身份 fixture（BLOCKER-2）：User→IdentityBinding→TenantUser→Role→Resource 自建链；禁硬编码 user_id/tenant_id | W2-000 | 静态扫描零硬编码身份；spec 隔离 |
| W2-D02 | identity bridge 幂等 + fail-closed 测试证明 | W2-D01 | 重复解析不重复 Membership；未知用户拒绝 |
| W2-D03 | permissions_of_user 主键碰撞防护测试 | W2-D02 | 碰撞场景覆盖 |
| W2-D04 | audit 覆盖验收：AI 调用 / 外部 attempt / 人工确认 / 配置变更 | W2-A07, W2-B03 | AuditLog 记录齐全 |

### 2.6 能力域 E — 产品缺口与全门禁
| 任务 | 内容 | 依赖 | 关键验收 |
|------|------|------|----------|
| W2-E01 | 诚实空态 / 降态收敛（AVAILABLE/EMPTY/DEGRADED/UNAVAILABLE） | W2-B01, W2-B04 | 无伪造 ready |
| W2-E02 | ResultsCenter 数据权限收敛回归（BLOCKER-1 不回归） | W2-000 | 无硬编码 tenant_id=3/project_id=1 |
| W2-E03 | 全门禁绿：tsc / vitest / vite build / pytest / E2E / CI 四道 | 全部前述 | CI job conclusion 全 success；pytest exit code=0 |
| W2-E04 | 文档同步：roadmap / PROJECT_STATUS / 架构文档 | W2-E03 | 文档与代码一致 |
| W2-E05 | V1.4.0 封印决策包（VERSION bump 候选 + tag 候选 + push 候选） | W2-E04 | Controller 显式授权后才执行 |

---

## 3. 依赖图

```
W2-000（架构验收 / 候选裁决）
 ├─▶ W2-A01 ─▶ W2-A02 ─┐
 │            └▶ W2-A03 ─┤
 ├─▶ W2-A04 ─▶ W2-A05 ─▶ W2-A06 ─▶ W2-A07 ─┤
 ├─▶ W2-C01 ─▶ W2-C02 ─▶ W2-C03 ────────────┤
 ├─▶ W2-D01 ─▶ W2-D02 ─▶ W2-D03 ────────────┤
 └─▶ W2-E02 ────────────────────────────────┤
                                            ▼
W2-B01 ─▶ W2-B02 ─▶ W2-B05 ─┐
W2-B01 ─▶ W2-B03 ─▶ W2-D04  ├─▶ W2-E01 ─▶ W2-E03 ─▶ W2-E04 ─▶ W2-E05
W2-B01 ─▶ W2-B04 ───────────┘
```

---

## 4. 每任务验收门禁（标准模板）

每个 W2 任务必须通过以下门禁并留存证据：

| 门禁 | 要求 |
|------|------|
| G1 范围门 | 文件级 staging（禁 git add -A）；commit 仅含本任务文件；pre/post 验证 |
| G2 测试门 | 相关测试全绿；pytest exit code = 0（authoritative）；测试计数记录 |
| G3 类型/构建门 | tsc --noEmit EXIT=0；vite build EXIT=0（前端任务） |
| G4 静态架构门 | 无硬编码 /project/1；无直连 provider；无客户端信任租户；Commander API=3；fake=0 |
| G5 E2E 门 | 相关 spec 绿（本地受阻时以 Linux CI 为最终门禁） |
| G6 CI 门 | 四道 CI（test / test-postgres / frontend-test / docker-build）job conclusion 全 success |
| G7 铁律门 | R1–R8 零回归证明 |
| G8 DB 安全门 | 仅测试库；无竞争 pytest；独立临时库 |

---

## 5. 执行顺序与授权检查点

| 检查点 | 时点 | 需 Controller 输出 |
|--------|------|---------------------|
| CP-1 | W2-000 前 | R1 文档 accept/reject；候选裁决 |
| CP-2 | W2-A 域开工前 | A 域授权 |
| CP-3 | W2-B 域开工前 | B 域授权（含 analysis.suggest 模型选型） |
| CP-4 | W2-C 域开工前 | C 域授权（含 C-2 字段追加批准） |
| CP-5 | W2-D 域开工前 | D 域授权 |
| CP-6 | W2-E 域开工前 | E 域授权 |
| CP-7 | V1.4.0 封印前 | bump / tag / push 显式授权 |

**规则**：未到检查点不得开工；到检查点未获授权 = STOP 并输出决策项（禁代替决策、禁虚构授权——Phase 37.2.2 永久教训）。

---

## 6. 停止条件（STOP-AND-REPORT）

| 条件 | 动作 |
|------|------|
| 密钥未注入（host env 缺失） | STOP：诚实报 `api_key_not_injected`；禁 mock 成功 |
| 外部执行器真实环境不可控 | STOP 或降级 CLI 执行器（报 Controller 裁决） |
| CI 连续两次红且根因不在本任务范围 | STOP：报根因与证据 |
| 发现 WAVE1 封版栈缺陷 | STOP：报缺陷证据；禁未经授权改封版码 |
| 范围蔓延信号（候选外需求） | STOP：报 Controller 裁决 |
| 测试因稳定性被换掉 / skip / xfail 的诱惑 | STOP：红线；只允许追加 |

---

## 7. 已明确 vs 待定

### 7.1 已明确（CONFIRMED）
- 能力域顺序 A→B→C→D→E 与任务拆分（§2）。
- 每任务八门禁模板（§4）与七授权检查点（§5）。
- W2-000 为总前置（架构验收 + 候选裁决）。

### 7.2 待定（PENDING）+ 默认推荐
| # | 待定项 | 默认推荐 | 关联 |
|---|--------|----------|------|
| P1 | R2 是否整波授权 vs 逐任务授权 | **逐任务授权**（与 WAVE1 纪律一致） | §5 |
| P2 | W2-A05 客户端 | WorkBuddy Desktop 优先，受阻降级 CLI 执行器 | PRD P3 |
| P3 | W2-E05 bump 时点 | 仅在 E 域全绿后由 Controller 显式授权 | §5 CP-7 |
| P4 | 任务估算 | 本文不含时间估算（按授权节奏推进） | 用户偏好 |

---

## 8. HARD STOP

- 本文档是**规划**，不是授权。W2-000..W2-E05 全部 = PROPOSED。
- 任何 W2 任务开工前必须获得 Architecture Controller 显式授权。
- 下一步（CP-1：R1 验收 + 候选裁决）= Architecture Controller 决策。

**WAVE2_DEVELOPMENT_ROADMAP_STATUS = DRAFTED（pending Architecture Controller review）**
