# BID-PLATFORM DUAL AGENT PROTOCOL

仓库：`D:\bid-platform\bid-platform`　分支：`master`

本文件是**长期协议**，不随单个 TASK 失效。所有执行器（Codex / WorkBuddy / 其他）在每个会话、
每次接棒、每次写入前都必须遵守。

---

## 1. 核心模式：双热备、单写入

本项目采用 **ACTIVE WRITER + HOT STANDBY** 模式：

```text
Codex = ACTIVE WRITER      WorkBuddy = HOT STANDBY
或
WorkBuddy = ACTIVE WRITER  Codex = HOT STANDBY
```

**任意时刻只能有一个 ACTIVE WRITER 修改当前 working tree。**

严格禁止 Codex 与 WorkBuddy 同时修改同一 working tree。

---

## 2. ACTIVE WRITER 权限

可以：

- 修改源码、新建文件、修改测试
- 安装依赖、执行 migration、Docker build/run
- 运行测试、修改文档
- `git add` / `git commit`

但必须遵守：当前 roadmap、`docs/WORK_AUTONOMY.md`、架构红线、安全规则、Git 纪律。

---

## 3. HOT STANDBY 权限

只能**读**：Git、`WORK_HANDOFF.md`、roadmap、`PROJECT_CONTEXT.md`、代码，并理解当前任务、准备接棒。

禁止：修改文件、`git add`、`git commit`、migration、依赖更新、formatter 全仓写入、数据库写操作、
覆盖 ACTIVE WRITER 的工作。

目标：**随时能接棒，但绝不并发写入。**

---

## 4. 本地单写入锁 `.agent/ACTIVE_WRITER`

本机锁文件（**不提交 Git**，已在 `.gitignore` 中忽略）：

```text
executor=workbuddy
status=ACTIVE
branch=master
head=<actual-head>
task=<current-task>
```

允许的 `status`：`ACTIVE` / `HANDOFF_PREPARING` / `HANDOFF_READY`。

**每次写文件前必须检查该文件。** 若显示另一个执行器且 `status=ACTIVE`，当前执行器禁止写入。

---

## 5. `WORK_HANDOFF.md` 固定格式

仓库根的 `WORK_HANDOFF.md` 为实时交接现场，**提交 Git**，固定结构：

```text
# BID-PLATFORM WORK HANDOFF

## Ownership
Previous Writer: Codex / WorkBuddy / NONE
Next Writer: Codex / WorkBuddy / UNASSIGNED
Handoff Status: ACTIVE / HANDOFF_PREPARING / READY_FOR_TAKEOVER / INTERRUPTED
Reason: normal / quota / manual-switch / blocker / unexpected-interruption

## Repository
Repository / Branch / HEAD / Working Tree: clean|dirty

## Current Roadmap Position
Phase / Version-Task / Task Status
(NOT_STARTED / IN_PROGRESS / VERIFYING / READY_TO_COMMIT / COMPLETED)

## Completed In Current Task
## Current Uncommitted Work   （file / purpose / state，无则 NONE）
## Tests Already Run          （Focused / Full / Strict / Compile / Security / Architecture / Real E2E）
## Known Failures             （无则 NONE）
## Exact Resume Point
## Next Exact Step
## Suggested Next Command
## Files Currently In Scope
## Do Not Repeat
## Blockers                    （NONE 或三类停止条件之一）
## Architecture / Security Notes
## Handoff Timestamp
```

---

## 6. HANDOFF 更新时机

ACTIVE WRITER **不能只在额度归零时才写 HANDOFF**，必须在以下节点更新：

开始新 TASK / 完成一个子阶段 / 执行 migration 后 / 全量回归后 / 发现重要 bug 后 / commit 后 /
准备切换执行器时。

目的：即使额度突然耗尽，另一执行器也能依靠最近 checkpoint 恢复现场。

---

## 7. 额度不足时的强制交接协议

判断额度即将不足时：**禁止开启新的大型任务**，立即进入 `HANDOFF_PREPARING`：

1. 停止扩大 scope
2. 保存当前文件
3. `git status`
4. `git diff`
5. 运行最低必要 focused tests
6. 判断是否达到安全 commit 点

逻辑单元完整 → `tests` → `git diff --check` → `commit`。
逻辑单元不完整 → **不要强行 commit**，保留 working tree。

**绝对禁止为了 clean tree 丢弃代码。**

随后更新 `WORK_HANDOFF.md`（HEAD、dirty/clean、当前 TASK、已完成、未完成、已跑测试、失败项、
Next Exact Step、Suggested Next Command），并把 `.agent/ACTIVE_WRITER` 置为 `status=HANDOFF_READY`。

---

## 8. 接棒规则

用户只需一句：

- `你现在从 Codex 接棒`
- `你现在从 WorkBuddy 接棒`

接棒者必须自动执行：

1. 读 `docs/DUAL_AGENT_PROTOCOL.md`
2. 读 `docs/WORK_AUTONOMY.md`
3. 读 `WORK_HANDOFF.md`
4. 读 `PROJECT_CONTEXT.md`
5. 读 `docs/roadmap.md`
6. 读 `docs/PROJECT_STATUS.md`（存在时）
7. `git status`
8. `git diff`
9. `git log -10 --oneline`
10. 检查 `.agent/ACTIVE_WRITER`

然后恢复：上一个执行器、当前 TASK、当前 HEAD、是否有未提交修改、已执行测试、Known Failures、
Exact Resume Point、Next Exact Step。

**禁止重新规划整个项目，禁止重复已完成工作。**

若 HANDOFF 与 Git 状态一致，将本地锁更新为本执行器 `status=ACTIVE`，直接从
`WORK_HANDOFF.md → Next Exact Step` 继续。

---

## 9. 异常中断恢复与状态优先级

若上一执行器突然中断、来不及置 `HANDOFF_READY`，接棒者用 `git status` / `git diff` /
最近 checkpoint / `git log` / roadmap / 相关代码恢复现场。

**状态优先级（从高到低）：**

```text
真实 Git / working tree
> WORK_HANDOFF.md
> docs/roadmap.md
> PROJECT_CONTEXT.md
> docs/PROJECT_STATUS.md
> 聊天记忆
```

不得因为 HANDOFF 滞后而删除 Git 中真实存在的修改。

---

## 10. Dirty / Clean Working Tree 规则

- **dirty**：默认视为上一执行器留下的未完成工作。先 `git diff` → 读 HANDOFF → 检查相关代码/测试，
  然后继续。**禁止直接清理。**
- **clean**：依据 `HEAD` + HANDOFF + roadmap 恢复；若当前 TASK 已完成，自动进入 roadmap 下一硬性
  未完成项。

---

## 11. Roadmap 连续执行

接棒目标不是只完成中断的 TASK，流程必须是：

```text
恢复现场 → 完成当前 TASK → focused tests → full regression → strict → compile
→ security → architecture → git diff --check → commit → 更新 HANDOFF
→ 读取 roadmap → 自动开始下一任务
```

**禁止完成一个 TASK 后询问"下一步做什么"** —— 自己读取 roadmap。

---

## 12. 共享架构红线

两个执行器都必须遵守：

**AI Chain（禁止绕过）：**

```text
Business → Agent → AI Gateway → Model Router → Provider Registry → Model Registry → Adapter → External Model
```

`Provider ≠ Model`。

**Tenant / RBAC：** Cross Tenant = DENY / 404；`platform_admin` 保持 system-level。

**MCP：**

```text
External Client → MCP → Authentication → Authorization → Task Scope → Business Service → Database
```

禁止 `WorkBuddy → DB`、禁止 `External AI → SQL`。

**Final：** `AI Recommendation ≠ Final`；只有 **Human Accept** 才能产生 Final。

**Knowledge Gate：**

```text
AI Result → Review → Simulation → Human Confirmation → Knowledge Deposit
```

**RAG：** 模型生成的 citation 不能直接信任；只有本次 recall 的 chunk 才能成为 verified citation。

---

## 13. 普通问题自行处理

以下不允许交回用户：普通 bug、failing tests、REST、React、SQLAlchemy、config、Docker、Redis、
CI、migration bug、普通 MCP 问题、normal refactor。

执行：`diagnose → fix → test → continue`。

---

## 14. 允许停止的唯一三种状态

只有以下三种才允许暂停对应任务：

- `ARCHITECTURE BLOCKER`
- `USER ACTION REQUIRED`
- `REAL INTEGRATION BLOCKED`

若某外部阻塞不影响其他任务，**继续所有独立可完成的工作**。

---

## 15. Git 规则

每次 commit 前：`git status` → `git diff` → `git diff --check`，并检查 secrets、`.env`、API key、
token、password、debug files、temp files、unrelated changes。

禁止：`git reset --hard`、`git clean -fd`、force push、覆盖未知修改。

---

## 16. 测试规则

正确验收：**新增测试 PASS；全量回归 ≥ 当前稳定基线；0 failed、0 errors。**
不要求测试数量恰好等于某个数字。

重要阶段：focused → full → strict → compile → security → architecture → real E2E → `git diff --check`。
