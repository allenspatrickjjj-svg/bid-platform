# 限流与配额设计（REPAIR-47）

## 1. 现状：部分实现（REPAIR-47A-02 更正）

真实核查（2026-12-06，REPAIR-47A-02 更正）：
- **登录端点已有 429**：`login_rate_limit.py` 进程内滑动窗口，实测第 4 次失败返回
  `429 + Retry-After`（`LOGIN_FAIL_MAX=3`）；
- 其余业务接口、租户/用户配额、AI 高成本调用：**未实现**；
- 无全局 ASGI 中间件；多进程部署下登录计数各进程独立（代码注释已声明）。

结论：**登录限流 = IMPLEMENTED（进程内）**；**平台级限流 = NOT_IMPLEMENTED**。
REPAIR-42 的"429 完全未实现"表述错误，已更正；也不得因此把全局限流标 PASS。

## 2. 设计（三级，待实施）

| 级别 | 键 | 建议阈值（待产品确认） | 落点 |
|---|---|---|---|
| 全局限流 | 进程/实例 | 由部署与容量决定 | ASGI middleware |
| 租户级配额 | `tenant_id` | 按套餐；高成本任务单独计数 | `quota_counters` |
| 用户级 | `tenant_id + user_id` | 防误操作/脚本刷 | 同上 |
| 接口级 | 路由模板 + 方法 | 登录 5/min、AI 生成 10/min、导入 20/min | 装饰器 |

**必须按路由模板而非 URL**，否则 `/projects/1` 与 `/projects/2` 会绕过计数。

## 3. 存储选型

- 优先复用现有 PostgreSQL（`INSERT ... ON CONFLICT DO UPDATE` 计数 + 时间桶），
  避免引入 Redis 成为新的运维依赖；
- 若后续多实例高频计数成为瓶颈，再评估 Redis（需新增部署件，属架构决策）。

## 4. 契约与可观测

- 超限返回 `429 {error_code:"RATE_LIMITED", retryable:true, retry_after}` + `Retry-After` 头；
- 计数键与窗口写入结构化日志（白名单字段 `count/outcome`），不记录 API Key/正文。

## 5. 验证方案（隔离环境）

1. 限流中间件单测：同键第 N+1 次 → 429，`Retry-After` 存在；
2. 不同租户互不影响；
3. 路由模板归一化：`/projects/1` 与 `/projects/2` 共享桶；
4. 窗口滑动/固定窗口行为一致；
5. 关闭开关后恢复 200。

**未实施原因**：会改变所有请求路径的行为，属运行时策略变更，需明确授权与容量评估。

## 6. 设计审查补充（REPAIR-47A）

### 6.1 三级 + AI 高成本

| 维度 | 键 | 建议（待定） | 说明 |
|---|---|---|---|
| 租户 | `tenant_id` | 按套餐配额 | 超限整租户 429 |
| 用户 | `tenant_id:user_id` | 登录 5/min；AI 生成 10/min | 防脚本刷 |
| 接口 | 路由模板 | 导入 20/min；导出 10/min | 按模板计数 |
| AI 高成本 | `tenant:capability` | 与 token 预算联动 | 与 `ai_tenant_budgets` 复用 |

### 6.2 并发控制

- 同一键的计数必须**原子**：`INSERT ... ON CONFLICT (key, window) DO UPDATE SET n = n + 1 RETURNING n`；
- 高成本任务用**信号量式**并发限制（`SELECT ... FOR UPDATE` 或 advisory lock），
  避免"计数未超但并发打满"。

### 6.3 存储与过期

- 表：`rate_limit_counters(key, window_start, n, PRIMARY KEY(key, window_start))`；
- 过期：定时任务删除 `window_start < now() - 2*窗口`，避免无限增长；
- 不缓存正文/密钥，只存计数。

### 6.4 多实例一致性

- PG 计数器天然跨实例一致（同一行 `ON CONFLICT`）；
- 若引入 Redis，必须放弃本地内存计数，否则多实例各算一份 → 实际阈值被放大 N 倍；
- 时钟：窗口以**数据库时间**为准，不取应用实例本地时间。

### 6.5 验收门槛（未达成）

真实 429 需要：中间件上线 + 阈值配置 + 并发压测 + `Retry-After` 断言。
当前 **NOT_IMPLEMENTED**，不得标记 PASS。
