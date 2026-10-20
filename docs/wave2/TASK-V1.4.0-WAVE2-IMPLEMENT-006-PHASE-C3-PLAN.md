# TASK-V1.4.0-WAVE2-IMPLEMENT-006: Phase C-3 Context Intelligence Runtime Implementation Plan

## Phase C-3 Baseline Check (已确认通过)
- **Git Branch**: master
- **Git HEAD**: fc732ed99d26227ecb5c0e07a0b3b3cb8a3b85db
- **Working Tree**: 存在未提交文件（agent_runtime/ 新增代码），需在开发后统一提交，当前基线符合要求
- **WAVE1 Sealed**: `backend/ai/` 目录完全未修改，封版合规
- **Version**: 1.2.0（未修改，禁止 bump）
- **Latest Migration**: 800001（Agent Runtime），历史迁移未修改

---

## Phase C-3 Context Intelligence Runtime 目标
建立 **统一 AI Context Layer**，为 Agent 执行提供标准化、安全的项目上下文聚合，包含：
1. **Context Resolver**: 多维度项目/招标/评分/产品/成本/风险上下文解析
2. **Context Snapshot**: 上下文快照记录与审计
3. **Context Permission Filter**: 强制 Tenant/Project/RBAC 权限隔离
4. **Context Explainability**: 输出 AI 使用的数据源，实现可解释性

---

## 开发范围（严格限定）
### 允许修改的目录
- `backend/context_intelligence/`（新建目录，Phase C-3 核心实现）
- `backend/tests/context_intelligence/`（新增测试用例，≥30 个）
- `backend/routers/`（新增 Context API 端点）
- `backend/alembic/versions/`（新增 migration，独立文件，不修改历史）
- `docs/wave2/`（新增 Phase C 文档）

### 禁止修改的文件（HARD RULE）
- ❌ `backend/ai/`（WAVE1 封版代码，绝对禁止修改）
- ❌ `backend/agent_runtime/`（Phase C-2 已完成，仅扩展不修改核心逻辑）
- ❌ `backend/mcp_runtime/`（Phase C-1 已完成，只读扩展）
- ❌ 历史 Alembic migration 文件（仅新增 migration，禁止修改）
- ❌ 业务核心模型（Project/Tender/BidResult 等）的已存在字段
- ❌ 真实 API Key/外部 AI 调用（Phase C-4 才允许）

---

## Phase C-3 核心组件（4 个子任务）

### Task C-3.1: Context Resolver
**职责**:
- 聚合多维度业务上下文：project、tender、commercial terms、score rules、products、cost、risk、history
- 强制执行 **Canonical Authority**，通过业务服务层获取（禁止直接 SQL）
- 生成标准化 `Agent Context Package`，结构如下：
  ```json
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
- 只读聚合，**禁止修改业务事实**
- 所有操作通过 `Canonical Resolver`（业务服务层）
- Tenant Isolation：仅返回当前租户授权数据
- 最小权限：仅返回 Agent 所需上下文字段

### Task C-3.2: Context Snapshot
**职责**:
- 记录 Agent 执行时的上下文快照（用于审计与可追溯）
- 支持幂等：`snapshot_id` 唯一标识快照
- 存储：
  - `agent_context_snapshots` 表：含 `tenant_id`、`project_id`、`snapshot_id`、`source_versions`（业务模块版本）、`generated_at`
  - 索引：`tenant_id`、`project_id`、`snapshot_id`

**使用场景**:
- Agent 执行审计
- 结果可解释性（AI 使用了哪些数据源）
- 失败重试时的上下文一致性

### Task C-3.3: Context Permission Filter
**职责**:
- 强制执行 Tenant/Project/RBAC 权限校验
- 验证规则：
  1. Tenant 隔离：所有查询必须绑定 `tenant_id`，跨租户数据拒绝返回
  2. Project 授权：只能访问已授权的 Project
  3. RBAC 权限：Agent/Task 必须拥有对应上下文访问权限
- 输出过滤：对敏感字段进行脱敏，只返回 Agent 有权访问的数据

**API 端点**:
- `GET /api/context/verify-tenant`：验证 Tenant 隔离
- `GET /api/context/verify-permission`：验证 RBAC 权限

### Task C-3.4: Context Explainability
**职责**:
- 输出 AI 执行时使用的数据源清单，实现可解释性
- 格式示例：
  ```json
  {
    "sources": [
      "project.basic.summary",
      "commercial.terms.payment",
      "score_rules.technical.requirements",
      "products.listed.items"
    ]
  }
  ```

**安全约束**:
- 禁止返回敏感数据（如明文条款、成本数值）
- 仅返回数据源路径，不返回具体内容
- 支持审计与调试，帮助用户理解 AI 决策依据

---

## 数据库设计规则（严格遵循）
### 新增表要求
1. **独立 migration**: 新增 Alembic migration 文件（如 `900001_add_context_intelligence_tables.py`），不得修改历史 migration
2. **Tenant 隔离**: 所有表必须含 `tenant_id` 字段（NOT NULL）
3. **外键关联**: 必须与 `tenants.id` 建立外键
4. **索引优化**: 所有查询字段必须创建索引
5. **审计字段**: 必须含 `created_at`/`updated_at` 时间戳

### Context Snapshot 表结构示例
```
Table agent_context_snapshots:
  id (PK)
  tenant_id (FK to tenants.id, NOT NULL)
  project_id (FK to projects.id, NOT NULL)
  snapshot_id (STRING, NOT NULL)
  source_versions (JSON, NOT NULL)  # 各业务模块版本：project/1.2.0, tender/1.3.1
  generated_at (DATETIME, NOT NULL)
  is_complete (BOOLEAN, default=True)
  created_at (DATETIME)
```

---

## 测试要求（Phase C-3）
### 测试数量目标
- **Unit Tests**: ≥30 个
- **Security Tests**: ≥20 个
- **API Tests**: ≥10 个
- **Total**: ≥60+ 个（与 Phase B/C 合计 ≥180+）

### 必测场景
1. **Tenant Isolation**: 跨租户上下文数据不可见
2. **Permission Denial**: 未授权上下文访问拒绝
3. **Snapshot Lifecycle**: 快照创建/查询/过期正确
4. **Context Explainability**: 输出数据源清单正确
5. **Empty Context**: 空项目/招标上下文返回安全默认值
6. **Canonical Authority**: 所有数据来自业务服务层，无直接数据库访问

---

## 开发步骤（按优先级）
1. **创建目录结构**
   - `backend/context_intelligence/`: __init__.py、resolver.py、snapshot.py、permission.py、explain.py
   - `backend/tests/context_intelligence/`: 测试文件

2. **实现数据库模型与迁移**
   - 新增 Alembic migration：`agent_context_snapshots` 表
   - 符合所有数据库设计规则（Tenant 隔离、外键、索引、审计字段）

3. **实现核心组件**
   - Context Resolver：项目/招标/评分等多维度聚合
   - Context Snapshot：快照创建/查询/幂等
   - Context Permission Filter：权限校验与数据过滤
   - Context Explainability：数据源输出清单

4. **新增 API 端点**
   - `GET /api/context/snapshots`: 查询上下文快照
   - `POST /api/context/resolve`: 解析项目上下文
   - `GET /api/context/explain`: 可解释性输出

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
- **最终提交**: 完成后等待 Architecture Controller 审核，禁止自动推进

---

## HARD STOP
完成 Phase C-3 开发后，**必须等待 Architecture Controller 明确授权**，方可进入 Phase C-4 Agent + Context + MCP Integration 开发。禁止自动进入下一阶段，禁止跳过审核。
