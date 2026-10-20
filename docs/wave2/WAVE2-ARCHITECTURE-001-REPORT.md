# WAVE2 架构设计任务报告 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **报告编号**：WAVE2-ARCH-REPORT-001
> **任务**：TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1（恢复执行被权限阻断的 WAVE2 架构设计任务）
> **角色**：ACTIVE_WRITER（设计轮）
> **模式**：DESIGN ONLY — 禁 implementation / migration / commit / push / tag / deployment / memory writes

---

## 1. 任务标识与范围

| 项 | 值 |
|----|----|
| 任务 ID | TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1 |
| 基线锁定（Expected） | `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27` |
| 基线锁定（Actual） | `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27` ✅ MATCH |
| 分支 | `master` |
| 唯一允许写入 | `docs/wave2/` |
| 目标版本 | V1.4.0（WAVE2），基于 WAVE1 = v1.2.0 SEALED |

---

## 2. 基线锁定证据（机械）

| 检查 | 命令 | 结果 |
|------|------|------|
| HEAD 匹配 | `git rev-parse HEAD` | `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27` ✅ |
| 分支 | `git branch --show-current` | `master` ✅ |
| 无 tracked 修改 | `git status --short`（过滤 `??`） | 空 ✅（任务前后各验证一次） |
| 新文件仅限 docs/wave2/ | `git status --short docs/wave2/` | `?? docs/wave2/`（6 个新文档，全部 untracked）✅ |
| VERSION 未动 | `cat VERSION` | `1.2.0`（未 bump）✅ |
| 无 commit / push / tag | 会话内未执行任何写仓库操作 | ✅（无 `git commit` / `git push` / `git tag` 调用） |

---

## 3. 事实锚定（架构文档非臆测 — 代码库实测）

| # | 锚定事实 | 证据来源 |
|---|----------|----------|
| F1 | VERSION = 1.2.0（WAVE1 封版） | `VERSION` |
| F2 | 60+ 实体单文件模型，十一域 | `grep "^class " backend/models.py` |
| F3 | AI 栈六件套（gateway/protocols/provider_registry/model_registry/router/service） | `ls backend/ai/` |
| F4 | Adapter 四件套硬边界（唯一网络出口 / env: Secret / 按 adapter 分派 / base_url 防 SSRF） | `backend/ai/adapters/*.py` |
| F5 | Provider 配置化 + schema + api_key_ref=env: 禁明文 | `packages/config/` |
| F6 | MCP = JSON-RPC 2.0 over stdio；initialize→tools/list→tools/call；auth_provider 可注入 | `backend/mcp_transport.py` |
| F7 | MCP 工具面 = 18 个（7 数据获取 + 2 结果提交 + 10 执行器生命周期） | `TOOLS` 注册表实测 |
| F8 | Canonical V11 = 10 端点，`_tenant`（resolve_tenant_for_user）+ `_project`（require_biz_project）服务端解析，跨租户 404 | `backend/routers/v11.py` |
| F9 | 外部派发 = 8 端点；`_deny_human_executor` 拒绝人类执行器 | `backend/routers/external_dispatch.py` |
| F10 | ExternalExecutionAttempt 已含 lease/heartbeat/idempotency_key/submission_digest/failure | `backend/models.py:1463` |
| F11 | CanonicalEntityLink 硬约束（UNIQUE scope / CHECK link_source / derived 必填 evidence / voided 软失效） | `backend/models.py:1501` |
| F12 | LegacyUserMembership 身份桥（UNIQUE tenant_user_id / 复合 FK / CHECK role_code='member'）+ IdentityBindingEvent append-only | `backend/models.py:48/81` |
| F13 | routing.json 能力→primary/fallback/degraded 形态；task_scope.allow_database_access/allow_sql 恒 false | `packages/config/routing.json` |
| F14 | 前端 ~40 页 + api.js 统一边界 + commanderContract.ts | `ls frontend/src/pages/` |
| F15 | 前端 api.js `listBidResults(projectId, tenantId=defaultTenant())`；BLOCKER-1 已修（页面传 undefined，服务端解析） | `frontend/src/api.js:340` |

---

## 4. 产出物清单（6+1，全部位于 `docs/wave2/`）

| # | 文件 | 字节 | 核心内容 |
|---|------|------|----------|
| 1 | `docs/wave2/WAVE2-PRD.md` | 23,090 | 铁律 R1–R10；WAVE1 事实底座 F1–F14；愿景三跃迁；目标 G1–G7 / 非目标 N1–N8；能力域 A–E；US-A1..E2；验收总表；风险 K1–K6；CONFIRMED C1–C7 / PENDING P1–P6（含默认推荐） |
| 2 | `docs/wave2/WAVE2-ARCHITECTURE.md` | 20,991 | 铁律；设计原则；L0–L7 分层拓扑；组件清单（WAVE1 状态→WAVE2 动作）；ADR-W2-001..007；集成拓扑（MCP/Gateway/双通道）；数据流三链路；信任域 T0–T3 与攻击面防护；可观测；部署；演进 S1–S7 |
| 3 | `docs/wave2/WAVE2-DATA-MODEL.md` | 15,797 | 建模原则；十一域实体清单（含实测字段/约束）；候选 C-1..C-4（PENDING）；四条关键实体关系链；租户隔离 T1–T5；迁移 M1–M6；不变量 I1–I8 |
| 4 | `docs/wave2/WAVE2-API-DESIGN.md` | 11,859 | 设计原则；API 面盘点（V11×10 / dispatch×8 / flywheel×5 / commander×3 / MCP×18）；通用契约（含 404 钩子映射排障注记）；候选 API-1..4；MCP/HTTP 边界；版本化 V1–V5 |
| 5 | `docs/wave2/WAVE2-AI-GATEWAY-MCP-DESIGN.md` | 14,664 | AI 栈盘点（零重构对象）；MCP 18 工具三类 + attempt 状态机；双通道目标配置（starsea 主 / volcark 备）；auth_provider 模型；RG-03 十二步验收证据清单 + 退出门 G-A1..G-A5；Human gate H1–H5；诚实降级矩阵；验收环境 E1–E5 |
| 6 | `docs/wave2/WAVE2-DEVELOPMENT-ROADMAP.md` | 10,527 | 规划原则；W2-000 + A(7) + B(5) + C(4) + D(4) + E(5) 任务拆分；依赖图；八门禁模板；七授权检查点 CP-1..CP-7；停止条件 |
| 7 | `docs/wave2/WAVE2-ARCHITECTURE-001-REPORT.md` | 本文件 | 任务报告与状态输出 |

---

## 5. 关键架构决策摘要（PROPOSED — 待 Controller 逐条裁决）

| ADR | 决策 | 备选（已拒绝） |
|-----|------|----------------|
| W2-001 | WAVE2 不做 AI 栈重构，只做配置与验收 | 重构 Gateway 支持 streaming/retry（稳定性优先） |
| W2-002 | 外部执行器唯一入口 = MCP 工具面 | 开放内部 HTTP API |
| W2-003 | 双通道路由 = 配置级切换 | 代码级通道判断 |
| W2-004 | AI 能力启用 = capability 配置化 | per-call 绕过 / 业务特判 |
| W2-005 | 知识飞轮强化 = 溯源字段追加 | 新建向量库 / 第二检索权威 |
| W2-006 | E2E 身份动态化 = fixture 化 | spec 硬编码 user_id |
| W2-007 | WAVE2 文档先行（R1），实施后置（R2） | 边设计边实施 |

---

## 6. 不变式保持证明

| 不变式 | 保持方式 | 证据 |
|--------|----------|------|
| Tenant Isolation | 全部设计文档以 R1 铁律前置；API/MCP 设计均以服务端解析为唯一信任源 | 6 份文档铁律表 + §3 契约 |
| RBAC / 身份桥 | DATA-MODEL §2.1 复述桥约束与碰撞风险；ROADMAP W2-D02/D03 专测 | 文档 §2.1 / 任务定义 |
| Canonical Authority | 禁第二权威入铁律 R3；知识禁第二检索（W2-005）；legacy 只读 | 铁律表 + ADR-W2-005 |
| AI Gateway 抽象 | 零重构对象明示；禁直连 / 禁硬编码模型入铁律 R4 | ARCH §2/§3 + AIMCP §2 |
| MCP 边界 | 外部唯一入口；18 工具 schema 稳定；禁代理任意端点 | AIMCP §3/§5 + API §5 |
| Human Gate | H1–H5 + deposit 前置 Human Accept（WAVE1 实测约束保持） | AIMCP §7 |
| No Fake Success | RG-03 退出门全机械证据；degraded 诚实化（P1 待裁） | AIMCP §6.3/§8 |
| Secrets 纪律 | api_key_ref=env:；验收日志脱敏；禁明文入模型 | 铁律 R8 + AIMCP §10 |

---

## 7. 已明确 vs 待定（汇总 + 默认推荐）

### 7.1 已明确（CONFIRMED）
- 基线锁定（§2）与事实锚定（§3）全部机械验证通过。
- WAVE2 = V1.4.0，五能力域（A 外部集成 / B AI 能力 / C 知识飞轮 / D 身份治理 / E 产品缺口），R1 文档先行。
- 双通道：starsea 主（starseaapi.com/v1）+ volcark 备（方舟 Agent Plan），配置级切换。
- 七条 ADR + 26 个 W2 任务 + 八门禁 + 七检查点规划就绪。
- 本任务纯文档：零 implementation / 零 migration / 零 commit / 零 push / 零 tag / 零 memory write。

### 7.2 待定（PENDING）— 需 Architecture Controller 裁决

| # | 待定项 | 默认推荐 | 出处 |
|---|--------|----------|------|
| P1 | R2 授权粒度 | 逐任务授权 | ROADMAP P1 |
| P2 | R2 开启时点 | R1 验收后立即开 A 域 | PRD P1 |
| P3 | analysis.suggest 模型选型 | starsea 主通道 deepseek-v4-flash（已验证） | PRD P2 |
| P4 | 外部执行器验收客户端 | WorkBuddy Desktop 优先；受阻降级脚本化 CLI 执行器 | PRD P3 |
| P5 | 知识溯源字段（DATA C-2） | 批准（append-only 可空列，飞轮硬需求） | DATA P2 |
| P6 | AI provider 维度（DATA C-3） | 经 ai_metrics 维度实现，不增 AITrace 列 | DATA P3 |
| P7 | 执行器注册表（DATA C-1 / API-4） | 不新增；get_executor_contract 契约即注册 | DATA P1 |
| P8 | 能力状态查询（API-1）/ 通道健康（API-2）/ attempt 审计（API-3） | 全部批准（轻量只读，「不伪造 ready」基础设施） | API P1–P3 |
| P9 | degraded=simulated 语义 | 收敛为诚实降级 + 显式模拟标识；simulated 仅测试/演示显式开 | AIMCP P1 |
| P10 | V1.4.0 bump / tag / push | E 域全绿后 Controller 显式授权才执行 | ROADMAP CP-7 |
| P11 | BLOCKER-2（E2E 动态身份）是否入 WAVE2 | 纳入（能力域 D，E2E 全绿前置） | PRD P5 |
| P12 | pgvector 升级 | 不升级（既有 RAG 权威上强化闭环） | PRD P4 |

---

## 8. 边界遵守声明（HARD STOP 遵守证明）

| 禁止项 | 状态 |
|--------|------|
| implementation | ✅ 未发生（仅 Write 6+1 个 .md） |
| migration | ✅ 未发生 |
| commit | ✅ 未执行 `git commit` |
| push | ✅ 未执行 `git push` |
| tag | ✅ 未执行 `git tag` |
| deployment | ✅ 未发生 |
| VERSION bump | ✅ VERSION 仍为 1.2.0 |
| memory writes | ✅ 未写任何 memory 文件 |
| 写入范围外文件 | ✅ `git status` 证明仅 `docs/wave2/` untracked |

---

## 9. 下一步（待授权）

1. **CP-1**：Architecture Controller 对 R1 文档套件 accept/reject + ADR-W2-001..007 逐条裁决 + P1–P12 候选裁决。
2. CP-1 通过后：按 ROADMAP CP-2 授权能力域 A 开工（W2-A01 起）。

---

## 10. 最终状态输出

```
WAVE2_ARCHITECTURE_STATUS = COMPLETED
```

依据：基线锁定通过（HEAD/branch/无 tracked 修改三验）；6+1 份文档全部生成于唯一允许路径 `docs/wave2/`；全部禁止项零违反（§8 逐项证明）；待定项已结构化汇总并附默认推荐（§7.2），无悬空决策。

**HARD STOP：本任务到此结束。R2 实施轮开启前必须获得 Architecture Controller 显式授权（CP-1 / CP-2）。**
