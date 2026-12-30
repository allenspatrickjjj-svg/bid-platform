# AUTONOMOUS EXECUTION ENGINE

> 真实执行器，不是文档约定。代码：`tools/autonomous/engine.py`；测试：`tools/autonomous/tests/test_engine.py`（**8 passed**）。
> 建立：2026-12-05 · HEAD `f41e77c`

## 1. 平台能力实测（先调查，后实现）

| 能力 | 实际结论 | 依据 |
|---|---|---|
| 后台任务 | 支持（本会话内 `run_in_background`） | 多次用于 API/构建 |
| 长时 Agent 常驻 | **不支持跨会话常驻**。单会话有执行预算，结束后进程退出 | 会话机制限制 |
| 任务完成后自动启动下一任务 | **会话内支持**（本引擎）；**跨会话**需外部触发 | 引擎 `run()` 循环 |
| 执行预算 | 支持（`--max-tasks` / `--max-seconds`） | 引擎实现 |
| 检查点恢复 | 支持（`state.json` 记录 Git HEAD + 文件哈希） | `_checkpoint()` |
| 任务调度 API | **有**：`automation` 支持一次性/重复调度，可在未来时间重新唤起会话 | 平台工具 |
| 失败重试 | 支持（可配），默认 BLOCKED 后跳过，不无限重试 | `pick_next()` 排除 BLOCKED |
| 从 SESSION_HANDOFF 恢复 | 支持（`resume` 读取检查点并回收陈旧领取） | `resume` 子命令 |
| 重复执行保护 | 支持（文件锁 + 状态机 + 已 COMPLETED 不重领） | `EngineLock` |
| 真实调度器/守护进程 | 无内置常驻守护 | — |

**诚实结论**：本平台**没有**"永续后台 Agent"。能实现的是
①会话内连续执行（已实现）；②跨会话续跑靠 `automation` 定时唤起或用户再次进入。

## 2. 状态机（由真实代码实现）

```
READY → CLAIMED → EXECUTING → VERIFYING → COMPLETED → NEXT_TASK
EXECUTING → BLOCKED → SAVE_CHECKPOINT → NEXT_TASK
EXECUTING → CHECKPOINT → YIELD → (resume) → RESTORE_CONTEXT → NEXT_TASK
manual 任务 → NEEDS_AGENT（绝不由引擎标 COMPLETED）
```

## 3. 数据与去重

- 队列：`.workbuddy/autonomous/queue.json`（任务 id 唯一，`add` 幂等）
- 状态：`state.json`（status/attempts/evidence/checkpoint/checkpoint_history）
- 日志：`log.jsonl`（每次迁移一行）
- 互斥：`engine.lock`（O_EXCL，防止两个执行器抢同一任务）
- 恢复：`resume` 把残留 `CLAIMED/EXECUTING` 回收为 READY，并核对 Git HEAD 漂移

## 4. 真实验收（三步演练，均真实执行）

### 演练一：自动推进 + 阻塞跳过

```
DEMO-1 (echo)  → COMPLETED
DEMO-2 (exit 7) → BLOCKED      ← 不阻断队列
DEMO-3 (echo)  → COMPLETED
```

### 演练二：预算耗尽 → 检查点 → 恢复 → 不重复

```
run --max-seconds 1 → YIELD reason=budget, checkpoint.reason=budget_exhausted, git_head=f41e77cb
resume             → RESTORE_CONTEXT, unclaimed=[]
第二次 run          → 只执行 B-2，B-1 attempts 仍为 1
```

### 演练三：单元测试

`tools/autonomous/tests/test_engine.py` → **8 passed**
（happy path、阻塞不阻断、BLOCKED 不重试、manual 不假完成、预算让出、resume 回收、add 幂等、依赖顺序）

## 5. 真实队列（已接入）

| ID | 任务 | 类型 | 状态 |
|---|---|---|---|
| REPAIR-16 | 技术分析条目评审入口 | manual | **COMPLETED**（本轮完成，证据见任务档案） |
| REPAIR-17 | 报价绑定分析版本 | manual | READY |
| REPAIR-18 | AI Provider 配置真实闭环 | manual | READY |

## 6. 跨会话续跑方案（需你决定）

`automation` 已可用，但目前**未创建任何调度**。可选：

- A（推荐）：每天/每几小时唤起一次，prompt 为"读取 SESSION_HANDOFF 与 engine 队列，执行 run --max-tasks 2"
- B：不自动唤起，由你手动进入会话续跑
- C：接入外部 cron/CI 调 `engine.py run`（引擎可独立运行，不依赖 agent）

引擎本身可在无 agent 的情况下跑 `command` 类型任务（如回归测试、构建、部署前检查），
`manual` 类型仍必须由 agent 或人完成。
