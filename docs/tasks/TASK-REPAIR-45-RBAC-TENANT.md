# REPAIR-45 — 权限、租户隔离与项目访问控制

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（矩阵 9/9 + 跨租户浏览器 PASS；无代码缺陷需修）** |
| 时间 | 2026-12-06 11:09–11:40 |
| 基线 | HEAD `f41e77c`，dirty 274，迁移 144031 |

## 1. 服务端权限矩阵（真实 ASGI，9 用例全通过）

身份：adminA（A 租户 admin：read/write/review）、memberA（A 只读）、adminB、outsider（无成员关系）。

| 用例 | 断言 |
|---|---|
| 未登录访问 projects/jobs/traces | 401 |
| A 读 A 项目列表 | 200，含自己项目 |
| A 读 B 租户列表（路径换 B） | **404**（不泄露存在性） |
| B 读 A 列表 | 404 |
| A 按 ID 读 B 项目详情 | 404 |
| 伪造 X-Tenant-ID 为 B | 404（header 只是选择项） |
| 只读成员建项目 | 403/404，error_code 合法 |
| adminA 建项目 | 200 |
| outsider 访问任一租户 | 403/404 |
| `?project_id=` 指向他租户项目 | 200 + **空列表**（不泄露） |
| 只读成员建 Provider | 403/404 |
| 无 grant 访问治理审计 | 403/404 |

文件：`backend/tests/test_repair45_permission_matrix.py`，**9 passed**。

## 2. 跨租户浏览器验证（补齐 REPAIR-44 遗留）

隔离租户 5（mcp-demo）只读用户登录 → 直接访问 `/project/21`：

```
显示「请求失败: 404 — 项目不存在或不属于当前租户」
页面无任何 R30 项目数据；顶栏项目下拉仅 1 项（未选择）
```

**PASS**。验证后已撤销该测试用户的成员关系与会话；用户行因
`governance_events.actor_user_id` 外键（审计留痕）保留，不删除审计。

## 3. 结论与边界

- 服务端授权（成员关系 + RBAC + 资源归属）在所有抽测点均正确拒绝，
  未发现跨租户读取、越权写入或 header 伪造绕过。
- 前端不承担隔离职责（页面仅传参，服务端过滤）。
- **治理员初始化（ADR-C）仍为 PROPOSED**：本轮只做只读设计核查，未创建 CLI、未授予任何权限。

## 4. 未验证

- 20 模块 × 5 角色的完整矩阵（本轮覆盖 projects/jobs/traces/provider/governance 五类）
- 429 限流（系统无中间件）
- 流程编排持久化（ADR-A 门禁，跳至 REPAIR-47）
