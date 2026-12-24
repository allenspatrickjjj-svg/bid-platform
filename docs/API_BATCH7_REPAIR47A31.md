# REPAIR-47A-31：全仓审计写入覆盖率与自动守卫盲区治理

> 状态：**COMPLETED（静态守卫修复 + 专项 32 例 + 回归 147 例全绿；U 类与 6 项缺陷按指令保留）**
> 任务编号：`REPAIR-47A-31`｜引擎状态：`CLAIMED` → **`COMPLETED`**（见 §12 检查点）
> 基线：`HEAD=f41e77c`（master）｜`git diff --cached` 为空｜本轮**未 stage / 未 commit / 未 push**
> 报告时间：2026-12-09（GMT+8）
> 证据文件：`D:/r47a31_scan2.json`、`r47a31_r1_candidates.json`、`r47a31_phase3.json`、
> `r47a31_matrix.json`、`r47a31_phase23_evidence.md`、`r47a31_phase4_matrix.md`、
> `r47a31_negctl.py`、`r47a31_reg.xml`、`r47a31_p42.xml`、`r47a31_30.xml`

---

## 0. 一句话结论

**现有审计自动守卫只覆盖「单个函数内、两个入口名、裸名调用」这一狭窄切片。**

全仓实测 **48 个审计入口、322 个审计调用点**，其中：

- R1 结构上能看到的只有 **190 个**（`_audit` 裸名 172 + `record_audit` 裸名 18），
  剩余 **132 个**（13 种入口名 + 所有属性形式）**从来不在任何规则视野里**；
- 按「审计是否与业务同一次事务」统一口径分类，**A 44 / B 14 / C 23 / D 32 / E 0 / U 209**，
  **U 占 64.9%** —— 仓库里没有任何机器可验证的结论能证明这 209 个审计点与业务同事务。

本轮**没有**把 U 批量升级为 A/D。本轮修的是守卫自身的实现缺陷，并新增两条能覆盖真实缺陷的规则。

---

## 1. 基线核实（第一阶段）

| 项 | 实测 |
|---|---|
| 引擎任务 | 65 个：`COMPLETED 58` / `BLOCKED 1`（REPAIR-19）/ `NEEDS_APPROVAL 6`（34B、46、47A-20、47A-24、47A-25、47A-26） |
| READY 任务 | **0 个** → 按实际缺口登记 `REPAIR-47A-31` 并领取（`CLAIMED`，`2026-12-09T22:12:03`） |
| Git | `HEAD=f41e77c`、`master`、staged **0**、dirty **352**（tracked 108 / untracked 242） |
| 他会话 WIP | `backend/routers/ai.py` 6/64（mtime 2026-11-15，**未触碰**） |
| 本任务 WIP | `backend/routers/projects.py` 251/19（47A-30B 产物，**未再修改**） |
| 容器 | `m1a2-pg` Up（PG 16.15）；`local-prod` 系列 Up 2 days（**未启停**）；`r005p12-bid` Restarting（与本轮无关） |

---

## 2. 审计存储面：7 个写入位置，其中 2 个是空的

| # | 存储 | 写入函数 | 提交语义 | 现有守卫 |
|---|---|---|---|---|
| 1 | `audit_logs` (`AuditLog`) | `record_audit`、`external_agent_gateway._write_audit`、`proposal_generation_orchestrator._write_audit`、`mcp_tools._audit`、`mcp_tools._audit_draft_denied` | 见 §4 | 部分 |
| 2 | `governance_events` | `governance._event`（被 `routers/auth._security_event` 复用） | 仅 `db.add`，不 flush 不 commit | **无** |
| 3 | `agent_confirmation_events` | `agent_confirmation._audit` | 仅 `db.add` | 仅 R1 部分 |
| 4 | `ai_execution_events` | `ai/execution_persistence.persist_audit_event` | `add + flush` | **无** |
| 5 | `claim_audits` | `claim_audit.py` 直接构造 | `add + commit` | **无**（领域表） |
| 6 | `identity_binding_events` | `identity_binding.py` 4 处 | `add + commit` | **无**（领域表） |
| 7 | **（无表）** | `agent_governance.AgentAuditCenter.record_event` | **只 append 到内存列表** | **无** |

`AuditLog` 的直接构造点全仓仅 **5 处**，没有第 8 个隐藏写入点。

---

## 3. 入口与调用点（第二、四阶段）

| 指标 | 数值 |
|---|---|
| 审计入口（函数定义） | **48** |
| 审计调用点（去重后） | **322** |
| 裸名调用 | 256 |
| 属性调用（`self.x(...)` / `mod.x(...)`） | 66 |
| R1 结构上可见 | **190** |
| R1 结构上不可见 | **132** |
| R6（新增规则）命中 | **14** |
| R7（新增规则）命中 | **2** |

口径说明：`D:/r47a31_r1.py` 的原始遍历会因嵌套函数把同一审计点内外层各记一次（+2），
**322 为去重后的权威值**，324 为未去重的原始条数。

### 3.1 入口名分布（前 10）

| 入口名 | 调用点 | 原 R1 是否识别 |
|---|---|---|
| `_audit` | 181 | 仅裸名 172；**9 处属性形式此前完全不可见** |
| `audit_write` | 32 | 仅 R5 |
| `_write_audit` | 22 | **否**（全属性形式） |
| `record_audit` | 18 | 是 |
| `_event` | 15 | **否** |
| `_audit_denied` | 10 | **否** |
| `_audit_draft_denied` | 9 | **否** |
| `_log_audit_event` | 8 | **否** |
| `_audit_write` | 8 | **否** |
| `_audit_account` | 7 | **否** |

### 3.2 A–U 分类（统一口径：**按调用点**，不按函数、不按文件）

| 类 | 定义 | 数量 | 占比 |
|---|---|---|---|
| **A** | 审计与业务同一次提交 | 44 | 13.7% |
| **B** | 业务先提交、审计独立提交 | 14 | 4.3% |
| **C** | 审计先独立提交、业务后提交 | 23 | 7.1% |
| **D** | 已批准例外（47A-23 台账 / 47A-28） | 32 | 9.9% |
| **E** | 不承担业务事务原子性 | 0 | 0.0% |
| **U** | 未定性（提交点在服务层/调用方，静态不可见） | **209** | **64.9%** |

U 细分：U-1 路由端点 160、U-2 `mcp_tools` 28、U-3 领域/基础设施 18、U-4 其它 3。

**没有把 U 转成 A 或 D。** E 类按严格口径判为 0：领域表与内存实现不作为「无需审计」放行。

---

## 4. R1–R5 十类盲区（第三阶段，逐类实测）

| # | 盲区 | 实测结论 | 证据 |
|---|---|---|---|
| ① | 不同入口名漏检 | `AUDIT_ENTRY_NAMES` 只有 2 个名字；**13 个入口名、132 个调用点**不可见 | `scan2.json` |
| ② | import 别名 / 跨模块 | 仓内别名导入 **0 处**；但 `_audit_calls` 原实现只匹配 `ast.Name`，`self._audit(...)` **100% 不可见** | `audit_guard.py:105`（修复前） |
| ③ | 多层包装 | 3 条两跳委托链：`_audit_account→_security_event→_event`、`_log_audit_event→persist_audit_event`、30 个路由 `_audit→record_audit` | 源码直读 |
| ④ | 位置参数 vs 关键字 | 仓内 `commit=False` 23 处全为关键字，当前无漏检；但判定是字符串匹配，变量传参会静默失配 | `grep -rn "commit=False" routers/` |
| ⑤ | 嵌套函数重复/漏检 | 2 处审计调用落在嵌套函数（`agent_confirmation._reject`），`_funcs` 用 `ast.walk` → 内外层重复计数 | `phase3.json` |
| ⑥ | 动态调用 / 装饰器 | `getattr(...)(...)` 审计派发 **0 处**；无 `partial` 包装。当前无样本，结构不设防 | `grep` |
| ⑦ | 服务层内部提交 | **真实命中**：`advance_section_external:720` 调用 `gateway.import_result_as_draft()`，后者内部 `db.commit()`，同一 Session → 事务被切两段，审计只覆盖后半段 | 源码 + `_external_gateway()` L462 |
| ⑧ | 助手默认 commit 参数 | **36 个入口自带提交，R5 只认 2 个**；30 个路由 `_audit` 全部转发 `audit_write` 且不传 `commit=False` | `phase3.json` |
| ⑨ | 异常中的隐式降级 | 空 except 的其它入口 **0 处**；但 R2 原实现硬编码 `fn.name != "_audit"`，结构性不可测。另有 2 处「降级为 logger.error」属 47A-21 审查过的 D 类 | `routers/import_intel.py:26`、`scoring_workbench.py:35` |
| ⑩ | 跨租户 / 跨项目关联 | **无任何规则**。只有 `routers/v11._audit` 与 `routers/projects` 写 `project_id`；`record_audit` 只校验租户存在，不校验 `entity_id` 归属 | `grep project_id=` |

### 4.1 盲区 ⑦ 的完整代码事实

```python
# proposal_generation_orchestrator.py::advance_section_external
gateway = self._external_gateway()              # L719 → ExternalAgentGateway(self.db, ...)
imported = gateway.import_result_as_draft(...)  # L720 → 内部 L809 self.db.commit()
st.external_agent_draft_id = imported["draft_id"]   # L721 在「已提交」之后继续改 st
...
self._write_audit(...)                          # L735 审计只覆盖后半段
self.db.commit()                                # L745
```

`_external_gateway()` 在未注入 factory 时返回 `ExternalAgentGateway(self.db, gw_auth)`
（L462），**共用同一 Session**。若进程在 L720~L745 之间崩溃，DB 会留下「草稿已导入、
章节状态已推进」但**没有 `section_external_imported` 审计**。R3 看不见：commit 在第二层。

### 4.2 R1 台账的真相

`routers/` 的 R1 全绿依赖 `ALLOWED_POST_COMMIT_AUDIT`（**26 个函数键**）。这些条目的理由多为
「C 类，改法需评审」「服务层提交时机待逐点核实」——**是已知未修缺陷的登记，不是已证明无害**。
`routers/crud.py` 在旧口径下命中 **0**，因为它叫 `_audit_write`。

---

## 5. 真实负向控制（第五阶段）

方法：真实业务模块 → 复制到仓库外 `D:/r47a31_negctl/` → 注入 → 校验 sha256 变化 → 跑守卫 →
从仓库原件恢复 → 校验 sha256 回到基线，且**仓库文件全程未变**。

| # | 注入内容 | 预期 | 实测 | sha256（前 16 位） |
|---|---|---|---|---|
| N1 | 业务 `db.commit()` → 裸名 `_audit(...)` | 抓红（R1） | **CAUGHT** `post_commit_audit` | `fbc914b0…`→`74fa908f…` |
| N2 | 同形态改用 `_audit_write` | 漏检（盲区①） | **NOT-CAUGHT** | `fbc914b0…`→`3c147fdf…` |
| N3 | `self.db.commit()` → `self._audit(...)` | 漏检（盲区②） | **NOT-CAUGHT** | `fbc914b0…`→`aa1a4048…` |
| N4 | 名为 `_audit` 的函数内 `except: pass` | 抓红（R2） | **CAUGHT** `silent_swallow` | `fbc914b0…`→`84b2013d…` |
| N5 | `_write_audit` 名下 `except: pass` | 漏检（盲区⑨） | **NOT-CAUGHT** | `d9ab6389…`→`312d4932…` |
| N6 | 同函数 `db.commit()` + `audit_write` 未传 `commit=False` | 抓红（R5） | **CAUGHT** `audit_entry_self_commits` | `fbc914b0…`→`10aaefc4…` |
| N6b | 审计在 commit **之前**、助手内部默认自提交 | 漏检（盲区⑧） | **NOT-CAUGHT** | `fbc914b0…`→`ab312cd0…` |
| N7 | `_audit` 前调用**两层**包装的提交函数 | 漏检（盲区⑦） | **NOT-CAUGHT** | `fbc914b0…`→`d5276fe4…` |
| N8 | 名为写审计、函数体 `pass` | 漏检（无规则） | **NOT-CAUGHT** | `d9768ce7…`→`f1b1d1bf…` |
| N9 | 捕获 `PermissionError` 后返回 500 | 抓红（R4） | **CAUGHT** `permission_as_500` | `fbc914b0…`→`33ec1f4f…` |
| N10 | **不注入**，直接扫仓库真实文件 | 真实缺陷不可见 | `crud.py`/`proposal_generation.py`/`mcp_tools.py` 均 **0 命中** | — |

收尾断言：`repo files untouched: True`（10 个副本与仓库原件 sha256 全等）。
**每次注入都验证了目标文件字节确实发生变化**，不是凭测试输出显示 FAIL 就下结论。

N6b 是关键证据：`routers/milestones` 等被 47A-23 判定「已修复（审计先于提交）」的函数，
真实形态正是「审计在 commit 之前、助手默认自提交」——**方向反了，原子性仍不成立**，而守卫静默。

---

## 6. 本轮修复（第六阶段，只改静态守卫）

改动文件 2 个（均为**未跟踪**文件，不涉及已跟踪业务代码）：

### 6.1 `backend/tests/audit_guard.py`

| 改动 | 内容 | 影响 |
|---|---|---|
| 修复实现缺陷 | `_audit_calls` 支持 `ast.Attribute`，不再只用 `getattr(func,"id")` | `self._audit(...)` 等 66 个属性调用点从不可见变为可见；routers 属性调用为 0，**47A-23 交叉验证不失配** |
| 扩展 R2 | `silent_audit_swallow` 从硬编码 `_audit` 改为 `AUDIT_ENTRY_NAMES_EXTENDED` | 新增命中 **0**（其余助手的 except 都非空体），但结构不再漏检 |
| 新增 R6 | `unregistered_entry_post_commit`：未登记入口 + 业务已提交 + 助手确实自提交 | 命中 **14**（4 D + 10 C） |
| 新增 R7 | `audit_entry_without_write`：名为写审计但无 add/commit/flush 也无委托 | 命中 **2**（两处空实现） |
| 常量 | 新增 `AUDIT_ENTRY_NAMES_EXTENDED`（13 名）、`WRITE_CHECK_ENTRY_NAMES`、`_WRITE_CALLS` | 识别用清单，不是豁免清单 |

`AUDIT_ENTRY_NAMES` **保持 `("_audit", "record_audit")` 不变** —— 47A-23 的交叉验证依赖它。

### 6.2 `backend/tests/test_repair47a31_audit_coverage_matrix.py`（新增，32 例）

| 类 | 例数 | 覆盖 |
|---|---|---|
| `TestEntryRecognition` | 3 | 13 个入口名全覆盖；R1 默认名不变；`_event`/`record_event` 不进 R6 |
| `TestAttributeFormVisibility` | 3 | 属性形式被收集、参与 R1、裸名不受影响 |
| `TestHelperSemanticsNotByName` | 5 | `crud._audit_write`/`auth._audit_account`/`proposal._audit_route` 自提交；gateway/orchestrator `_write_audit` 不自提交 |
| `TestR6RealSites` | 6 | 命中集与台账**双向**相等、行号不漂移、分类合法、每条有理由、C 类恰为 10 且 crud 8 + proposal 2、D 类恰为 auth 4 |
| `TestR7RealSites` | 2 | 命中集与台账相等；`_log_checkpoint_to_audit` 函数体确为 `pass` |
| `TestNegativeControls` | 10 | R6 四正四反、R7 三正三反、R2 两例 |
| `TestNoContractDrift` | 3 | 47A-28 仍 7 站点、routers 与 47A-23 逐条一致、R6 扩展不泄漏进 R1 |

---

## 7. 回归（第七阶段）

| 套件 | tests | failures | errors | skipped | 时间 | 退出码 |
|---|---|---|---|---|---|---|
| 新增 47A-31 | 32 | 0 | 0 | 0 | — | **0** |
| 47A-23 + 47A-28 + 47A-29 + 47A-21 + 隔离守卫 + 47A-31（`-W error`，含 CI 同级忽略） | **128** | **0** | **0** | **0** | 80.961s | **0** |
| `test_phase42_audit_coverage`（审计基础设施） | 56 | **1（已知红灯）** | 0 | 0 | 4.798s | 1 |
| 47A-30 开标结果原子性（SQLite） | **19** | **0** | **0** | **0** | 293.280s | **0** |

`git diff --check` → **exit 0**；两个改动文件无行尾空白、无 tab、CRLF 一致。

### 7.1 已知红灯（**不属于本轮**，单独列出，未修、未豁免）

`test_phase42_audit_coverage.py::test_service_layer_audit_chain[ai.py]`
→ `AssertionError: ai.py::apply_review 路由已不存在，请更新映射`

取证（与本轮基线一致，未变化）：

| 检查 | 结果 |
|---|---|
| 工作树 `grep -c "def apply_review" backend/routers/ai.py` | 0 |
| `git show HEAD:backend/routers/ai.py` 中同名函数 | 1 |
| `git diff --numstat -- backend/routers/ai.py` | 6/64（他会话 WIP，mtime 2026-11-15） |

本轮**未触碰** `ai.py`、未修改该测试、未添加豁免。

---

## 8. 新发现的业务缺陷（已保留证据，**本轮不修**）

| # | 位置 | 性质 | 独立任务 |
|---|---|---|---|
| F-1 | `agent_governance/audit_center.py:106-140` | 「Agent 审计中心」只写内存列表，每请求新建实例 → 请求结束即丢弃；`__tests__` 的 append-only 用例只验证内存对象 | **REPAIR-47A-32** |
| F-2 | `execution_runtime/checkpoint.py:283-289` | 名为写审计，函数体为注释 + `pass`（原文 "In real implementation, add to audit logs"），1 处调用方以为已落库 | **REPAIR-47A-32** |
| F-3 | `routers/crud.py` 8 处 | 业务两次 `commit()` → `_audit_write` 转发 `record_audit` 默认提交；审计与业务两次事务；`delete_entity` 的 L303 commit 因审计已自提交而成空操作 | **REPAIR-47A-33** |
| F-4 | `routers/proposal_generation.py:718/806` | `db.commit()` → `_audit_route`（默认 `commit=True`）→ 函数后无提交 | **REPAIR-47A-33** |
| F-5 | `proposal_generation_orchestrator.py:720` | 嵌套 Session `commit()` 把事务切两段，审计只覆盖后半段 | **REPAIR-47A-34** |
| F-6 | 30 个路由 `_audit` 助手 | 全部默认自提交 → 「审计先提交、业务后提交」，47A-23 的「已修复」只改了顺序 | **REPAIR-47A-34** |

三个任务均以 `--kind manual` 登记（`REPAIR-47A-32/33/34`），未指定执行时间，
**未改变任何既有任务的审批状态**。

---

## 9. 未完成 / 未运行（诚实标注）

| 项 | 状态 | 原因 |
|---|---|---|
| PostgreSQL 实库验证 | **NOT_RUN** | 本轮只改静态守卫与新增静态测试，无业务事务代码变更；按指令「只修改静态守卫不需要为形式完整而启动 PostgreSQL」 |
| 全量 pytest（约 1400 例） | **NOT_RUN** | 单次约 50 分钟；本轮按受影响面选跑 128 例 + 专项 56 例 + 47A-30 |
| U 类 209 项的逐点定性 | **PARTIAL** | 需要跨函数/动态调用链分析，本轮只做到「按入口与文件聚类 + 抽样核实」 |
| 盲区 ⑩ 的静态规则 | **NOT_IMPLEMENTED** | 跨租户/跨项目归属需要运行期断言或更复杂的桥表解析，超出最小修复范围 |
| F-1～F-6 修复 | **NOT_STARTED** | 见 §8，已登记独立任务 |
| 引擎状态置 COMPLETED | **DONE** | 见 §12 检查点（`mark` 写入） |

---

## 10. 复现命令

```bash
cd D:/bid-platform/bid-platform/backend
PY=C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe

python D:/r47a31_scan2.py        # 48 入口 / 322 调用点
python D:/r47a31_r1.py           # R1 可见性窗口 190 / 132
python D:/r47a31_phase3.py       # 自带提交 36 vs R5 覆盖 2
python D:/r47a31_matrix.py       # A44 B14 C23 D32 E0 U209
python D:/r47a31_negctl.py       # 10 项负向控制 + 仓库未被污染断言

$PY -m pytest tests/test_repair47a31_audit_coverage_matrix.py -q
$PY -m pytest tests/test_repair47a23_audit_transaction.py \
              tests/test_repair47a28_audit_guard_scope.py \
              tests/test_repair47a29_knowledge_trace_atomicity.py \
              tests/test_repair47a21_audit_swallow.py \
              tests/test_test_isolation.py -q -W error
```

---

## 11. 三条经验

1. **「名字白名单」永远追不上真实代码的命名多样性。** 本轮实测 13 个入口名、132 个调用点
   因为一份两元素元组而结构性不可见；更糟的是实现层还只匹配裸名，把 `self._audit(...)`
   也一起漏掉。守卫的范围必须由**普查数据**定义，而不是由最初写规则时想到的几个名字定义。

2. **静态守卫只能证明「结构像」，不能证明「真的写了」。** `_log_checkpoint_to_audit` 是
   `pass`、`AgentAuditCenter` 只写内存——两条都是「调用点完美、落库为零」，前五条规则
   一条都发现不了。R7 是本轮唯一新增的「看被调用者」规则，也是本轮最有价值的一条。

3. **台账不是豁免，是欠条。** 47A-23 的 26 条 `ALLOWED_POST_COMMIT_AUDIT` 理由写着
   「C 类，改法需评审」——它让套件保持绿色，但缺陷一个都没修。把台账条目当作「已审查通过」
   去汇报，就是把欠条当成了收款凭证。

---

## 12. 检查点与完成标准自检

| # | 完成标准（用户指定 12 项） | 状态 | 证据 |
|---|---|---|---|
| 1 | 入口盘点完成 | **PASS** | 48 个入口，10 字段证据表（`D:/r47a31_phase23_evidence.md` §2） |
| 2 | 调用点分母明确 | **PASS** | 322 个（去重），口径与 324（未去重）差异已解释 |
| 3 | 每入口真实提交语义确认 | **PASS** | 逐个读助手函数体；`_module_entry_self_commits` 对 5 个代表入口给出相反结论 |
| 4 | R1–R5 覆盖范围重新验证 | **PASS** | 十类盲区逐条实测（§4），含 2 处「无样本但结构不设防」的显式标注 |
| 5 | 所有新增规则均有负向控制 | **PASS** | R2 扩面、R6、R7 各有正反例（`TestNegativeControls` 10 例） |
| 6 | 真实模块扫描有效 | **PASS** | 10 项注入全部校验 sha256 变化，仓库文件 sha256 不变 |
| 7 | 无依据 allowlist 零依赖 | **PASS** | R6 台账 14 条每条有 ≥20 字理由与分类；未扩大任何既有豁免 |
| 8 | 专项与历史回归通过 | **PASS** | 147 例 / 0 失败 / 0 错误 / 0 skip |
| 9 | 已知红灯单独记录 | **PASS** | §7.1，1 例 `[ai.py]`，与基线一致，未修未豁免 |
| 10 | 未解决风险单独登记 | **PASS** | §8 F-1～F-6 → `REPAIR-47A-32/33/34` |
| 11 | 文档与引擎同步 | **PASS** | 本文件 + HANDOFF §3.55 + BACKLOG + 能力矩阵 + ADR §11 + 引擎 `COMPLETED` |
| 12 | Git 与生产安全边界复核 | **PASS** | HEAD `f41e77c` 未变、staged **0**、未 commit/push、未启停任何容器、未连生产库 |

### 12.1 引擎

```
engine.py add --id REPAIR-47A-31 ...        # 2026-12-09T22:12:03 CLAIMED
engine.py mark --id REPAIR-47A-31 --status COMPLETED --evidence "..."   # 见 §12.2
```

### 12.2 工作树终态

| 文件 | 状态 |
|---|---|
| `backend/tests/audit_guard.py` | `??`（已修改：属性形式 + R2 扩面 + R6/R7 + docstring） |
| `backend/tests/test_repair47a31_audit_coverage_matrix.py` | `??` 新增（32 例） |
| `docs/API_BATCH7_REPAIR47A31.md` | `??` 新增 |
| `docs/SESSION_HANDOFF.md` / `AUTONOMOUS_DEVELOPMENT_BACKLOG.md` / `PLATFORM_CAPABILITY_MATRIX.md` / `adr-phase-47a-23-audit-transaction.md` | `??`（既有未跟踪文档，本轮追加章节） |
| `backend/routers/projects.py` | `M` 251/19（47A-30B 产物，**本轮未改**） |
| `backend/routers/ai.py` | `M` 6/64（他会话 WIP，**本轮未触碰**） |

**本轮对已跟踪业务代码的改动为 0。** 所有修改都在未跟踪的测试/文档文件内。

---

## 入库说明（2026-12-24）

- 本文件与 `backend/tests/test_repair47a31_audit_coverage_matrix.py` 随 47A-31/32/35 依赖链单独入库。
- 台账同步：`R6_LEDGER` 中 `crud.py` 8 处 + `proposal_generation.py` 2 处 C 类条目已由 `REPAIR-47A-33`
  （`dfef48a`：flush → audit(commit=False) → 单次 commit）修复，扫描器不再命中，按「不许留下过期条目」移除；
  原 `test_crud_and_proposal_are_marked_c` 改为 `test_no_unfixed_c_entries_remain`（断言 C 类台账为空）。
  `auth.py` 4 处 D 类设计决策与 R7_FIXED 原样保留。
