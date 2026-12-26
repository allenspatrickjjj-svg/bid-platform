# API BATCH 7 · REPAIR-47A-22：状态迁移常量从「死策略」改为「受检契约」

- 任务：`死常量 _ALLOWED_TRANSITIONS（analysis_service.py:40 / quote_service.py:40）全仓零引用，却看起来是权威状态机策略`
- 领取 → 完成：`2026-12-07T09:00:29` → `09:11:39`（+08:00）
- HEAD：`f41e77c`（未 stage / 未 commit / 未 push；`git diff --cached` = 0）
- 生产：零变更（两个服务模块的私有常量 + 注释 + 一个新测试文件，运行时行为不变）

---

## 1. 结论速览

| 项 | 结果 |
|---|---|
| 死常量 | **2 个**（`analysis_service` / `quote_service`） |
| 全仓引用数 | **0**（AST 可见范围内无任何 `Name`/`Load`） |
| 集合内容漏登的迁移 | **2 条**（各文件 1 条） |
| 改名 | `_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS` |
| 新增测试 | `test_repair47a22_transition_contract.py` **14 例**，全绿 |
| 回归 | 74 例 0 失败 0 错误 0 skip（2m29s） |
| 前端 | 零改动 |

---

## 2. 问题：不是单纯死代码，而是「文档与行为不一致」

### 2.1 前置校验根本没走这个集合

两个服务的状态迁移校验是**各函数内联**的：

```python
def submit_for_review(...):
    if version.status != "DRAFT":
        raise AnalysisLifecycleError(f"仅 DRAFT 可提交评审（当前 {version.status}）")
    version.status = "PENDING_REVIEW"
```

`_ALLOWED_TRANSITIONS` 从未出现在任何判断里。也就是说：**往集合里加一条迁移，不会生效，也不会报错**。

### 2.2 集合本身是残缺的

| 文件 | 集合内容（旧） | 实际会发生但未登记 | 源码位置 |
|---|---|---|---|
| `analysis_service` | DRAFT→PENDING_REVIEW<br>PENDING_REVIEW→CONFIRMED<br>PENDING_REVIEW→REJECTED | **CONFIRMED → SUPERSEDED** | `confirm_version`：确认事务内原子 supersede 同分析之前的 CONFIRMED 版本（`analysis_service.py:349`） |
| `quote_service` | DRAFT→PENDING_REVIEW<br>PENDING_REVIEW→LOCKED<br>PENDING_REVIEW→REJECTED | **LOCKED → SUPERSEDED** | `lock_version`：锁定事务内原子 supersede 同报价下既有 LOCKED 版本（`quote_service.py:628`） |

两处的旧注释其实都写了「仅在…事务内部原子执行」——**注释里有，集合里没有**。

### 2.3 双重误导

1. 有人往集合里加一条，以为会自动生效 → **静默无效**（没有任何代码读它）；
2. 有人按集合判定「CONFIRMED→SUPERSEDED 非法」→ 会把平台正常流程判成缺陷，甚至去「修复」成拒绝该迁移，直接打断确认 / 锁定事务。

第 2 条比第 1 条更危险：它是**把正确实现改成错误实现**的诱因。

---

## 3. 修法

1. **改名** `_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS`，名字本身表明它是文档而非策略；全仓零残留引用（`grep` 仅剩注释里的「原名」说明）。
2. **补全**两条缺失迁移，使集合与实际实现一致。
3. 注释显式写明 **「不参与任何运行时判定」**，并指明真正的前置校验在哪些函数里。
4. 新增测试，把它从「死常量」升级为「受检契约」。

**运行时行为零变化**：改名前该常量从未被读取，改名后依然没有被读取。

---

## 4. 新增测试：14 例

`backend/tests/test_repair47a22_transition_contract.py`

| 断言类 | 例数 | 内容 |
|---|---|---|
| `test_documented_set_equals_registry` | 2 | 集合必须与逐条登记表 `EXPECTED` **相等**（多一条、少一条都红） |
| `test_documented_set_is_complete_not_dead` | 2 | 每个**实际会发生**的迁移都必须在集合内（这条直接针对旧版漏登） |
| `test_every_transition_has_source_evidence` | 2 | 每条迁移在该函数源码里必须找得到：目标状态有 `status = "<to>"` 赋值，来源状态有 `status` 与 `"<from>"` 的比较（含 `filter(status == ...)`） |
| `test_transition_targets_are_legal_enum_values` | 2 | 迁移目标必须落在 `ANALYSIS_VERSION_STATUSES` / `QUOTE_VERSION_STATUSES` 内 |
| `test_constant_is_not_read_at_runtime` | 2 | 该常量不得在任何**函数体内**被 `Load` —— 一旦有人接线，本条变红，逼他同时更新契约与实现 |
| `TestGuardSelfCheck` | 4 | 自检：多余未实现迁移必被发现 / 漏登必被发现 / 赋值+比较取证有效 / `filter(status == "LOCKED")` 里的比较也算取证 |

### 4.1 登记表（`EXPECTED`）

```python
"analysis_service": [
    ("DRAFT", "PENDING_REVIEW", "submit_for_review"),
    ("PENDING_REVIEW", "CONFIRMED", "confirm_version"),
    ("PENDING_REVIEW", "REJECTED",  "reject_version"),
    ("CONFIRMED", "SUPERSEDED",     "confirm_version"),
],
"quote_service": [
    ("DRAFT", "PENDING_REVIEW", "submit_for_review"),
    ("PENDING_REVIEW", "LOCKED",    "lock_version"),
    ("PENDING_REVIEW", "REJECTED",  "review"),
    ("LOCKED", "SUPERSEDED",        "lock_version"),
],
```

改行为必须同时改这里与常量 —— 两处不一致立刻变红，这就是「受检契约」的含义。

---

## 5. 决定性 A/B（HEAD blob vs 实现登记）

```
analysis_service:
  HEAD _ALLOWED_TRANSITIONS = [('DRAFT','PENDING_REVIEW'), ('PENDING_REVIEW','CONFIRMED'), ('PENDING_REVIEW','REJECTED')]
  实现登记（实际发生）      = [同上 + ('CONFIRMED','SUPERSEDED')]
  集合漏登                  = [('CONFIRMED','SUPERSEDED')]
  集合空头承诺              = []

quote_service:
  HEAD _ALLOWED_TRANSITIONS = [('DRAFT','PENDING_REVIEW'), ('PENDING_REVIEW','LOCKED'), ('PENDING_REVIEW','REJECTED')]
  实现登记（实际发生）      = [同上 + ('LOCKED','SUPERSEDED')]
  集合漏登                  = [('LOCKED','SUPERSEDED')]
  集合空头承诺              = []
```

「空头承诺 = 0」说明集合里没有谎言；问题全在**漏登**——集合看起来完整，实际少了最容易误解的那一条。

---

## 6. 回归

```
tests=74  failures=0  errors=0  skipped=0   time≈149s
```

含 `test_repair47a22_transition_contract`(14) + `test_phase33_analysis` + `test_phase34_quote` + `test_repair16_analysis_review` + `test_repair17_quote_bind_analysis` + `test_repair47a09_quote_submit_gate`。

`phase33` / `phase34` 全绿，说明改名与补全集合**没有改变任何运行时行为**（它们本来就不读这个常量）。

---

## 7. 局限

1. 没有把集合改造成**强制策略**（在服务层统一校验）。那会让校验逻辑从 6 处内联集中到 1 处，属重构，收益是消除重复、风险是改动确认/锁定事务路径 —— 本轮只做「让文档不再骗人」，不做架构变更。
2. 取证依赖 AST 的「赋值 + 比较」模式。若未来有人用更间接的写法（如 `setattr(obj, "status", value)` 或状态机库），本守卫会失效并需要同步升级 —— 已用 2 条自检把取证函数的预期行为钉住，避免它悄悄退化。
3. 只覆盖 `analysis_service` / `quote_service`。其他域若有同类「文档性常量」，未纳入普查（可按同法扩展）。

---

## 8. 三条经验

1. **「零引用」的常量，危害等级取决于它读起来像不像策略。** 一个没人用的 `_HELPERS` 无害；一个叫 `_ALLOWED_TRANSITIONS` 的集合会被当成权威，进而被拿去判定对错。命名本身就在传递「这是可依赖的」的承诺，必须为这个承诺负责。
2. **注释里有、数据里没有，是配置类缺陷里最难发现的一种。** 旧注释准确描述了 `CONFIRMED → SUPERSEDED` 的机制，读者读到注释就「确认过了」，不会再核对集合内容。注释不是证据，可执行断言才是。
3. **让常量「不被读取」也变成一条断言。** 通常测试断言的是「必须有」，这里反过来断言「必须没有被使用」——因为对这份常量来说，被接线恰恰意味着有人误以为它早已生效，需要立刻确认契约与实现是否同步。约束方向取决于对象的真实职责，不是固定套路。

---

## 入库说明（2026-12-26）

- `backend/analysis_service.py`：`ANALYSIS_VERSION_STATUSES` 补 `REJECTED`（47A-11 运行时枚举）；
  `_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS` 并补 `CONFIRMED → SUPERSEDED`（如实反映确认事务内原子 supersede）。
- `backend/quote_service.py`：`_ALLOWED_TRANSITIONS` → `_DOCUMENTED_TRANSITIONS` 并补 `LOCKED → SUPERSEDED`；
  `submit_for_review` 增 47A-09 结论「提交评审前用同一引擎试算（persist=False）」，缺价版本不再进入待评审。
- 新增测试：`test_repair47a22_transition_contract.py`（14 例）、`test_repair47a09_quote_submit_gate.py`。
