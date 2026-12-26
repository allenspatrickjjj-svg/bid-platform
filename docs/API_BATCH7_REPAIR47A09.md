# REPAIR-47A-09 — 报价算价契约、AI 任务归属确收、Provider→飞轮复测

- 执行时间：2026-12-06
- 基线：HEAD `f41e77c`（未 stage / 未 commit），Alembic `144032`
- 环境：dev PostgreSQL 16 `127.0.0.1:55445/bid`；HTTP 验证用隔离实例 `127.0.0.1:18099`（真实 Provider 配置），完成后已停
- 结论：**3 项均完成取证；发现 5 个真实缺陷，修 4 个（含 2 个闭环阻断级），2 项待业务/配置决策**

---

## 1. 结论速览

| # | 事项 | 状态 | 关键证据 |
|---|---|---|---|
| 1 | 报价 `calculate` MANUAL `unit_bid_price` 契约 | **PASS（契约正确，数据缺失）** | 直查 `quote_items#7`：`pricing_mode=MANUAL, unit_bid_price=NULL`；补价后 `calculate` 立即 200 + digest `a445be9b…` |
| 1b | 缺陷：不可算价版本仍可提交评审 | **FIXED** | `submit_for_review` 前置试算；live `submit → 400`（旧行为 200） |
| 2 | 带真实项目/招标归属的 AI 任务人工确收 | **PASS** | live job#17：`biz_project_id=21, tender_id=14` → accept → `solution_id=6, final_version=1`，`solution_contents#6` 落 final（118 字，source=human） |
| 2b | 缺陷：业务 AI 作业归属列恒 NULL | **FIXED** | `_job_attribution` 接入 launcher 两处 `create_job`；job#16/#17 之前此类作业为 NULL |
| 2c | 缺陷：业务 AI 作业确收不写 Final | **FIXED** | `_job_solution_id` 补 `business_refs` 只读回落；job#16 `solution_id=null/final_version=null` vs job#17 `6/1` |
| 3 | Provider 配置 → 执行 | **PASS** | 真实调用 `starsea/deepseek-v4.1-flash` 返回 200，job#17 内容含真实招标名「R30 总验收项目 A203718」 |
| 3b | 飞轮知识闭环 | **PARTIAL** | 9 步中 1 步 `engine=ai`（solution_generation），6 步按因降级，2 步 placeholder；`knowledge_document_ids=[]`（设计如此，沉淀走 deposit） |
| 3c | 缺陷：步骤降级静默 | **FIXED** | 降级结果新增 `degraded/degraded_reason`；live 6 步均带原因 |
| 4 | routing `strategy_suggest` 主模型不可用 | **REPORTED（待裁）** | `503 model_not_found: 分组 default 下模型 deepseek-v4-flash-starsea 无可用渠道` |
| 5 | `ai_infra` 与真实 Provider 面不一致 | **REPORTED（待裁）** | `/api/ai/providers` 恒返回 `['mock']`，`ai_infra/registry.py:130` 硬编码 mock 注册表 |

---

## 2. 第一项：报价算价契约（结论：不是契约不一致）

### 2.1 复现

```
POST /api/pricing/quote-versions/6/calculate → 400
{"detail":"MANUAL 定价模式必须提供 unit_bid_price"}
```

### 2.2 根因（直查库，不推断）

`quote_items` 版本 6 的两条分项：

| id | name | pricing_mode | unit_bid_price |
|---|---|---|---|
| 7 | R47A06 分项 | MANUAL | **NULL** |
| 8 | R47A06 分项2 | MANUAL | 1200.000000 |

字段名两侧一致：`_normalize_item` 写入 `unit_bid_price`，`unit_bid_price_for` 读取 `unit_bid_price`，
`quote_service.calculate` 的 `engine_items` 也用同名键。**属数据不全，不是字段名契约问题。**

### 2.3 契约正确性验证

`PATCH /api/pricing/quote-items/7 {"unit_bid_price":1200}` → `POST …/calculate`：

```
200 totals={total_excl_tax:2400.0, total_incl_tax:2400.0, margin_pct:100.0}
digest=a445be9b3870a213aaff5aac122dc4d6df09ae6b2f8fb1755ac7a7b922d45394
GET 版本 → calculation_digest 同值，calculation_rule_version=quote-calc-1.0
```

### 2.4 缺陷与修复：提交评审缺可算价前置门禁

- 现象：`_normalize_item` 允许 `MANUAL + unit_bid_price=None`（DRAFT 中间态，前端「先建行再填价」依赖它），
  但 `submit_for_review` 不做任何校验 → 版本可进 `PENDING_REVIEW`，直到 `lock` 才被拒，
  评审队列里长期存在**永远锁不住**的版本。
- 修复（`quote_service.submit_for_review`）：存在分项时先 `calculate(persist=False)` 试算，
  失败则 `400 报价尚不能通过服务端引擎算价，不能提交评审：<引擎原因>`；不写库、不动 digest、
  不拦 `tax_mode=UNSET`（D1 仍归 lock 期）。
- 在线证据（隔离实例）：

```
[400] SUBMIT incomplete :: 报价尚不能通过服务端引擎算价，不能提交评审：MANUAL 定价模式必须提供 unit_bid_price
[200] GET after reject :: status=DRAFT digest=None        ← 拒绝无副作用
[200] PATCH price :: unit_bid_price=900
[200] SUBMIT after fix :: status=PENDING_REVIEW
```

### 2.5 记录但未改（P3）

`POST …/calculate` 出网为 float（FastAPI `jsonable_encoder` 转换 Decimal），
而落库 `calculation_result_json` 用字符串。digest 由 Decimal 内部计算、不受影响，
但同一结果两种表示。属全平台级契约调整，未在授权范围内单点修改。

---

## 3. 第二项：AI 任务归属与人工确收

### 3.1 缺陷 A：业务 AI 作业归属列恒 NULL

`business_ai_launcher` 两处 `job_service.create_job` 都只把 `tender_id` 放进
`input_json.business_refs`，`create_job` 的兜底 `_pick(input_data,"project_id")` 取不到嵌套 refs
→ `AIJob.biz_project_id / tender_id` 永远为空，`list_jobs(project_id=…)` 永远查不到这些作业。

修复：新增 `_job_attribution(db, tenant_id, refs)`，经 canonical 链路 `Tender.biz_project_id` 解析；
**fail closed**——tender 不存在或非本租户时 `biz_project_id` 与 `tender_id` 均留空，绝不落跨租户 id。

### 3.2 缺陷 B：业务 AI 作业确收不写 Final

`result_pipeline._job_solution_id` 只读 `input_json.solution_id` 顶层键；launcher 把它放在
`business_refs.solution_id` → `sol_id=None` → Human Accept 成功但**从不写 SolutionContent final**。

修复：`_job_solution_id` 增加 `business_refs.solution_id` 只读回落（不改写入形态、不影响幂等自然键）。

### 3.3 真实链路证据（同一账号、同一招标，修复前后对比）

```
job#16（修复前）：accept → {"solution_id": null, "final_version": null}
job#17（修复后）：accept → {"solution_id": 6, "final_version": 1, "reviewed_by": "admin"}
```

落库核对：

```
result_reviews: (3, job16, accept, solution_id=NULL, final_version=NULL, admin)
                (4, job17, accept, solution_id=6,   final_version=1,    admin)
solution_contents#6: section 6, content_type=final, version_no=1, source=human, len=118
   「本项目（R30 总验收项目 A203718）技术方案总体架构采用分层解耦设计…」
ai_jobs: (16, completed, biz_project_id=21, tender_id=14)
         (17, completed, biz_project_id=21, tender_id=14)
```

`reviewed_by` 来自服务端 principal（请求体传 `FORGED` 被忽略）→ Human Gate 未被削弱。

---

## 4. 第三项：Provider → 执行 → 飞轮

### 4.1 隔离实例装配（真实配置）

```
DATABASE_URL=postgresql+psycopg2://…/bid
AI_PROVIDERS_FILE=packages/config/providers.json   （deepseek/starsea/volcark/local 启用）
AI_MODELS_FILE=packages/config/models.json
AI_ROUTING_FILE=packages/config/routing.json
```

`ai.service.build_default_service()`：`module_rewrite / strategy_suggest / product_match` 均 `is_available=True`。

### 4.2 失败到成功的定位过程（诚实记录）

| 步骤 | 结果 | 原因 |
|---|---|---|
| `analysis.suggest` + PLATFORM_AI | **502** `provider server error (status=503 code=new_api_error)` | 直连验证：`deepseek-v4-flash-starsea` → `model_not_found（分组 default 无可用渠道）`；`deepseek-v4.1-flash` → 200 |
| `solution.generate_section` + PLATFORM_AI | **200** job#17 真实内容 | routing `module_rewrite → starsea/deepseek-v4.1-flash` 有效 |

结论：**Provider 配置与执行链是通的；`strategy_suggest` 路由指向的模型在该账号分组下不可用。**

### 4.3 飞轮 run 实况（tender 14）

| step | engine | degraded | 原因 |
|---|---|---|---|
| tender_analysis | simulated | True | capability `tender_analysis` 不存在 |
| scoring_breakdown | simulated | True | capability `score_breakdown` 不存在 |
| risk_identification | simulated | True | capability `risk_identify` 不存在 |
| capability_matching | simulated | True | capability `capability_match` 不存在 |
| tender_strategy | simulated | True | `strategy_suggest` 存在但主模型 503 不可用 |
| **solution_generation** | **ai** | – | **真实 Provider 成功** |
| ai_optimize | simulated | True | capability `solution_optimize` 不存在 |
| ai_review | placeholder | – | 占位（TASK-019 体系外） |
| score_simulation | placeholder | – | 占位（TASK-020 体系外） |

`review_id=4, simulation_id=4`（阶段 2/3 真实执行）；`knowledge_document_ids=[]`——
飞轮 run 按设计**不沉淀**，沉淀只走 `deposit-knowledge(confirmed=true)`。

### 4.4 缺陷 C：降级静默（FIXED）

`tender_ops._ai_executor` 原为 `except Exception: return simulated`，调用方只看到 `engine=simulated`，
无法区分「密钥缺失 / 模型不可用 / capability 命名写错」。修复后结果新增
`degraded=True` 与 `degraded_reason="AIServiceUnavailableError: AI unavailable for capability 'x'…"`；
`engine` 仍诚实为 `simulated`（不伪造 ai）。

### 4.5 待裁项（未擅自改）

1. **6 个 capability 命名与 routing.json 不一致**
   `tender_analysis / score_breakdown / risk_identify / capability_match / solution_optimize`
   在 `routing.json` 中不存在，需业务确认应映射到哪个既有 capability（或新增路由项）。
2. **`strategy_suggest` 主模型不可用**
   现为 `starsea/deepseek-v4-flash-starsea`；同账号可用的是 `deepseek-v4.1-flash`。
   改路由属跨环境配置决策，未改。
3. **`/api/ai/*` 面与真实 Provider 不一致**
   `ai_infra` 自带 registry，`build_default_registry()` 硬编码 mock provider，
   即使真实 Provider 已配置并可用，`/api/ai/providers` 仍只显示 `['mock']`，
   运维/用户会误判"未配置任何真实 Provider"。修它需统一两套 AI 基础设施，超出本任务。

---

## 5. 测试证据（真实运行，junit 计数）

| 批次 | 文件 | 结果 |
|---|---|---|
| 新增（报价门禁） | `test_repair47a09_quote_submit_gate.py` | **5 passed** |
| 新增（归属/确收/降级） | `test_repair47a09_ai_job_attribution_accept.py` | **10 passed** |
| 报价回归 | phase33/34/35/36、pricing_01、repair05/17 共 8 文件 | **134 passed** |
| AI/工作区回归 | business_ai_launcher、context_payload、workspace、human_review_authorization、governance_security、policy_12 | **119 passed** |
| 飞轮回归 | flywheel、repair21、flywheel_rest、repair47a08 | **27 passed** |
| 任务/方案/AI 服务回归 | tender_ops、solution、repair28、ai_service、ai_observability、jobs | **106 passed** |

合计新增 **15 passed / 0 failed**；回归 **386 passed / 0 failed**。

> 注：`-W error` 下 `test_flywheel_rest` 等既有文件存在 `StarletteDeprecationWarning`
> （httpx with starlette.testclient），属环境依赖组合问题、非本轮引入，本地用默认告警策略。

---

## 6. dev 库变更（可复现，均非生产）

| 对象 | 变更 |
|---|---|
| `quote_items#7` | `unit_bid_price: NULL → 1200`（补齐 47A-06 遗留审计分项） |
| `quote_versions#6` | `calculation_digest` 写入 `a445be9b…`（原 null） |
| `quote_versions#7` | 新建（R47A09 门禁验证，PENDING_REVIEW） |
| `ai_jobs#16/#17` | 真实 Provider 执行产物（completed，归属 project 21 / tender 14） |
| `solution#6` / `chapter#5` / `section#6` | R47A09 验证方案树 |
| `solution_contents#6` | final v1（source=human，118 字） |
| `result_reviews#3/#4` | 上述两次人工确收 |

---

## 7. 本轮未做

- 全量 pytest（本机约 50 分钟）未跑；仅跑受影响域。
- 其余 100 条 U 类写接口、559 端点未逐条定论（继续分批）。
- 平台级限流仍为设计文档。
- `test_legacy_db_stamped_without_data_loss` 仍红（他人未提交 144029 对「表已存在」不幂等，非本轮范围）。
- REPAIR-46 维持 NEEDS_APPROVAL（ADR-A）。

---

## 8. 变更文件

```
M backend/quote_service.py           提交评审前置试算门禁
M backend/business_ai_launcher.py    _job_attribution + 两处 create_job 接入归属
M backend/result_pipeline.py         _job_solution_id 读 business_refs
M backend/tender_ops.py              降级原因可见（degraded/degraded_reason）
+ backend/tests/test_repair47a09_quote_submit_gate.py              (5 例)
+ backend/tests/test_repair47a09_ai_job_attribution_accept.py      (10 例)
```

（`git status` 中另有 47A-08 及他人未提交改动，未 stage、未 commit。）

---

## 9. 三条经验

1. **"400"先查数据再查契约**：报价那条 400 的字段名两侧完全一致，真正原因是某条分项的单价为 NULL；
   只看错误文案会误判成契约 bug 并去改校验，那才是真正的破坏。
2. **门禁要放在语义节点上，不是写在字段上**：DRAFT 允许"先建行再填价"是产品必需，
   完整性该在"提交评审=声明内容完备"处强制——加在写入侧会毁掉正常录入流程。
3. **归属/关联不能只靠 input_json 里的嵌套 refs**：`business_refs.solution_id` 在作业上，
   但读侧只看顶层，结果是"确收成功、Final 从未产生"——这类跨模块断链必须用真实链路对打才能暴露。

---

## 入库说明（2026-12-26）

- 源码：`business_ai_launcher.py`（`_job_attribution` 经 `Tender.biz_project_id` 解析归属，跨租户 fail closed）、
  `job.py`（`create_job` 归属参数 + `list_jobs` project_id/limit/offset）、`routers/jobs.py`（列表 project 过滤/分页 +
  `GET /api/jobs/{id}/chain`）、`result_pipeline.py`（`_job_solution_id` 回落读 `business_refs.solution_id`，确收写 final）、
  `tender_ops.py`（降级带 `degraded/degraded_reason`，不静默 simulated；TenderOpsLoop 建 job 带项目/招标归属）。
- 测试：`test_repair47a09_ai_job_attribution_accept.py`（13 例）、`test_repair40_job_chain.py`、
  `test_repair28_ai_job_project.py`；47A-09 quote submit 门禁已在 `ac581df` 随 `quote_service.py` 入库。
