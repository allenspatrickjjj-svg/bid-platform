# API BATCH7 — REPAIR-47A-28 审计事务守卫扩面（agent_confirmation + platform_executor）

> 任务来源：`docs/API_BATCH7_REPAIR47A23.md` §7 局限 3 ——「静态守卫只扫 `routers/`，
> `agent_confirmation`(4) 与 `platform_executor`(3) 的站点未纳入自动守卫」。
> 本轮**不改业务代码**，只把已登记的人工风险升级为可重复执行、能阻止回归的自动守卫。
> 完成时间：2026-12-07 23:26 GMT+8（`date` 实测）· HEAD `f41e77c`（未变）· 未 stage / 未 commit / 未 push

---

## 0. 结论速览（用户指定七项，逐项如实）

| 项目 | 必须记录 |
|---|---|
| **覆盖站点** | **7 个**（`agent_confirmation` 4 + `platform_executor` 3），行号精确到：`execute_confirmed` L318/L325/L332、`consume_workflow_confirmation` L483、`execute_dispatch_platform` L146/L173/L178。R1 在范围内命中**恰好 7**；R3 另对 L173/L178 追加 `internal_commit`（同一行两种风险，不计入 7） |
| **自动守卫** | `backend/tests/audit_guard.py`（328 行，纯 AST，不连库、不 import 业务）：R1 顺序 / R2 静默吞 / R3 服务层内部提交（按 import 解析一层调用图）/ R4 权限异常降级 500；外加语义探测 `audit_helper_commits` 与可复用入口 `scan_tree` / `scan_file`。**未登记即红、登记须带理由与取证**，不自动放行 |
| **测试** | 47A-28 专项 **28 例全绿**、47A-23 **19 例全绿**、合并 **47 / 0 失败 / 0 错误 / 0 skip / 23.0s**；相关回归 **332 / 1 失败 / 0 错误 / 0 skip / 100.3s**，唯一红为已知 `ai.py::apply_review`（他会话 WIP，本轮未触碰）。全部由 JUnit XML 计数，非目测 |
| **风险分类** | 7 站点**全部 D 类**（需补偿机制）：外部副作用已真实发生、数据库回滚撤不回，且 `job.set_job_result` / `job.transition_job` **自身内部提交**使路由层前移审计**完全无效**。逐条依据与 AST 取证见 §3 |
| **未解决问题** | ①7 站点审计丢失风险**未修**（属 `REPAIR-47A-25` outbox/补偿，待批）；②`platform_executor` 两站点无法在路由层修复；③守卫局限：R3 只解析一层、嵌套函数会重复计数、R2 只认 `pass`/`...`；④`agent_confirmation` 的「审计在提交后」在**失败分支**上是有意为之，无法位移 |
| **架构审批** | **仍需批准**：`REPAIR-47A-24`(D3 服务层) / `47A-25`(D4 外部副作用) / `47A-26`(D5 v11) 全部维持 **NEEDS_APPROVAL**；本任务**未**改动任何审批状态，**未**引入双写/补偿队列、**未**改人工确认机制、**未**开放 Phase 10.4 |
| **Git** | HEAD `f41e77c`（未变）、分支 `master`、**staged 0**、dirty 346（多为他会话 WIP）；本轮新增文件 `?? tests/audit_guard.py`、`?? tests/test_repair47a28_audit_guard_scope.py`、`?? docs/API_BATCH7_REPAIR47A28.md`；`ai.py` 未触碰 |

---

## 1. 第一阶段：只读核查（全部结论均有命令级取证）

### 1.1 基线

```
git rev-parse --short HEAD                    → f41e77c
git diff --cached --name-only | wc -l         → 0
git status --porcelain | wc -l                → 344（本轮新增 2 个文件后 346）
```

### 1.2 决定性事实：两个 `_audit` **同形不同义**

这是本任务全部判断的前提，只看调用形态必错：

| 模块 | `_audit` 实现 | `audit_helper_commits` | 后果 |
|---|---|---|---|
| `agent_confirmation.py` | `db.add(AgentConfirmationEvent(...))`，**不提交** | `False` | 「提交在审计之前」= **两次事务**；提交责任本在调用方 |
| `platform_executor.py` | `audit_write(...)`，未传 `commit` → 默认 `commit=True` | `True` | 每次 `_audit` **本身就是一次独立提交** |

两者在调用点长得一模一样（都是 `_audit(db, ...)`），语义相反。守卫因此把该探测做成独立函数，并把结果写进**每一条**登记例外的 `evidence.helper_commits`，由 `test_classification_evidence_holds` 逐条回验 —— 一旦有人改了助手的提交语义，登记证据立刻失配变红。

### 1.3 七个站点逐项核实

| # | 位置 | 业务写入 | flush / commit 顺序 | 审计位置 | 服务层内部提交 | 外部 I/O | 业务成功但审计失败？ |
|---|---|---|---|---|---|---|---|
| 1 | `agent_confirmation.py::execute_confirmed` L318 | `record.status="consumed"`（ORM 对象级，L289-290） | L291 `db.commit()` **先提交**（行锁内消费凭据） | L318（参数校验失败分支） | 无（`_load_definition` / `task_package` / `rbac` 均不提交） | `execute_tool`（L316 已进入执行） | **是**：凭据已消费，审计失败只丢痕迹 |
| 2 | 同上 L325 | 同上 | 同上 + L322 前一分支提交 | L325（安全策略拒绝分支） | 无 | `execute_tool` | **是** |
| 3 | 同上 L332 | 同上 | 同上 + L322/L329 前两分支提交 | L332（成功分支 `consume`） | 无 | `execute_tool` | **是** |
| 4 | `agent_confirmation.py::consume_workflow_confirmation` L483 | 状态消费 | L454 `db.commit()` **先提交** | L483 | 无 | `execute_tool`（L482） | **是** |
| 5 | `platform_executor.py::execute_dispatch_platform` L146 | `attempt.status="FAILED"` + `failure` | L126 抢占提交 → L145 `db.commit()` **先提交** | L146（失败留痕） | 无（`svc.generate` 不碰 DB 事务） | `svc.generate`（**模型计费已发生**） | **是**：失败原因会丢 |
| 6 | 同上 L173 | `attempt.status="SUBMITTED"` + `digest` | L154-164 `transition_job`/`set_job_result` **内部各自提交** → L170 `db.commit()` | L173（成功留痕） | **有**：`job.set_job_result`、`job.transition_job`（AST 取证） | `svc.generate` | **是**，且**路由层无法修**（业务在更底层已提交） |
| 7 | 同上 L178 | 同上（takeover 分支） | 同上 | L178（接管留痕） | 同上 | 同上 | **是**，同上 |

补充事实：`execute_confirmed` 的 `_reject`（L250-256）是**审计在提交之前**（L251 审计 → L255 提交），因此**没有被 R1 命中** —— 守卫没有把「安全的失败路径」误报成缺陷，这一点由「范围内恰好 7 命中」间接证明。

---

## 2. 第二阶段：自动守卫的实现

### 2.1 四条规则（每条都对应一次真实缺陷，不是抽象最佳实践）

| 规则 | 检测逻辑 | 对应缺陷 |
|---|---|---|
| **R1 顺序** | 同一函数内，`_audit(...)` 之前出现提交调用（`db.commit(` / `_commit_operation(` / `commit_or_flush(` / `_commit(`），且该调用未显式写 `commit=False` | 审计与业务落在两次提交，业务先落库 → **假失败 + 重试重复写入** |
| **R2 静默** | `_audit` 助手的 `except` 处理器体只剩 `pass` / `...` | 审计丢失完全不可观测（REPAIR-47A-21 原始缺陷） |
| **R3 服务层内部提交** | `_audit` 之前调用了**自身含 commit** 的外部函数：按 `from X import f` / `import X as a` 解析到 `backend/<X>.py`，再判该函数体是否有提交 | 路由层把审计前移**无效**（`platform_executor` L173/L178 实证） |
| **R4 权限异常降级 500** | `except` 捕获名字含 `Permission/Forbidden/Unauthorized/NotAuthorized/AccessDenied/Authorization` 的异常，且处理器体内把状态码写成 500 | 权限拒绝被伪装成服务端故障，客户端中断言「不是权限问题」 |

**关键约束：未经批准的事务模式必须明确报错。** `test_no_unregistered_findings` 要求「范围内每个命中都必须在 `APPROVED` 登记表里」，未登记直接红；`test_registry_is_not_stale` 反向要求「登记表里每一条都必须在代码里仍然命中」，代码改好了就必须同步删登记 —— 两个方向都堵死，allowlist 无法悄悄膨胀。

### 2.2 实现过程中被负向控制抓出的两个真问题（诚实记录）

**问题 A：R3 用「函数内首个审计点」作比较基准 → 漏检。**
初始实现只拿函数里第一个 `_audit` 的行号与提交调用比较。`execute_dispatch_platform` 里 L146 是「失败分支的审计」（早于 L154-164 的服务调用），于是 L173/L178 整段**没被检查**，R3 报 0 命中。改为**逐个审计点**比较后，L173/L178 才命中 `committing_calls=job.set_job_result,job.transition_job`。若不做负向控制，这个漏检会以「测试全绿」的形式长期潜伏。

**问题 B：R4 只查位置参数 → 真实写法整体漏检。**
`_has_500` 原来只看 `sub.args` 里的常量 500，于是 `HTTPException(500, 'x')` 命中，而本仓**几乎所有真实代码**是 `HTTPException(status_code=500, detail=...)` 关键字形式 → **命中为空**。测试当时是绿的（用例自己用了位置参数形态），属典型「测试绿但守卫没用」。已修：位置参数 + `status_code`/`code` 关键字 + `HTTP_500_INTERNAL_SERVER_ERROR` / `status.HTTP_500_...` 名字形态，并补 3 条用例（关键字形态 3 种必须命中、403 必须不命中）。

**问题 C（口径而非缺陷）：R2 的行号归属。**
`ExceptHandler.lineno` 指向 `except` 关键字行，不是 `pass` 行。用例最初把预期写成 `pass` 行而失败，属**断言对 AST 行归属的误解**，不是检测失效；已按实现口径固化（并对 `detail` 加断言，防止把「任何 except」都算命中），同时补 `...` 体命中与非空体不命中的精度用例。

### 2.3 去重与已知局限

新增 `_dedupe`：只去掉 `(func, lineno, kind)` 完全相同的记录。**嵌套函数**的审计点会被内层、外层各报一次（函数名不同 → 保留双条），这是刻意取舍（宁多报不漏报），已写入模块 docstring 与 §5 局限。两个受管模块当前**无嵌套函数**，故 7 的计数是精确的。

---

## 3. 第三阶段：风险分类（沿用 47A-23 的 A–E）

| 站点 | 分类 | 依据（含 AST 取证） | 处置 |
|---|---|---|---|
| `agent_confirmation` L318/L325/L332/L483 | **D** | ①`helper_commits=False` → 审计与该分支的提交是两次事务；②业务（凭据消费）已在 L291 / L454 **提交**；③`execute_tool` 是真实外部副作用，回滚撤不回；④单次凭据使**重试不会重复执行**（安全性优于普通端点），但审计会**静默丢失** → 违反 C 类「必须失败关闭」的可行性前提 | **只登记，不实施**；`blocked_by = REPAIR-47A-25` |
| `platform_executor` L146 | **D** | ①`helper_commits=True` → 该 `_audit` 自身即独立提交；②`svc.generate` **已真实调用**（模型计费已发生）；③L145 已把 attempt 置 FAILED 并提交；④审计失败 = 失败原因彻底丢失 | 同上 |
| `platform_executor` L173/L178 | **D**（+ **E** 属性） | ①`internal_commit` 取证：`job.set_job_result` / `job.transition_job` 各自内部提交，**路由层前移审计完全无效**；②L170 已提交 SUBMITTED；③成功留痕只能靠补偿重放 | 同上；「让服务层只 flush」属 D3 改造（`REPAIR-47A-24`），**本轮不实施** |

**为什么不按 C 类「失败关闭」处理**：C 类的前提是「失败关闭不造成不可逆副作用」。这 7 个站点的业务提交或外部调用**已经发生**，此时让端点 500 只会制造「假失败」（客户端重试、模型重复计费、凭据却已消费）—— 这正是 47A-23 D2 明令禁止的三种「修法」之一。故只能归 D。

**明确不做的事**（遵守指令边界）：不批量重构服务层事务、不改已提交业务的事务语义、不引入双写、不引入补偿队列、不改人工确认机制、不开放 Phase 10.4。

---

## 4. 第四阶段：测试验收（真实退出码 + JUnit XML）

### 4.1 计数（不是目测）

```
47A-28 专项  tests=28  failures=0  errors=0  skipped=0  time=7.1s   exit=0
47A-23 回归  tests=19  failures=0  errors=0  skipped=0              exit=0
合并          tests=47  failures=0  errors=0  skipped=0  time=23.0s  exit=0
相关回归      tests=332 failures=1  errors=0  skipped=0  time=100.3s exit=1（唯一红为已知项）
```

47A-28 的 28 例构成：`TestScopeCoverage` 5、`TestRegistryQuality` 1+4+3、`TestGuardSelfCheck` 14、`TestCrossCheckWith47A23` 1。

相关回归文件（13 个）：`repair47a28` / `repair47a23` / `phase38_milestones` / `phase39_inquiry` / `phase39_logistics` / `phase42_audit_coverage` / `phase57_inquiry_letters` / `repair47a21` / `repair47a22` / `agent_confirmation` / `phase49_platform_executor` / `phase52_fallback_scan` / `test_test_isolation`。CI 同级旗标（`-W error` + 三条 ignore）全程启用。

### 4.2 逐项对照用户七条要求

| # | 要求 | 结论 | 证据 |
|---|---|---|---|
| 1 | 七个站点全部进入自动化守卫 | **PASS** | `test_seven_audit_sites_are_guarded`：R1 在 `SCOPE` 两文件上命中**恰好 7**（4+3）且逐行号登记 |
| 2 | 人为构造违规代码时守卫能失败 | **PASS** | 合成用例（R1/R2/R3/R4 各 1 例以上）+ **真实模块文本注入**负向控制：在 `agent_confirmation.py` 的 7 个 `_audit` 前插 `db.commit()` → R1 由 4 变 9 命中（新增 L200/253/321/329/337/398/490） |
| 3 | 正确事务模式能通过 | **PASS** | `test_passes_on_audit_before_commit`、`test_passes_on_explicitly_deferred_commit`（`commit=False` 不误报）；负向控制里 `R1 CLEAN` 与 `R4 CLEAN403` 均为 0 命中 |
| 4 | 静默吞审计异常能被识别 | **PASS** | `test_detects_silent_swallow` + `...` 体 + 非空体不误报；真实模块注入 → `[('_audit', 119)]` |
| 5 | 服务层内部提交不能被误判为同事务 | **PASS** | `test_detects_internal_commit_callee` 命中 `job.set_job_result`；`test_does_not_flag_non_committing_callee` 证明 `rbac.has_permission`（不提交）不误报；两个真实站点 L173/L178 带 `committing_calls=` 取证 |
| 6 | 已登记的批准例外能被准确识别 | **PASS** | `test_registry_kinds_are_exact`（kind 必须与实际命中一致）、`test_registry_is_not_stale`（改好了必须删登记）、`test_entries_are_actionable`（classes 合法 / reason ≥20 字符 / blocked_by 前缀 / 必有 evidence） |
| 7 | 47A-23 守卫回归不退化 | **PASS** | 47A-23 **19/19 全绿**；且 `test_scanner_agrees_with_47a23_on_routers` 让**两套独立实现**扫描 `routers/*.py` 必须给出完全相同结果（互为交叉验证，任一方被改坏都会被这条抓到） |

> **SQLite / PostgreSQL 证据之分**：本任务守卫是**纯 AST 静态分析，零数据库行为**，因此不存在「以 SQLite 替代 PG 事务验证」的问题。47A-23 的 PG 11 场景结论来自 `REPAIR-47A-27`（PG 16.15，隔离库 `r47a23`，19/19 全绿 200.8s），本任务**未新增**也未**复活**任何 PG 结论。

---

## 5. 未解决问题（原因 + 后续依赖）

1. **7 站点的审计丢失风险仍在线上**。原因：外部副作用（工具执行、模型计费）与凭据消费已提交，无回滚能力。依赖 `REPAIR-47A-25`（outbox / 补偿）审批；本任务**只登记，不实施**。
2. **`platform_executor` L173/L178 无法在路由层修**。`job.set_job_result` / `transition_job` 在服务层内部提交，路由层无论如何前移审计都晚于业务提交。根治需服务层改「只 flush、端点提交」→ 属 `REPAIR-47A-24`（D3）。
3. **守卫自身三个局限**：R3 只解析一层调用（不递归闭包）；嵌套函数的审计点会重复计数；R2 只认 `pass` / `...`（`logging.debug` 之类的「形式上有语句、实质无处置」不会被判为静默）。均已在模块 docstring 与本节显式标注，未用放宽 allowlist 的方式掩盖。
4. **`agent_confirmation` 的失败分支审计无法位移**：L318/325 是 `except` 分支内的审计，业务消费在 L291 已完成，位移审计无从谈起（这是分类为 D 的根因，不是遗漏）。
5. **引擎证据字段的引用误标（自我纠正）**：`REPAIR-47A-28` 登记时的 evidence 写「缺口来源 `docs/adr-phase-47a-23-audit-transaction.md` §7 局限3」，实际该 ADR **没有**「局限」章节（§7 是 D5），缺口原文在第 `docs/API_BATCH7_REPAIR47A23.md` §7 局限 3。本轮已订正（见 §6），不影响任务范围。

---

## 6. 文档、引擎与检查点

- 新增 `docs/API_BATCH7_REPAIR47A28.md`（本文）
- `docs/SESSION_HANDOFF.md` 新增 §3.52
- `docs/AUTONOMOUS_DEVELOPMENT_BACKLOG.md` 新增「2026-12-07 REPAIR-47A-28」台账
- `docs/PLATFORM_CAPABILITY_MATRIX.md` 新增 47A-28 补充
- `docs/adr-phase-47a-23-audit-transaction.md`：仅在 §8 残余风险**追加证据**（守卫已扩面、7 站点已自动登记），**不改** D3/D4/D5 的 PENDING APPROVAL 状态
- 执行引擎：`REPAIR-47A-28` → `COMPLETED`（evidence 已订正缺口引用），并写入 checkpoint

---

## 7. 三条经验

1. **「守卫有测试」不等于「守卫有用」。** R4 的用例自己用了 `HTTPException(500, 'x')` 位置参数形态，于是测试全绿，而真实代码的 `status_code=500` 关键字写法**一条都抓不到**。防线不是「有没有针对规则的测试」，而是「测试用的是不是生产真实形态」—— 所以负向控制必须在**真实模块文本**上注入，而不是只在合成片段上跑。
2. **多个审计点的函数，比较基准必须逐点，不能取首个。** R3 用「函数内第一个 `_audit`」当基准，让 `execute_dispatch_platform` 里 L173/L178 整段逃过检查，症状却是「0 命中、测试通过」。凡是「早失败分支先审计、正常路径后审计」的函数，取首点必然漏检。
3. **同形不同义的助手必须用语义探测，不能靠命名和调用形态。** `agent_confirmation._audit` 只 `db.add`，`platform_executor._audit` 默认 `commit=True`，调用点长大一模一样。判断口径一旦套错，整批结论会反 —— 把 `helper_commits` 做成独立函数并写进每条登记取证，才能让「以后有人改了助手语义」这件事自动变红。
