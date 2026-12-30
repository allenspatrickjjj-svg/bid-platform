# REPAIR-39 — 可观测性 SAFE_EXTRA_FIELDS 安全与数据完整性核验

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（含 500 错误回显修复）** |
| 时间 | 2026-12-05 23:10–23:40 |
| 基线 | HEAD `f41e77c`，dirty 262，staged 0 |

## 1. 白名单与真实链路

`structured_logging.py`：

```python
SAFE_EXTRA_FIELDS = (event, method, path, status_code, duration_ms,
                     error_code, capability, provider_id, model_id,
                     count, outcome, role_id, tenant_id, rejected)
REDACTIONS = Bearer / authorization|api_key|token|password|secret|credential|cookie / sk-...
```

`JSONLogFormatter.format()` 逐字段从白名单取值，非白名单 extra **不序列化**；
消息体过 `_safe()` 脱敏；`exc_info` 只输出 `exception_type`，不输出堆栈。

调用点：`main.py:162` 启动期 biz_admin provision 日志仅用
`role_id/tenant_id/count/outcome/rejected`（均为白名单具名字段），granted 明细不落日志。

## 2. 发现的缺陷（已修复）

**现象**：6 个路由的 `_err()` 用 `HTTPException(500, detail=str(e))`，
把内部异常字符串直接回给客户端。异常字符串可能包含 SQL、DSN、连接串、服务器路径。

**影响路由**：`bidops.py`、`capability.py`、`jobs.py`、`scorestrategy.py`、
`traces.py`、`workspace.py`。

**修复**：新增 `safe_errors.internal_error(exc)`：
- 内部只记录白名单摘要 `event=internal.error, error_code=<类名>`；
- 客户端固定返回 `{"detail":"服务暂时不可用"}`，**不回显 str(e)**；
- 业务异常（400/403/404/409）语义不变。

**验证**（注入含 DSN/SQL 的 RuntimeError）：

```
修复前：500 且响应包含 psycopg2 / postgresql:// / select * / pwd / 10.0.0.1
修复后：500 响应仅 "服务暂时不可用"，上述标记 0 命中
```

## 3. 白名单与敏感字段检查

| 检查 | 结果 |
|---|---|
| 白名单字段正常输出 | PASS（event/provider_id/model_id/count/role_id/tenant_id） |
| 未知字段过滤 | PASS（api_key/password/sql/token 均不进日志 JSON） |
| Bearer / sk- 脱敏 | PASS（替换为 `[REDACTED]`） |
| NULL / 空字符串跳过 | PASS；`count=0` 作为合法值保留 |
| 历史日志兼容（缺新字段） | PASS |
| 追踪响应无凭据字段 | PASS（api_key/token/password/secret/authorization 键均不存在） |
| 异常堆栈不进客户端 | PASS |

## 4. 隔离与真实运行

| 用例 | 结果 |
|---|---|
| 同租户项目过滤 | PASS（project_id=A 只看 A 的 trace） |
| 跨租户列表 | PASS（只属租户2的用户读租户1 → 404） |
| 跨租户单 trace | PASS（服务层 get_trace 双条件 tenant_id + trace_id） |
| 真实 API 5 端点 | traces / summary / ai metrics / ai alerts / audits 全 200，敏感词 0 |
| Chromium `/observability` | PASS（chars=772，无 JS 异常、无 5xx） |

## 5. 回归
9 个相关测试文件，见 `.tmp/repair39/reg2.log`。
