# TASK-V1.4.0-WAVE2-IMPLEMENT-004: Phase C-1 MCP Runtime Foundation Implementation Plan

## 基线确认
- **Git HEAD**: 当前使用的基线版本（需在开发前确认为 fc732ed）
- **WAVE1**: 已彻底封版（禁止任何修改 `backend/ai/`）
- **WAVE2 Phase B**: 安全验收通过，符合进入 Phase C 要求
- **核心架构铁律**: 强制执行 Tenant Isolation、Canonical Authority、AI Gateway Boundary 等所有规则

---

## 目标
实现 MCP Runtime Foundation（Phase C-1）：
1. 建立 AI Tool Execution Layer，通过 MCP 调用执行项目/招标/评分相关数据读取
2. 包含 Tool Registry、Tool Definition、Tool Permission、Tool Executor、Tool Result 五个核心组件
3. 强制执行 Tenant 隔离，禁止直接修改业务数据
4. 支持读取项目资料、招标文件、评分规则、产品参数、历史投标等数据

---

## 开发范围
### 允许修改的目录（严格限定）
- `backend/mcp_runtime/`（新建目录，Phase C-1 核心实现）
- `backend/tests/mcp_runtime/`（新增测试用例）
- `backend/routers/`（新增 MCP 相关 API 端点）
- `backend/models.py`（仅新增 MCP 相关表，不得修改 WAVE1 已存在字段）
- `docs/wave2/`（新增 Phase C 文档）

### 禁止修改的文件（HARD RULE）
- ❌ `backend/ai/`（WAVE1 封版代码，绝对禁止修改）
- ❌ `backend/routers/results.py`（WAVE1 封版 API）
- ❌ 历史迁移记录（禁止修改已有 Alembic migration）
- ❌ 业务核心模型的已存在字段（只能新增 MCP 相关表）

---

## Phase C-1 实现任务（5 个子任务）

### Task C-1.1: Tool Registry 实现
**职责**:
- 注册/查询已定义的 MCP Tool
- 存储 Tool 定义（包括名称、描述、参数、权限要求）
- 维护 Tool 的启用/禁用状态

**数据库模型**:
- `mcp_tools`: 存储 Tool 定义表，含 `tenant_id`、`tool_name`、`description`、`parameters`（JSON）、`permission_required`、`enabled`
- 索引：`tenant_id`、`tool_name`（唯一约束 + `tenant_id`）

**API 端点**:
- `GET /api/mcp/tools`: 查询当前租户的可用 Tool 列表

### Task C-1.2: Tool Definition 实现
**职责**:
- 定义标准 Tool 接口（协议）
- 实现 Tool 输入校验与解析
- 定义 Tool 输出格式（标准化结果）

**核心结构**:
- `ToolDefinition`: 协议类，定义 `validate()`/`execute()` 方法
- 现有 Tool 适配：复用 `backend/mcp_tools.py` 中的已有 Tool 定义（如 `get_task_package`、`get_project_context`）

### Task C-1.3: Tool Permission 边界实现
**职责**:
- 强制执行 Tenant 隔离（所有操作必须经过 Tenant Resolver）
- 校验调用方的 RBAC 权限（根据 `MCPAuthContext`）
- 最小权限原则：未授权数据一律不返回

**安全规则**:
- 必须经过 `Tenant Resolver` 验证 `tenant_id`，禁止前端传 `tenant_id` 作为身份
- 所有 API 端点必须要求 `MCPAuthContext`（含 `tenant_id`、`user_id`）
- 工具权限校验：检查 `TOOL_PERMISSIONS` 映射
- Tenant 隔离：所有数据查询强制按 `tenant_id` 过滤，跨租户数据拒绝返回

### Task C-1.4: Tool Executor 实现
**职责**:
- 执行 Tool 调用的生命周期管理
- 参数预处理与格式转换
- 调用业务服务层（禁止直接操作数据库）
- 执行状态记录（开始/完成/失败）

**执行流程**:
```
Tool Call
  ↓ 1. Auth & Permission Check（认证/权限校验）
  ↓ 2. Parameter Validation（参数校验）
  ↓ 3. Tenant Isolation（租户隔离验证）
  ↓ 4. Business Service Call（调用业务服务层）
  ↓ 5. Result Formatting（结果格式化）
  ↓ 6. Execution Log（记录执行日志）
```

### Task C-1.5: Tool Result 与 Execution Record 实现
**职责**:
- 记录 Tool 执行日志（`mcp_executions` 表）
- 存储执行状态、耗时、结果摘要
- 支持幂等执行（按 `execution_id` 去重）

**数据库模型**:
- `mcp_executions`: 执行记录表，含 `tenant_id`、`tool_name`、`status`、`started_at`、`completed_at`、`duration_ms`、`error_message`、`result_summary`
- 索引：`tenant_id`、`execution_id`（唯一）、`tool_name`

---

## 数据库设计规则（严格遵循）
### 新增表必须满足：
1. **独立迁移**: 新增 Alembic migration 文件（不得修改历史 migration）
2. **Tenant 隔离**: 所有表必须含 `tenant_id` 字段（NOT NULL）
3. **外键关联**: 必须与 `tenants.id` 建立外键（如需关联其他业务表）
4. **索引优化**: 所有查询字段必须创建索引
5. **审计字段**: 必须含 `created_at`、`updated_at` 审计时间戳

### 示例：MCP 工具表结构
```
Table mcp_tools:
  id (PK)
  tenant_id (FK to tenants.id, NOT NULL)
  tool_name (STRING, NOT NULL)
  description (TEXT)
  parameters (JSON, NOT NULL)  # 参数定义 schema
  permission_required (STRING, NOT NULL)  # RBAC 权限
  enabled (BOOLEAN, default=True)
  created_at (STRING)
  updated_at (STRING)
  UniqueConstraint(tenant_id, tool_name, name="uq_mcp_tool_tenant_name")

Table mcp_executions:
  id (PK)
  tenant_id (FK to tenants.id, NOT NULL)
  execution_id (STRING, NOT NULL)  # 幂等键
  tool_name (STRING, NOT NULL)
  status (STRING, NOT NULL)  # running / success / failed
  started_at (STRING)
  completed_at (STRING)
  duration_ms (INTEGER)
  error_message (TEXT)
  result_summary (TEXT)
  created_at (STRING)
  UniqueConstraint(tenant_id, execution_id, name="uq_mcp_execution_tenant_exec")
```

---

## 测试要求
### Phase C-1 测试目标（≥60 个测试）
1. **Unit Tests**: ≥30 个
   - Tool Registry 测试（注册/查询/启用/禁用）
   - Tool Definition 测试（参数校验/输出格式）
   - Tool Executor 测试（执行流程/状态管理）

2. **Security Tests**: ≥20 个
   - Tenant Isolation 测试（跨租户数据不可见）
   - RBAC 权限测试（未授权调用拒绝）
   - Failure Handling 测试（执行失败记录正确）
   - Idempotency 测试（幂等执行）

3. **API Tests**: ≥10 个
   - `/api/mcp/tools` 端点测试（返回正确的 Tool 列表）
   - `/api/mcp/execute` 端点测试（执行 Tool）

### 必测场景
- ✅ Tool 注册与查询成功
- ✅ 未注册 Tool 调用拒绝
- ✅ 未授权 Tool 调用拒绝
- ✅ Tenant A 无法访问 Tenant B 的执行记录
- ✅ 执行状态正确记录（success/failed）
- ✅ 幂等执行（相同 `execution_id` 不会重复创建）
- ✅ 工具参数校验失败正确返回错误

---

## 开发步骤（按优先级）
1. **创建目录结构**
   - `backend/mcp_runtime/`（__init__.py、registry.py、tools.py、executor.py、models.py）

2. **实现数据库迁移**
   - 新增 Alembic migration 文件，创建 `mcp_tools`、`mcp_executions` 表

3. **实现核心组件**
   - Tool Registry（registry.py）
   - Tool Definition（tools.py）
   - Tool Executor（executor.py）

4. **实现 API 端点**
   - `backend/routers/mcp.py`（`/api/mcp/tools`、`/api/mcp/execute`）

5. **新增测试用例**
   - `backend/tests/mcp_runtime/`（测试文件）

6. **验证安全合规**
   - 检查无 WAVE1 代码修改
   - 验证 Tenant 隔离强制
   - 检查无敏感数据泄露
   - 运行 pytest 确保所有测试通过

---

## 禁止行为（HARD STOP）
❌ 修改 WAVE1 封版代码（`backend/ai/`、封版 API）
❌ 修改历史 migration 记录
❌ 删除/修改业务核心数据
❌ 绕过 Tenant Resolver 或 RBAC 权限校验
❌ 直接修改业务数据（只能通过工具读取，禁止写操作）
❌ 调用真实 LLM API（Phase D 才允许）

---

## 输出交付
### 最终报告（完成后生成）
- `TASK-V1.4.0-WAVE2-IMPLEMENT-004-FINAL-REPORT.md`

### 报告必须包含：
1. Git HEAD
2. 新增文件列表
3. 数据库变化（新增的表和迁移）
4. API 端点变化
5. 测试结果（测试数量、通过情况）
6. 安全检查（WAVE1 影响、Tenant 隔离、权限校验）
7. 下一阶段建议

---

## 依赖与后续
本任务完成后，等待 Architecture Controller 授权进入 Phase C-2 Agent Execution Runtime 开发。
禁止自动进入下一阶段，必须等待明确授权。
