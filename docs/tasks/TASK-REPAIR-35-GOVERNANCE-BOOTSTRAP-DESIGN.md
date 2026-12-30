# REPAIR-35 — 治理员初始化安全设计（DESIGN_ONLY / NEEDS_APPROVAL）

| 项 | 内容 |
|---|---|
| 状态 | DESIGN COMPLETE，**禁止实施** |
| 关联 | ADR-2026-12-05-C（PROPOSED） |

## 现状（只读核查）
- `governance.py` 要求 `TenantGovernanceGrant` + 成员关系；
- 全新库无任何创建首个 grant 的入口 → 治理中心必然 404；
- 现有 RBAC/身份桥边界不可绕过。

## 设计
CLI：`python -m scripts.governance_bootstrap --tenant <id> --user <username> --reason <text> --confirm`

| 约束 | 实现要点 |
|---|---|
| 无 HTTP 入口 | 只做本地命令行，不入路由表 |
| 四参数齐全 | 缺任一参数 argparse 报错退出 |
| 幂等 | grant 计数 > 0 直接退出非 0，不改已有 grant |
| 身份校验 | 目标必须是该租户有效 TenantUser + 成员关系 |
| 审计 | 写 `governance_events`，记录操作者/时间/租户/用户/reason |
| 禁止自动 | 不随启动执行、不进 CI 默认步骤、不赋给"第一个访问者" |

## 未授权边界
未拿到明确批准前不创建 `scripts/governance_bootstrap.py`，不加权限，不加启动钩子。
