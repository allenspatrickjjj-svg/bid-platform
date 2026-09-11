# Phase 9.3 — ARCHITECTURE BLOCKER：对话助手身份桥

## Evidence

- 当前前端登录与 `SessionToken` 绑定 legacy `User`。
- Phase 9.1/9.2 Agent Tool Runtime 的授权主体是 `TenantUser`，通过
  `Membership → tenant Role → Permission` 判定。
- `User` 与 `TenantUser` 之间没有外键、稳定账号映射或可验证的一一对应关系。
- 现有前端新域接口传入固定 tenant id 只是历史兼容行为，不能作为 Agent 工具授权依据。

## Why implementation must stop here

把 legacy `User.id` 当作 `TenantUser.id` 会因偶然数字碰撞产生越权；按用户名、邮箱或显示名
猜测映射同样不可靠。静默创建 TenantUser/Membership 会改变 Tenant/RBAC 与存量身份契约。
在身份桥未裁决前，对话助手无法同时满足 Authentication、Authorization、Tenant Scope、
Task Scope 与 Human Accept，因此不得接通工具执行。

## Required architecture decision

需要在以下方向中明确一个并给出迁移/回滚规则：

1. 给 `TenantUser` 增加显式、唯一的 legacy identity 外键，并迁移现有账号；或
2. 将登录会话统一迁移到 TenantUser 身份，同时保留 legacy User 兼容桥；或
3. 为 legacy 会话建立独立、服务端维护的 identity binding 表。

无论采用哪种方式，都必须确定多租户用户如何选择当前 tenant、platform_admin 如何保持
系统级隔离、无映射与多映射如何 fail closed，以及存量会话回滚方式。禁止按名称猜测。

## Independent work

Phase 9.3 与依赖同一身份确认链的 9.4 暂停。可继续不依赖身份桥的 Phase 10 Workflow
基础设施；其节点执行仍不得绕过 Agent / Tool Registry 安全边界。
