# PROJECT STATUS — 双执行器运行状态

本文件**只记录执行状态与指针**，不承载详细进度（详细进度见 `docs/roadmap.md`、
`PROJECT_CONTEXT.md`、`docs/current-status.md`）。

Dual-Agent Protocol:
ENABLED

Protocol:
docs/DUAL_AGENT_PROTOCOL.md

Current Handoff:
WORK_HANDOFF.md

Autonomy Contract:
docs/WORK_AUTONOMY.md

Current Roadmap State:
Phase 17 SEALED; V1.0.0 released. Phase 19.1–19.4 repository governance artifacts and non-production validation are complete; cloud/provider/region, real infrastructure, credentials, people and production authorization remain pending decisions.

## 规则要点

- 任意时刻只有一个 ACTIVE WRITER 修改 working tree，另一个为 HOT STANDBY（只读）。
- 接棒者必须先读 `WORK_HANDOFF.md` → `docs/DUAL_AGENT_PROTOCOL.md` → `docs/WORK_AUTONOMY.md`
  → `PROJECT_CONTEXT.md` → `docs/roadmap.md`，再执行 `git status` / `git diff` / `git log`。
- 现场优先级：**真实 Git / working tree > WORK_HANDOFF.md > roadmap > PROJECT_CONTEXT.md >
  本文件 > 聊天记忆**。
- 本机锁 `.agent/ACTIVE_WRITER` 属于临时本机状态，**不写入本文件、不提交 Git**。
- 只有 `ARCHITECTURE BLOCKER` / `USER ACTION REQUIRED` / `REAL INTEGRATION BLOCKED`
  三种状态允许暂停对应任务；其余独立工作继续自主推进。
