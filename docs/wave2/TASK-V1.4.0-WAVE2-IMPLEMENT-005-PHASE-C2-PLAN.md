# TASK-V1.4.0-WAVE2-IMPLEMENT-005: Phase C-2 Agent Execution Runtime Implementation Plan

## 基线确认
- **Git HEAD**: fc732ed (WAVE2 Phase B 安全验收通过 + Phase C-1 MCP Runtime 完成)
- **WAVE1**: 已彻底封版（`backend/ai/` 未修改）
- **Phase C-1**: MCP Runtime Foundation 完成（Tool Registry、Executor、API 端点）
- **核心架构铁律**: 强制执行 Tenant Isolation、Canonical Authority、AI Gateway Boundary、Human Gate 等所有规则

---

## 目标
实现 **Phase C-2 Agent Execution Runtime**，在已完成的 MCP Runtime Foundation 基础上，构建受控 Agent 执行生命周期，包含：
1. Agent Definition：智能体定义与配置
2. Task Planner：任务规划与分解
3. Context Builder：项目上下文聚合（只读）
4. Tool Selector：MCP Tool 选择与路由
5. Execution Runner：任务执行与状态管理
6. Result Collector：结果聚合与审计
7. Human Gate：AI 输出人工审核强制闸门

---

## 开发范围（严格限定）
### 允许修改的目录
- `backend/agent_runtime/`（新建目录，Phase C-2 核心实现）
- `backend/tests/agent_runtime/`（新增测试用例）
- `backend/routers/`（新增 Agent 相关 API 端点）
- `backend/models.py`（仅新增 Agent 相关表，不得修改 WAVE1 已存在字段）
- `backend/alembic/versions/`（新增 Agent 相关迁移，不得修改历史迁移）
- `docs/wave2/`（新增 Phase C 文档）

### 禁止修改的文件（HARD RULE）
- ❌ `backend/ai/`（WAVE1 封版代码，绝对禁止修改）
- ❌ `backend/mcp_runtime/`（Phase C-1 已完成，仅扩展不修改核心逻辑）
- ❌ 历史 Alembic migration 文件（仅新增 migration）
- ❌ 业务核心模型（Project/Tender/BidResult 等）的已存在字段
- ❌ 直接修改业务数据（所有操作只读，仅 Agent Execution Runtime 记录状态）

---

## Phase C-2 核心组件（7 个子任务）

### Task C-2.1: Agent Definition
**职责**:
- 定义 Agent 配置与元数据结构
- 支持不同 Agent 类型（投标分析、评分、方案生成等）
- 关联能力与权限

**数据库表（Phase C-2 迁移）**:
- `agent_definitions`: Agent 定义表，含 `tenant_id`、`name`、`capabilities`、`status`
- `agent_tasks`: Agent 执行任务表，含 `tenant_id`、`agent_id`、`project_id`、`status`、`input_context_hash`、`output_summary`
- `agent_execution_steps`: Agent 执行步骤表，含 `task_id`、`step_type`、`tool_name`、`status`、`result_summary`

**API 端点**:
- `GET /api/agent/definitions`: 查询当前租户的 Agent 定义
- `POST /api/agent/definitions`: 创建新 Agent 定义

### Task C-2.2: Task Planner
**职责**:
- 将用户请求/任务分解为可执行步骤
- 规划 Tool 调用顺序与依赖关系
- 生成执行计划（JSON 格式，步骤 + Tool 选择）

**输入**:
- 用户请求
- Agent 定义
- 项目上下文

**输出**:
- 执行计划：步骤列表（tool_name、参数、依赖）

### Task C-2.3: Context Builder
**职责**:
- 聚合项目的只读上下文（严格遵循 Canonical Authority）
- 从业务服务层读取项目、招标、评分、产品、成本等数据
- 生成标准 `Agent Context Package`，结构为：
  ```
  {
    "project": {...},
    "tender": {...},
    "score_rules": [...],
    "technical_requirements": {...},
    "commercial_requirements": {...},
    "products": [...],
    "cost": {...},
    "risk": {...},
    "history": [...],
    "ai_execution": [...]
  }
  ```

**安全约束**:
- 只读操作，不得修改任何业务数据
- 严格 Tenant Isolation，仅返回当前租户授权数据
- 最小权限，仅返回 Agent 所需的上下文字段

### Task C-2.4: Tool Selector
**职责**:
- 从 MCP Runtime Registry 选择合适的 Tool
- 根据 Agent 能力与任务类型匹配 Tool
- 强制执行 Tool 存在检查（`fail closed`，Tool 不存在则拒绝）
- 关联 Phase C-1 MCP Tool Executor，执行实际 Tool 调用

**流程**:
```
Agent Request
  ↓ Task Planner → 步骤列表
  ↓ Tool Selector → 选择对应的 MCP Tool
  ↓ MCP Executor → 执行 Tool
  ↓ Result Collector → 记录结果
```

### Task C-2.5: Execution Runner
**职责**:
- Agent 任务生命周期管理
  - CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED / FAILED
- 步骤执行顺序控制
- 幂等执行：通过 `request_id` 确保不重复创建任务
- 状态持久化与审计

**执行规则**:
- 状态流转不可跳跃（如 RUNNING → CREATED 禁止）
- 失败任务可恢复（重试机制）
- 所有状态必须记录，支持审计

### Task C-2.6: Result Collector
**职责**:
- 聚合 Agent 执行结果
- 生成 `output_summary`（安全摘要，无敏感数据）
- 记录执行步骤与耗时
- 关联 MCP Execution 记录（Phase C-1）

**结果格式**:
- 必须标记 `AI_GENERATED` 前缀
- 仅输出符合 `WAITING_HUMAN` 状态的结果
- 禁止直接写入正式投标文件/报价/产品选型

### Task C-2.7: Human Gate
**职责**:
- 强制执行人工审核闸门
- 所有 Agent 输出必须标记 `AI_GENERATED`
- 生成结果默认状态为 `WAITING_HUMAN`，需人工确认后才能应用
- 禁止自动修改正式业务数据（Proposal/Cost/Product/Solution）

**安全规则**:
- AI_GENERATED 标记必须存在于所有输出
- 禁止直接保存到业务模型，需通过人工审核流程
- 支持驳回（REJECTED）与通过（APPROVED）状态

---

## 数据库设计规则
### 新增表要求
1. **独立迁移**: 新增 Alembic migration 文件，不得修改历史迁移
2. **Tenant 隔离**: 所有新表必须含 `tenant_id` 字段（NOT NULL）
3. **外键关联**: 必须关联 `tenants.id` 建立外键
4. **索引优化**: 所有查询字段必须创建索引
5. **审计字段**: 必须含 `created_at`/`updated_at` 时间戳
6. **幂等支持**: `agent_tasks` 表必须含 `request_id` 唯一键（幂等执行）

### Agent 表结构示例
```
Table agent_definitions:
  id (PK)
  tenant_id (FK to tenants.id, NOT NULL)
  name (STRING)
  capabilities (JSON)  # 支持的能力列表
  status (STRING)  # active/inactive
  created_at (datetime)
  updated_at (datetime)

Table agent_tasks:
  id (PK)
  tenant_id (FK to tenants.id, NOT NULL)
  agent_id (FK to agent_definitions.id, NOT NULL)
  project_id (FK to projects.id)
  status (STRING)  # CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED/FAILED
  input_context_hash (STRING)  # Context 摘要，用于幂等
  output_summary (TEXT)
  request_id (STRING)  # 幂等唯一键
  created_at (datetime)
  completed_at (datetime)

Table agent_execution_steps:
  id (PK)
  task_id (FK to agent_tasks.id, NOT NULL)
  step_type (STRING)  # planning/tool/aggregation
  tool_name (STRING)  # MCP Tool 名称
  status (STRING)  # created/running/completed/failed
  result_summary (TEXT)
  created_at (datetime)
```

---

## 测试要求（Phase C-2）
### 测试数量目标
- **Unit Tests**: ≥30
- **Security Tests**: ≥20
- **API Tests**: ≥10
- **Total**: ≥60+（与 Phase C-1 合计 ≥120）

### 必测场景
1. **Tenant Isolation**: 跨租户数据不可见
2. **Lifecycle Transition**: 状态流转不可跳跃，失败可恢复
3. **Tool Permission**: Tool 权限校验，未授权调用拒绝
4. **Idempotency**: 相同 `request_id` 不会重复创建任务
5. **Failure Handling**: 失败执行记录正确，支持重试
6. **Human Gate**: AI 输出含 `AI_GENERATED`，状态为 `WAITING_HUMAN`

---

## 开发步骤（按优先级）
1. **创建目录结构**
   - `backend/agent_runtime/`: __init__.py、models.py、definitions.py、planner.py、context.py、selector.py、executor.py、collector.py、gate.py
   - `backend/tests/agent_runtime/`: 测试文件

2. **实现数据库模型（迁移）**
   - 新增 Alembic migration：`agent_definitions`、`agent_tasks`、`agent_execution_steps` 表
   - 符合所有数据库设计规则

3. **实现核心组件**
   - Agent Definition
   - Context Builder（只读聚合业务数据）
   - Task Planner（执行计划生成）
   - Tool Selector（Phase C-1 MCP Tool 调用）
   - Execution Runner（生命周期管理）
   - Result Collector（结果聚合）
   - Human Gate（审核闸门）

4. **新增 API 端点**
   - `GET /api/agent/definitions`
   - `POST /api/agent/definitions`
   - `POST /api/agent/execute`（Agent 执行入口）

5. **编写测试用例**
   - 覆盖所有必测场景
   - 达到 ≥60 个测试目标

6. **安全扫描与验证**
   - 检查无 WAVE1 代码修改
   - 验证 Tenant Isolation 强制
   - 确认无明文密钥存储
   - 检查无直接数据库访问（所有操作通过业务服务层）

---

## Git 规则
- **开发期间**: 允许文件级 `git add`，禁止 `git push`/`tag`/`deploy`
- **提交要求**: 禁止 `git add .`，必须文件级 staging
- **最终提交**: 完成后等待 Architecture Controller 审核

---

## 最终输出
### Phase C-2 验收报告
`TASK-V1.4.0-WAVE2-IMPLEMENT-005-FINAL-REPORT.md`

必须包含：
1. Git HEAD
2. 新增文件列表
3. 数据库变化（新增表与迁移）
4. API 端点变化
5. 测试结果（≥60 个）
6. 安全检查（WAVE1 影响、Tenant 隔离、权限校验、Human Gate）
7. 下一阶段建议

---

## HARD STOP
- 完成 Phase C-2 开发后，**必须等待 Architecture Controller 明确授权**，方可进入 Phase C-3
- 禁止自动推进，禁止跳过审核
- 严格遵循所有核心架构铁律，违反任何规则立即停止
