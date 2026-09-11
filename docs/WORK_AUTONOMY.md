# 长期自主工程执行契约

本文件是所有后续 Work、Codex、WorkBuddy 会话的长期执行规则。除非仓库权威架构文档或用户明确指令更新本契约，否则每个会话都必须先读取并遵守。

## 1. 会话接管与上下文

每次新会话开始时，必须先读取：

1. Git 根目录、当前分支、HEAD、工作区状态与未提交 diff；
2. `PROJECT_CONTEXT.md`；
3. `docs/roadmap.md`；
4. `docs/PROJECT_STATUS.md`（存在时）；
5. `docs/WORK_AUTONOMY.md`。

不得重复粘贴或人工搬运项目历史。优先从 Git、上述仓库文档和实际代码取得上下文，从当前真实状态继续，不重复已完成工作。VS Code 不是必须中转站。

## 2. 自主推进与质量门禁

普通工程问题由执行会话自主诊断、修复和复测，不等待人工确认。当前任务完成后，依次完成适用的专项测试、问题修复、全量回归、strict、compile、安全检查、架构边界检查和 `git diff --check`；全部通过后提交，再从 roadmap 当前最高优先级未完成项继续执行。

所有 REAL 集成都必须做真实验证，不能用 mock、fake 或 stub 冒充真实集成结果。测试替身可以用于单元测试，但不得被报告为真实 HTTP、真实 UI、真实数据库、真实 Provider、真实 MCP 或真实外部系统验收。

只允许以下三种停止条件：

- `ARCHITECTURE BLOCKER`
- `USER ACTION REQUIRED`
- `REAL INTEGRATION BLOCKED`

遇到停止条件时，只停止被阻塞的对应项，并继续所有相互独立、仍可安全完成的工作。

## 3. 不可破坏的架构与安全契约

AI 主链保持不变：

```text
Business → Agent → AI Gateway → Model Router → Provider Registry → Model Registry → Adapter → External Model
```

- 保持 `Provider != Model`，不得把服务方与模型重新耦合。
- 保持 Tenant Isolation、RBAC 和 `platform_admin` 系统级隔离；不得把系统权限降格为租户权限，也不得允许跨租户访问。
- 保持 Provider / Model / SecretResolver 的配置驱动与密钥边界。

MCP 安全链保持不变：

```text
External Client → MCP → Authentication → Authorization → Task Scope → Business Service → Database
```

WorkBuddy 或任何外部 AI 禁止直连数据库、执行任意 SQL 或绕过 MCP 的认证、授权、Task Scope 与业务服务边界。

结果治理保持不变：

- `Recommendation != Final`。
- 只有 Human Accept 才能产生 Final。
- Knowledge Gate 必须保持：

```text
AI Result → Review → Simulation → Human Confirmation → Knowledge Deposit
```

RAG 引用必须由服务端校验。模型生成的 citation 一律视为不可信；未进入本次授权召回集合的 chunk 不得成为 verified citation，也不得伪造成可定位来源。

## 4. Git 与工作区安全

禁止执行 `git reset --hard`、`git clean -fd`、force push，禁止覆盖、删除或回退来源不明的用户改动。发现已有改动时必须先辨明范围并保留；无法安全绕开时才触发允许的停止条件。

每次 commit 前必须检查：

- `git status`；
- 完整 `git diff` 与 staged diff；
- `git diff --check`；
- 敏感信息与真实密钥；
- 临时文件、构建残留和调试产物；
- unrelated changes。

只提交当前任务范围内、已验证的文件。提交后确认 HEAD 与工作树状态。

## 5. 汇报纪律

正常成功时只输出简洁摘要，包括完成内容、验证结果、commit/HEAD、工作树状态和下一 roadmap 指针，不粘贴大段日志。

失败时只汇报：失败测试、关键 traceback、根因、采取的修复和复测结果；不得用冗长无关日志淹没关键信息。

## 6. Dual-Agent Execution

本项目采用 **Codex + WorkBuddy「双热备、单写入」** 模式：任意时刻只有一个 ACTIVE WRITER 修改
working tree，另一个为 HOT STANDBY（只读待命）。

- 详细协议见 [`docs/DUAL_AGENT_PROTOCOL.md`](DUAL_AGENT_PROTOCOL.md)。
- 执行器每次接棒前**必须先读取仓库根 `WORK_HANDOFF.md`**，并读取本协议、roadmap 与
  `PROJECT_CONTEXT.md`；现场以**真实 Git / working tree 为最高优先级**。
- 不允许两个执行器同时修改同一 working tree；本机锁为 `.agent/ACTIVE_WRITER`（不提交 Git）。
- 用户只需一句 `你现在从 Codex 接棒` 或 `你现在从 WorkBuddy 接棒` 即可切换，接棒者从
  `WORK_HANDOFF.md → Next Exact Step` 继续，不得重新规划整个项目。
- 每个重要 checkpoint（开始新 TASK、子阶段完成、migration 后、全量回归后、commit 后、切换执行器前）
  都必须更新 `WORK_HANDOFF.md`。
- 项目状态不以聊天历史为唯一来源；以 Git + HANDOFF + roadmap + `PROJECT_CONTEXT.md` 为准。
