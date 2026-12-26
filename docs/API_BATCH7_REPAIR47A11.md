# REPAIR-47A-11 — 单 id 写接口状态机负路径专项（分析 / 报价 / 交付 / 组装 / 知识沉淀 / 复盘）

> 执行时间：2026-12-06
> HEAD：`f41e77c`（未 stage / 未 commit / 未 push）
> 结论：**发现并修复 1 个 P1 缺陷**（分析版本 reject 端点 100% 返回 500），**新增 13 例负路径测试**，**探针实测 12 个动作型写端点从未被任何测试请求过**。

---

## 1. 结论速览

| # | 项 | 判定 | 证据 |
|---|---|---|---|
| 1 | `POST /api/analysis-versions/{id}/reject` 每次必 500 | **P1 缺陷（已修）** | 修前 live PG：`HTTP=500 {"error_code":"INTERNAL_ERROR"}`；修后：`200 REJECTED` |
| 2 | 根因：`REJECTED` 不在版本状态枚举 / 数据库 CHECK 内 | **P1 根因（已修）** | dev PG `ck_analysis_version_status` 原为 4 态；`ANALYSIS_VERSION_STATUSES` 同样 4 态 |
| 3 | 该端点长期无人发现的原因 | 已定位 | 测试源码 `/reject` **零命中**；前端只调 confirm/submit/supersede，无 reject 入口 |
| 4 | `confirm_version` 的 `REJECTED` 分支是死代码 | 已随修复复活 | 修后 `CONFIRM-AFTER-REJECT → 409「版本已被拒绝，永不作为权威版本」` |
| 5 | 分析域 confirm 四态负路径（DRAFT/CONFIRMED/SUPERSEDED/REJECTED） | **原先全部缺失** | 既有用例只覆盖 "item 未决" 与 supersede 正向 |
| 6 | 报价域 review 负路径（DRAFT/REJECTED/LOCKED） | **原先全部缺失** | 既有 2 处调用均为 PENDING_REVIEW 正向 |
| 7 | 选型空版本可提交 | **不是缺陷（维持 47A-10 判定）** | 见 §5 |
| 8 | `/api/bid-knowledge/review` 状态机 | **实现正确，无测试** | `update_asset_status` 有 5 态迁移表 + 非 BidCase 拒绝 |
| 9 | `logistics cancel` / `inquiry cancel` | **实现正确，无测试** | 服务层 `if row.status != "planned"/"DRAFT": raise` |
| 10 | `_ALLOWED_TRANSITIONS`（analysis/quote） | **定义但从未被引用** | 两处常量 grep 仅命中定义行 |

---

## 2. 缺陷一：`/api/analysis-versions/{id}/reject` 恒定 500

### 2.1 复现（修复前，真实 PG dev 库，非测试替身）

```
POST /api/analysis-versions/9/reject   （version 9 = tenant 1 / tender 10 / PENDING_REVIEW）
→ HTTP=500 {"detail":"服务暂时不可用","message":"服务暂时不可用",
            "error_code":"INTERNAL_ERROR","retryable":true}
```

数据库层原始异常（SQLite 单测内可见，PG 同样触发）：

```
sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError)
  CHECK constraint failed: ck_analysis_version_status
[SQL: UPDATE tender_analysis_versions SET status=? WHERE id = ?]
[parameters: ('REJECTED', 1)]
```

修复前后该版本的落库状态均为 `PENDING_REVIEW`、`confirmed_by/confirmed_at/superseded_at` 全为 NULL
—— 事务回滚干净，**不是脏写，是彻底不可用**。

### 2.2 根因

三处定义不同源，且缺的是同一个值：

| 位置 | 修复前 | 修复后 |
|---|---|---|
| `analysis_service.ANALYSIS_VERSION_STATUSES` | DRAFT / PENDING_REVIEW / CONFIRMED / SUPERSEDED | + REJECTED |
| `models.ANALYSIS_VERSION_STATUSES` | 同上 4 态 | + REJECTED |
| `ck_analysis_version_status`（models + 迁移 134001） | 同上 4 态 | + REJECTED（迁移 144033） |

而**同一文件**里的 `_ALLOWED_TRANSITIONS` 早已写着 `("PENDING_REVIEW", "REJECTED")`，
`reject_version()` 直接写 `REJECTED`，`confirm_version()` 还专门为 `REJECTED` 写了
"永不作为权威版本"的拒绝分支 —— 说明业务意图从未缺少 REJECTED，只是 schema 与枚举漏配。

`dev PG` 实测：修复前 `SELECT status, count(*) FROM tender_analysis_versions GROUP BY status`
得到 SUPERSEDED/CONFIRMED/PENDING_REVIEW/DRAFT 四类，**REJECTED 行数恒为 0**（写不进去，
不是没人用）。

### 2.3 为什么长期没人发现（可核实的三个原因）

1. **测试零命中**：全部 `backend/tests/**.py` 中对 `/reject` 的引用只有
   agent execution / ai review / retrospective / strategy 四处，**没有一处是 analysis-versions**。
2. **前端无入口**：`frontend/src/api.js` 只封装了 `confirm / submit / supersede`，没有 reject。
3. **错误被统一包装**：`api_errors.py` 把未处理异常转成 `INTERNAL_ERROR / retryable:true`，
   调用方看到的是"服务暂时不可用"，像是瞬时故障而非永久缺陷。

### 2.4 修复

| 文件 | 改动 |
|---|---|
| `backend/models.py` | `ANALYSIS_VERSION_STATUSES` + REJECTED；`CheckConstraint` 文本扩为 5 态 |
| `backend/analysis_service.py` | 同名常量 + REJECTED（并注明与 `_ALLOWED_TRANSITIONS` 的一致性） |
| `backend/alembic/versions/144033_analysis_version_rejected_status.py` | 新增：PG 直接 DROP/ADD CHECK；SQLite 走 batch 重建；已含 REJECTED 则幂等跳过；downgrade 先把 REJECTED 落回 DRAFT 再收紧 |

`create_draft_version()` 的 `initial_status` 仍只允许 `DRAFT/PENDING_REVIEW`
（`analysis_service.py:179`），因此放开枚举**不会**新增"直接创建 REJECTED 版本"的写入路径。

### 2.5 修复后证据

迁移已应用到 dev PG（`alembic_version = 144033`），约束实测：

```
ck_analysis_version_status -> CHECK (status = ANY (ARRAY['DRAFT','PENDING_REVIEW',
                                   'CONFIRMED','SUPERSEDED','REJECTED']))
```

真实 HTTP 全链路（新建一次性版本 16，验证后按 id 清理）：

```
CREATE             200 {'id': 16, 'version_no': 4, 'status': 'DRAFT'}
SUBMIT             200 PENDING_REVIEW
REJECT             200 REJECTED          ← 修复前固定 500
REJECT-AGAIN       409 仅 PENDING_REVIEW 可拒绝（当前 REJECTED）
CONFIRM-AFTER-REJECT 409 版本已被拒绝，永不作为权威版本
```

审计链（`audit_logs`，append-only，保留）：

```
263  extract  tender#10 v4 DRAFT
264  submit   v4 PENDING_REVIEW
265  reject   v4 REJECTED
```

清理：`analysis_items` 21/22 → 删除 2 行；`tender_analysis_versions` 16 → 删除 1 行；
`analysis_evidences` / `analysis_item_score_items` / `analysis_item_strategies` 均为 0 行；
`REJECTED` 行数回到 0。未触碰生产库。

---

## 3. 新增负路径测试（13 例）

文件：`backend/tests/test_repair47a11_state_machine_negative.py`

| 类 | 用例 | 断言要点 |
|---|---|---|
| `TestAnalysisRejectNegative` | `test_reject_from_draft_denied_and_status_unchanged` | DRAFT→409，状态仍 DRAFT |
| | `test_reject_from_pending_review_succeeds` | 唯一合法跃迁 200 REJECTED |
| | `test_reject_twice_is_idempotently_refused` | 二次 409，状态不翻转 |
| | `test_reject_from_confirmed_denied` | CONFIRMED→409，状态保持 |
| `TestAnalysisConfirmNegative` | `test_confirm_from_draft_denied` | 即使 item 全决，DRAFT 仍 409 |
| | `test_confirm_twice_denied` | 409 且 `confirmed_at` 不被刷新 |
| | `test_confirm_rejected_version_denied` | REJECTED 永不作为权威版本 |
| | `test_confirm_superseded_version_denied` | 历史版本不得复活 |
| `TestQuoteReviewNegative` | `test_review_from_draft_denied` | 409 且 `reviewed_by` 不被写入 |
| | `test_review_approve_keeps_pending_review` | approve 只签身份，状态仍 PENDING_REVIEW |
| | `test_review_reject_sets_rejected` | approve=False → REJECTED |
| | `test_review_rejected_version_denied` | 已拒版本不得改判通过 |
| | `test_review_locked_version_denied` | LOCKED 不可再评审 |

设计原则：**只补测试，不改实现** —— 上述三处状态门禁经读码确认实现正确
（`quote_service.review` 仅 PENDING_REVIEW；`analysis_service.reject_version` 仅 PENDING_REVIEW；
`confirm_version` 显式拒绝 CONFIRMED/SUPERSEDED/REJECTED 并要求全部 item 已决）。

---

## 4. 动作型写端点的真实测试覆盖

**方法**：先用 `fastapi.routing.APIRoute.handle` 打点（`backend/_route_probe_plugin.py`），
跑全量测试记录"哪些路由真的被分派过"；再与 `app.routes`（递归展开 `_IncludedRouter`）求差。

> 工具自检（重要）：首版探针写成 `HITS.add([path, methods])` —— `set` 不接受 `list`，
> `TypeError` 被 `except` 吞掉，跑满 45 分钟写出的 `route_hits.json` 是 `[]`。
> 修正为 `HITS.add(f"{path}\t{methods}")` 并复跑。

### 4.1 结果（全量 4320 例跑完的探针数据）

| 指标 | 值 |
|---|---|
| 路由条目（递归展开 `_IncludedRouter`） | **560** |
| 被真实分派过的（路径+方法） | **401**（去重路径 351） |
| 写端点条目（POST/PATCH/PUT/DELETE） | **291** |
| 写端点被命中 | **216** |
| 写端点**零命中** | **75** |
| 其中动作/状态机型端点 | **12** |

### 4.2 12 个从未被任何测试请求过的动作端点

| 端点 | 状态机/服务层实现 | 判定 |
|---|---|---|
| `POST /api/ai-authoring/cancel` | AI 编写取消 | 零覆盖 |
| `POST /api/bid-intel/documents/{doc_id}/confirm` | 提取项确认写评分项（幂等+冲突 409） | 零覆盖，实现正确 |
| `POST /api/bid-knowledge/review` | 5 态迁移表 | 零覆盖，实现正确 |
| `POST /api/clarification/letters/{letter_id}/confirm` | 无条目→409，已确认幂等 | 零覆盖，实现正确 |
| `POST /api/external-dispatch/attempts/{attempt_id}/deposit-knowledge` | 外部执行知识沉淀 | 零覆盖 |
| `POST /api/inquiry-letters/{letter_id}/cancel` | 仅 DRAFT 可取消 | 零覆盖，实现正确 |
| `POST /api/logistics/records/{record_id}/cancel` | 仅 planned 可取消 | 零覆盖，实现正确 |
| `POST /api/proposal-generation/section-tasks/{id}/cancel` | 章节任务取消 | 零覆盖 |
| `POST /api/proposal-generation/section-tasks/{id}/submit-external-result` | 外部结果回传 | 零覆盖 |
| `POST /api/score-cards/{card_id}/confirm` | 服务端重算总分 + 幂等 | 零覆盖，实现正确 |
| `POST /api/templates/{template_id}/confirm` | 置 confirmed 幂等 | 零覆盖，实现正确 |
| `POST /api/tenants/{tid}/solutions/{sid}/final/deposit-knowledge` | 定稿方案沉淀 | 零覆盖 |

> 这 12 条是**测试覆盖缺口**，不是缺陷：其中 6 条已读码确认状态门禁正确（见 §5）。
> 与 §2 的 reject 不同 —— reject 是"零覆盖 **且** 一调用就 500"，只有真的调一次才能区分。

### 4.3 与"文本匹配法"的差异（再次印证文本法不可用）

同一批端点用"路由路径正则 in 测试源码"得到 **14** 条零命中，比探针多出：

- `POST /api/proposal-generation/section-tasks/{id}/advance-external`
- `POST /api/proposal-generation/section-tasks/{id}/review`

探针证明这两条**确实被分派过** —— 测试里 URL 是拼接构造的，正则匹配不到。
即文本法在本仓库恒定产生假阳性，不能作为"未覆盖"的依据。

---

## 5. 判定为"不是缺陷"的项（勿再改）

### 5.1 选型空版本可提交（维持 47A-10 结论）

与报价域 47A-09 形态相同但**不是**缺陷：报价 `quote_items` 仅 DRAFT 可改，空版本提交后
永远锁不住；选型 `EDITABLE_VERSION_STATUSES = ("DRAFT","REVIEWING")`，REVIEWING 仍可补
需求/候选/匹配。`test_fact3_reviewing_editable_then_confirm_succeeds` 已实证补齐后 confirm 200。

### 5.2 `/api/bid-knowledge/review`（零测试但实现正确）

`bid_knowledge_service.update_asset_status` 有完整 5 态迁移表：

```
DRAFT→WAITING_HUMAN；WAITING_HUMAN→APPROVED/REJECTED；APPROVED→ACTIVE/DRAFT；
ACTIVE→APPROVED/DRAFT；REJECTED→DRAFT
```

非法跃迁 `ValueError`（route 映射 400）；非 BidCase 资产直接 `ValueError("仅 BidCase 支持状态机变更")`。

### 5.3 `logistics cancel` / `inquiry cancel`（零测试但实现正确）

`submission_service.cancel_record` 仅 `planned` 可取消；`inquiry_service.cancel_letter` 仅 `DRAFT` 可取消，
其余状态抛 `*LifecycleError` → 409。

### 5.4 组装 / 交付 / 复盘域已有负路径

- 组装：`test_phase36_bid_assembly.py` 覆盖 blocker 拒绝（409）、缺权限（403）、
  v2 freeze 失败时 v1 保持 FROZEN、成功 freeze 原子 supersede。
- 交付：`test_delivery_01.py` 5 处 409（无条目 / 未就绪 / 已冻结 / 幂等）。
- 复盘：`test_repair24_retrospective.py` 覆盖 confirm 需评审态+他人复核、未确认不可沉淀、
  reject 需理由并可重提。

---

## 6. 其他记录（未改）

| 项 | 说明 |
|---|---|
| `_ALLOWED_TRANSITIONS` 死常量 | `analysis_service.py:40` 与 `quote_service.py:40` 各一份，全仓无引用；实际门禁是逐函数 `if status != X`。删除会改变"声明式文档"作用，留待裁决 |
| 冻结规范与实现不一致 | `docs/phase-33-structured-tender-analysis-spec.md:18` 仍写 4 态 CHECK。该文件为冻结规范，未擅自修改；实现侧以 `144033` 迁移为准 |
| 迁移 `down/up` 的 REJECTED 行回退 | `144033.downgrade` 会先 `UPDATE ... SET status='DRAFT' WHERE status='REJECTED'` 再收紧约束；此路径已在 SQLite（`test_downgrade_base_clears_then_reupgrade`）跑通，**未在 PG 上用真实 REJECTED 行演练** |

---

## 7. 全量运行的红灯归属（4320 例 / 43 失败 / 4 错误）

| 数量 | 失败项 | 根因 | 归属 |
|---|---|---|---|
| 3 ERROR | `test_repair47a10_template_merge_binding.py` 全部 | 我在本轮全量运行**进行中**把 `engine` 改成 `tmp_engine`，中途文件处于半改状态 | **本轮操作伪影**，非代码缺陷；改完后单独复跑 3 例全通过 |
| 12 + 11 + 9 | `test_apply_01b_frame` / `01c_strategy_handler` / `01a_content_persistence` | `TypeError: HumanGateService.mark_for_review() got an unexpected keyword argument 'content_json'` —— 服务层签名被其它会话的未提交改动改掉了 | 其它会话在飞改动 |
| 5 + 1 | `test_04c_token_metadata_persistence` / `test_04c_service_execution_metadata` | `(None,None,None) == (0,0,0)` —— `ai_executions` token 列默认值行为变化 | 其它会话在飞改动 |
| 2 FAIL | `test_test_isolation` 静态扫描 | `test_repair43_provider_chain.py:29`、`test_repair45_permission_matrix.py:37` 用 `create_all(bind=engine)`；`test_repair33a_pool_timeout.py:15` `from database import engine` | 其它会话未提交的新文件（`git status` 均为 `??`） |
| 1 FAIL | `test_phase42_audit_coverage[ai.py]` | `apply_review` 在 HEAD 存在、被其它会话未提交的 `routers/ai.py` 删除 | 其它会话在飞改动（47A-10 已记录） |
| 1 ERROR | `test_m1b_api_409_contract` | 单独跑通过；全量跑报 ERROR，属用例间状态/时序污染 | 既存脆弱点，未修 |
| 1 FAIL | `test_llm_config_path` | `_loopback_hint` 依赖容器检测环境变量 | 环境相关，未修 |
| 1 FAIL | `test_alembic_migration::test_legacy_db_stamped_without_data_loss` | `init_db` 把 legacy 库 stamp 到 `3f1c0b7a9d24` 后回放 144029，而 `create_all` 已建出 `retrospectives` → `table already exists` | **预存在**；**移除 144033 后同样失败**，与本次迁移无关 |

> 本轮同时修正了自己上一轮（47A-10）遗留的同类问题：4 个 `test_repair47a10_*.py`
> 使用 `bind=engine`，已统一改为 `tmp_engine`（隔离红线静态扫描要求）。
> 上述 44 条非本轮红灯**未修**：涉及其它会话在飞文件，按纪律不重写。

---

## 8. 测试证据（真实运行，junit 计数）

| 批次 | 文件 | 例数 | 结果 |
|---|---|---|---|
| 本轮新增 | 1 | 13 | 全通过 |
| 分析/报价/选型/组装/交付/复盘/知识沉淀 合并回归 | 17 | **199** | 0 失败 / 0 错误 / 0 skip（276.8s） |
| 迁移套件 | 1 | 22 | 21 通过 / 1 既有红（§7 末行） |
| 隔离守卫 | 1 | 8 | 6 通过 / 2 既有红（他人文件，§7） |
| 全量（含探针） | 288 | **4320** | 43 失败 / 4 错误，归属见 §7；无一条由本轮改动引入 |

---

## 9. 变更文件

| 文件 | 类型 |
|---|---|
| `backend/models.py` | 修改（2 处 REJECTED；同文件另有其它会话未提交改动，未触碰） |
| `backend/analysis_service.py` | 修改（常量 + 注释） |
| `backend/alembic/versions/144033_analysis_version_rejected_status.py` | 新增 |
| `backend/tests/test_repair47a11_state_machine_negative.py` | 新增（13 例） |
| `backend/tests/test_repair47a10_{quality_item,selection_submit,solution_section,template_merge}_binding/semantics.py` | 修改（`engine` → `tmp_engine`，隔离红线） |
| `backend/_route_probe_plugin.py` | 新增（探针工具，非测试文件） |

未 stage / 未 commit / 未 push；工作树中其它会话的在飞改动原样保留。

---

## 10. 三条经验

1. **"有实现"不等于"能工作"。** 一个 100% 返回 500 的端点可以长期存活，因为它同时满足：
   前端不调用、测试不覆盖、错误被统一包装成可重试的 500。判定缺陷的第一道筛子应该是
   "有没有任何测试真的调用过这个路由"，而不是读代码觉得逻辑对。
2. **同一个枚举在多处定义，就等于没有定义。** 常量、CHECK 约束、服务层赋值三处只要漏一个值，
   结果是运行期 500 而不是编译期报错；而缺少负路径用例时，这个 500 会被误当成"历史遗留红"。
3. **工具必须先自证有效。** 探针把 `list` 塞进 `set`，`TypeError` 被 `except` 吞掉，
   跑满 45 分钟产出空集 —— 没有"结果非空"的健全性断言，工具会安静地给出没有结论的结论。

---

## 入库说明（2026-12-26）

- 模型/迁移侧前置已入库：`144033`（`ANALYSIS_VERSION_STATUSES` 补 `REJECTED` + `TenderAnalysisVersion` CHECK）、
  `models.py` 同批；本轮入库 `backend/tests/test_repair47a11_state_machine_negative.py`（13 例状态机负路径）。
- 同批 47A-12 入库时一并补 `backend/bid_knowledge_service.py` 的知识资产审批门禁修复（47A-15：类型校验先于存在性、
  `approved_at` 写模型真实列、未知类型 ValueError 一致），见 `docs/API_BATCH7_REPAIR47A12.md` 入库说明。
