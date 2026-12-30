# 第一批人工核验：认证 / RBAC / 租户 / 治理（REPAIR-47A-02）

> 范围按**模块**界定（auth / rbac / governance / tenant / quality_governance / identity_binding），
> 不是按路径前缀。共 **60** 个方法级接口。
> 证据来源：源码实现 + 前端路径字面量 + 后端调用者 + 测试引用（非 AST 推断）。

## 1. 结论分布

| 类 | 数量 | 判据 |
|---|---|---|
| A | 22 | `frontend/src` 存在该路径字面量（API 封装层） |
| C | 0 | 未发现后端内部调用者 |
| U | 38 | 前端与后端均未找到调用者 → **保留 U** |

## 2. A 类（22）

| Method | Path | 证据 |
|---|---|---|
| POST | `/api/auth/change-password` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/auth/login` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/auth/logout` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/auth/me` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/auth/users` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/auth/users` | 前端路径字面量命中: frontend\src\api.js |
| DELETE | `/api/auth/users/{user_id}` | 前端路径字面量命中: frontend\src\api.js |
| PATCH | `/api/auth/users/{user_id}` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/governance/system/bootstrap` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/governance/system/orphans` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/governance/system/status` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/governance/system/users` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/me/tenants` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/quality/alerts` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/quality/remediations` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/quality/remediations` | 前端路径字面量命中: frontend\src\api.js |
| PATCH | `/api/quality/remediations/{remediation_id}` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/tenants` | 前端路径字面量命中: frontend\src\api.js |
| POST | `/api/tenants` | 前端路径字面量命中: frontend\src\api.js |
| DELETE | `/api/tenants/{tenant_id}` | 前端路径字面量命中: frontend\src\api.js |
| GET | `/api/tenants/{tenant_id}` | 前端路径字面量命中: frontend\src\api.js |
| PATCH | `/api/tenants/{tenant_id}` | 前端路径字面量命中: frontend\src\api.js |

> 注意：A 的证据是"前端 API 层存在调用封装"，**不等于**每个都在浏览器实际操作过；
> 其中 login/logout/change-password/users CRUD 有 api.js 封装，
> governance/tenants 的封装是否被页面实际使用未逐个证明（置信 mid）。

## 3. U 类（38）——保留，不推断

| Method | Path | 风险 | 权限码 | 测试引用 |
|---|---|---|---|---|
| POST | `/api/auth/refresh` | HIGH | — | Y |
| GET | `/api/governance/system/audit` | HIGH | — | Y |
| POST | `/api/governance/system/orphans/{tenant_id}/governor` | HIGH | — | N |
| GET | `/api/governance/tenants/{tenant_id}/audit` | HIGH | — | N |
| GET | `/api/governance/tenants/{tenant_id}/eligible-users` | HIGH | — | N |
| GET | `/api/governance/tenants/{tenant_id}/members` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/members` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/members/{target_user_id}/remove` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/principals` | HIGH | — | N |
| GET | `/api/governance/tenants/{tenant_id}/principals/{tenant_user_id}/permissions` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/principals/{tenant_user_id}/roles` | HIGH | — | N |
| GET | `/api/governance/tenants/{tenant_id}/roles` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/roles` | HIGH | — | N |
| POST | `/api/governance/tenants/{tenant_id}/roles/{role_id}/permissions` | HIGH | — | N |
| DELETE | `/api/memberships/{membership_id}` | HIGH | — | Y |
| DELETE | `/api/organizations/{org_id}` | HIGH | — | Y |
| GET | `/api/quality/tasks/{task_id}/compare` | LOW | — | N |
| GET | `/api/rbac/permissions` | HIGH | — | Y |
| GET | `/api/resources/{resource_type}/{resource_id}/tenant` | LOW | — | N |
| DELETE | `/api/roles/{role_id}` | HIGH | — | Y |
| POST | `/api/roles/{role_id}/permissions` | HIGH | — | N |
| DELETE | `/api/roles/{role_id}/permissions/{permission_code}` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/identity-bindings` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/identity-bindings` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/identity-bindings/events` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/identity-bindings/revoke` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/memberships` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/memberships` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/organizations` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/organizations` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/resources` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/resources` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/roles` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/roles` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/users` | MED | — | N |
| POST | `/api/tenants/{tenant_id}/users` | HIGH | — | N |
| GET | `/api/tenants/{tenant_id}/users/{user_id}/authorized` | MED | — | N |
| GET | `/api/tenants/{tenant_id}/users/{user_id}/permissions` | MED | — | N |

**为什么保留 U**：这些接口在前端 `src` 与后端其它模块里都找不到字面量调用者。
它们可能是：平台管理员用的运维能力（无 UI）、或供外部调用、或历史遗留。
在拿到调用方证据（日志/文档/运维脚本）之前，不判定为 B 或 D。
其中 `/api/auth/refresh`（会话保活）明确无前端调用者，属最可疑的候选之一，但仍需确认是否被运维脚本使用。

## 4. 真实验证（隔离账号，不改真实用户）

| 场景 | 结果 |
|---|---|
| 5 次错误密码（LOGIN_FAIL_MAX=3） | 前 3 次 401，第 4/5 次 **429 + Retry-After 24/23** |
| 无效 token `/api/auth/me` | 401 |
| 伪造 token 访问业务接口 | 401 `UNAUTHORIZED` |

### **重要更正**

REPAIR-42 / 47 曾记录"全仓 429 NOT_IMPLEMENTED、无触发路径"——**这是错的**。
`login_rate_limit.py` 实现了登录防爆破限流（进程内滑动窗口），实测可返回 429。
准确表述应为：

- **登录端点**：429 已实现（进程内存，多实例不共享，代码注释已声明该局限）；
- **全局/业务接口/租户配额**：未实现。

## 5. 本轮未发现 P0/P1 代码缺陷

认证实现核对：登出销毁 token、改密撤销全部旧会话并重发新 token、
管理员重置密码强制改密标记、不能删除自己/最后一个管理员、安全事件写
`GovernanceEvent`（不含口令/令牌）。与设计一致。

## 6. 剩余

- 38 条 U 需外部证据（运维脚本、日志、部署文档）才能定论；
- 第 2~6 批未开始。
