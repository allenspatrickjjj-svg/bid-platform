# Proposed Task Roadmap Baseline — 投标作战管控大数据一张图平台

> 本文档是 `bid-platform` 的 **Proposed Task Roadmap Baseline（拟定任务路线基线）**，供 TASK-007+ 开发使用。
>
> **性质声明**：本文档描述的 TASK-007 ~ TASK-027 均为 **Proposed（拟定）**，不是已经存在的历史实现。任何 TASK 只有在通过人工验收并 commit 之后，才会在 `PROJECT_CONTEXT.md` 中登记为 ACCEPTED/IMPLEMENTED。
>
> 最后更新：2026-09-04

---

## 一、Historical Baseline（不可修改的历史事实）

以下内容为已确认的历史基线，**冻结不可修改**：

```text
TASK-001  Architecture Baseline
TASK-002  Provider / Model Registry
TASK-003  AI Gateway Core
TASK-004  Model Router Core
TASK-005  Provider Adapter Runtime
TASK-006  Business AI Service Bridge
```

当前 HEAD：

```text
396d087 feat: add business ai service
```

TASK-006 验收结论：

```text
ACCEPTED / PASS
```

历史验证结果：

```text
222 passed
0 failed
0 error
0 skipped
```

---

## 二、架构红线（必须保持）

### AI 主链

```text
Business
→ Agent
→ AI Gateway
→ Model Router
→ Provider Registry
→ Model Registry
→ Provider Adapter
→ External Model
```

### 组件职责铁律

```text
Provider ≠ Model

Router = Decide

Gateway = Orchestrate

Adapter = Execute
```

### 禁止项

```text
Business → Provider SDK
Business → External Model
Router → HTTP
Gateway → Provider SDK
Business → Model SDK
```

Provider / Model 不得硬编码。

---

## 三、External AI Execution 架构

```text
Tender Platform
→ AI Task Package
→ MCP
→ External AI Executor
→ Result
→ AI Review
→ Score Simulation
→ Human Confirmation
```

WorkBuddy 是：

```text
External AI Executor
```

不是核心业务模块。

### WorkBuddy 访问边界

```text
WorkBuddy
→ MCP Server
→ Authentication
→ Authorization
→ Task Scope
→ Business Service
→ Database
```

### 禁止项

```text
WorkBuddy → Database
WorkBuddy → arbitrary SQL
WorkBuddy → bypass MCP
MCP → arbitrary SQL
```

---

## 四、Proposed Task Roadmap

### Phase A — Platform Foundation

#### TASK-007 — Tenant / Organization Foundation

目标：

- Tenant
- Organization
- User
- Membership
- Resource Ownership
- Tenant Data Isolation

#### TASK-008 — RBAC / Authorization

目标：

- Role
- Permission
- Resource Authorization
- Tenant Isolation
- System-level platform_admin 隔离

特别记录：租户自定义角色即使与 `platform_admin` 同名 / 同 code，也不能获得系统级权限。

---

### Phase B — AI Runtime

#### TASK-009 — Agent Runtime

建立：

- Agent Registry
- Agent Definition
- Agent Capability
- Agent Runtime
- Agent Execution Context

第一阶段只建立 Runtime，不一次性实现所有业务 Agent。

#### TASK-010 — Context Runtime

建立统一：

```text
Context Package
```

可包含：

- Tenant Context
- Project Context
- Tender Context
- Score Context
- Strategy Context
- Product Context
- Knowledge Context

#### TASK-011 — RAG Foundation

建立：

```text
Knowledge Base
→ Document
→ Chunk
→ Embedding
→ Retrieval
→ Permission Filter
→ Context
```

必须：

```text
Permission Filter
→ Retrieval Context
```

不能让 AI 自己决定用户是否有权访问知识。

#### TASK-012 — Workflow / AI Job Core

建立统一：

```text
AI Job
```

状态至少支持：

```text
pending
running
completed
failed
cancelled
awaiting_review
```

---

### Phase C — Tender Business Domain

#### TASK-013 — Enterprise / Project Domain

建立：

- Enterprise
- Organization
- Project
- ProjectMember

#### TASK-014 — Tender / Document Domain

建立：

- Tender
- TenderDocument
- TenderSection
- Requirement
- Deadline

#### TASK-015 — Scoring System

建立：

- ScoreCard
- ScoreItem
- Requirement
- Evidence
- Weight

实现：

```text
招标文件
→ 评分项
→ 得分条件
→ 证明材料
```

#### TASK-016 — Tender Strategy

建立：

- Opportunity
- Risk
- Strength
- Weakness
- Strategy
- Competitive Strategy

#### TASK-017 — Solution Workspace

建立：

```text
Solution
├── Chapter
├── Section
├── Requirement Mapping
├── Evidence
├── AI Draft
├── Human Edit
└── Version
```

---

### Phase D — AI Tender Operations

#### TASK-018 — AI Tender Operations Loop

建立：

```text
Project
→ Tender Analysis
→ Scoring Breakdown
→ Risk Identification
→ Capability Matching
→ Tender Strategy
→ Solution Generation
→ Human Editing
→ AI Optimization
→ AI Review
```

支持循环：

```text
Generate
→ Edit
→ Optimize
→ Review
→ Score Simulation
→ Re-optimize
```

#### TASK-019 — AI Review

至少支持：

- 招标要求覆盖率
- 评分项覆盖率
- 技术参数符合度
- 方案完整性
- 前后矛盾
- 缺项
- 风险
- 禁限项
- 格式要求
- 商务要求

结构化输出：

```text
ReviewResult
├── severity
├── category
├── location
├── requirement
├── evidence
├── suggestion
└── status
```

#### TASK-020 — Score Simulation

建立：

```text
方案
→ AI Score
→ Loss Items
→ Risk Items
→ Improvement
→ Re-score
```

输出：

- 预计得分
- 得分区间
- 失分项
- 高风险项
- 提升建议

---

### Phase E — External AI Execution

#### TASK-021 — AI Task Package

建立：

```text
AI Task Package
```

核心字段方向：

```text
task_id
tenant_id
project_id
agent
objective
allowed_context
input
constraints
output_schema
```

注意：Task Package 不是数据库 dump。只能包含该 AI Task 被授权使用的上下文。

#### TASK-022 — MCP Server

建立：

```text
Authentication
Authorization
Task Scope
MCP Tools
Business Service Boundary
```

第一阶段工具方向：

```text
get_task_package()
get_project_context()
get_score_items()
get_strategy()
get_products()
get_indicators()
get_knowledge_context()
submit_result()
update_job_status()
```

禁止任意 SQL。

#### TASK-023 — WorkBuddy External Executor

实现：

```text
Platform
→ AI Task
→ WorkBuddy
→ MCP
→ Authorized Context
→ AI Execution
```

目标：平台与 WorkBuddy 之间不再依赖人工复制粘贴。

#### TASK-024 — External Result Pipeline

实现：

```text
WorkBuddy
→ submit_result
→ AI Job
→ Result
→ AI Review
→ Score Simulation
→ Human Review
→ Accept / Reject / Revise
```

必须区分：

```text
AI Recommendation
≠
Final Version
```

最终版本必须经过人工确认。

---

### Phase F — Tender Flywheel

#### TASK-025 — Tender Operations Flywheel

建立：

```text
Project Opportunity
→ Tender Analysis
→ Strategy
→ Solution
→ AI Execution
→ AI Review
→ Score Simulation
→ Human Confirmation
→ Tender
→ Result
→ Retrospective
→ Knowledge
```

形成：

```text
更多项目
→ 更多企业知识
→ 更强 Context
→ 更好的策略
→ 更好的方案
→ 更高的中标能力
```

---

### Phase G — Production

#### TASK-026 — Observability / Audit / Cost

包括：

- AI Trace
- Request ID
- Trace ID
- Agent Execution
- Token Usage
- Cost
- Latency
- Provider
- Model
- Failure
- Audit Log

必须能够追溯：

```text
谁
→ 在什么项目
→ 使用哪个 Agent
→ 调用了哪个 Model / Provider
→ 产生什么 AI 结果
→ 谁修改
→ 谁最终确认
```

#### TASK-027 — Production / SaaS

方向：

- Docker
- PostgreSQL
- Redis
- Worker
- Object Storage
- Reverse Proxy
- CI/CD
- Environment Management
- Health Check
- Backup
- Monitoring
- Cloud Deployment

---

## 五、任务依赖

```text
TASK-006
   ↓
TASK-007
   ↓
TASK-008
   ├──→ TASK-009
   │       ↓
   │    TASK-010
   │       ↓
   │    TASK-011
   │       ↓
   │    TASK-012
   │
   └──→ TASK-013
           ↓
        TASK-014
           ↓
        TASK-015
           ↓
        TASK-016
           ↓
        TASK-017
           ↓
        TASK-018
           ├──→ TASK-019
           └──→ TASK-020
                    ↓
                 TASK-021
                    ↓
                 TASK-022
                    ↓
                 TASK-023
                    ↓
                 TASK-024
                    ↓
                 TASK-025
                    ↓
                 TASK-026
                    ↓
                 TASK-027
```

---

## 六、WorkBuddy Autonomous Execution Policy

### WorkBuddy 可以自主处理

- 普通代码实现
- 单元测试
- 集成测试
- 普通 Bug
- 普通重构
- 类型错误
- 语法错误
- 普通 Docker 问题
- 普通依赖问题
- 普通 API 问题
- 当前 TASK 范围内的测试补充

### 必须 STOP

遇到以下任何情况：

```text
Architecture Boundary Change
Tenant Model Change
RBAC Model Change
AI Main Chain Change
Provider / Model Boundary Change
Gateway / Router / Adapter Boundary Change
Agent Architecture Change
MCP Security Boundary Change
WorkBuddy Direct DB Access
Task Scope Bypass
TASK Dependency Change
TASK Renumbering
Future TASK Early Implementation
Deletion of Existing Architecture
```

必须输出：

```text
ARCHITECTURE BLOCKER
```

停止修改，等待人工 / 架构裁决。

---

## 七、历史 TASK 与新路线的边界

```text
TASK-001 ~ TASK-006
= Historical Confirmed Baseline

TASK-007 ~ TASK-027
= Proposed Baseline
```

不能写成「历史已经存在」。

尤其：

```text
611652d
```

不属于本项目。其他项目的 TASK-005 ~ TASK-028 不得继承。
