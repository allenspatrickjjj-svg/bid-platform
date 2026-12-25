# REPAIR-47A-08 — 剩余 U 类接口与复盘（飞轮）链路深度验收

> 执行时间：2026-12-06 15:55 – 16:55（+08:00）
> 基线：HEAD `f41e77c`，dirty 285，staged 0，Alembic `144031` → `144032`
> 运行环境：dev PostgreSQL 16（`127.0.0.1:55445/bid`），API `127.0.0.1:18097`（uvicorn 单进程）
> 证据口径：全部结论来自**当轮**真实 HTTP 调用 + 数据库前后读；未继承任何历史 PASS。

---

## 0. 结论速览

| 项 | 结论 | 说明 |
|---|---|---|
| 复盘完整状态机 | **PASS** | DRAFT→PENDING_REVIEW→CONFIRMED；驳回→REJECTED→再编辑→重提→确认全链路实测 |
| won → 成功案例 | **PASS** | `bid_cases` +1，`source_retrospective_id`/`biz_project_id` 均为真实外键 |
| lost/invalid/abandoned → 失败案例 | **PASS** | `failure_cases` +2（lost、abandoned），失败原因/改进/竞争分析字段落库 |
| unknown → 不生成案例 | **PASS** | `case_kind=null, skipped="outcome=unknown 不生成案例"`，两表均 0 行 |
| 知识沉淀幂等 | **PASS** | 二次沉淀 `deposited=false, idempotent=true`，文档 id 不变、案例不重复 |
| 案例 ↔ 复盘双向可追溯 | **PASS** | `GET /api/cases/{kind}/{id}` 返回来源复盘与条目；`knowledge_documents.provenance` 含 retrospective_id |
| 知识正文哈希一致性 | **PASS** | `content_hash` 与 chunk 正文 sha256 逐字节相等 |
| 审计留痕 | **PASS** | `create→add_finding→submit→(reject→update→submit)→confirm→deposit` 顺序完整，`self_review=true` 显式标注 |
| **跨租户写入（飞轮 run / 沉淀）** | **FIXED** | 修复前 tenant-1 用户可在 tenant 5 成功写入 `ai_jobs#13`；修复后 404 且零写入 |
| **知识库编码全局唯一** | **FIXED** | 第二个租户永远无法建同名库（500）；改为 (tenant_id, code) 唯一 |
| 案例中心前端入口 | **ADDED** | 原 `GET /api/cases` 无任何前端调用者（U 类），现接入复盘页并浏览器验证 |
| 迁移用例表数断言 | **FIXED（既有红）** | `EXPECTED_HEAD_TABLES` 自 REPAIR-24 起未同步（159 vs 161），非本轮引入 |
| 全量 559 端点逐条定论 | **NOT_DONE** | 本轮只完成复盘/飞轮/案例域；其余 U 类仍需后续批次 |

---

## 1. 复盘状态机：负路径优先

先证明「不该发生的都没发生」，再证明「该发生的确实发生了」。

| 调用（复盘 #8，DRAFT） | 状态码 | 响应 |
|---|---|---|
| `POST /retrospectives/8/submit`（0 条目） | 400 | 至少需要一条复盘条目才能提交审核 |
| `POST /retrospectives/8/confirm` | 409 | 仅 PENDING_REVIEW 可确认（当前 DRAFT） |
| `POST /retrospectives/8/deposit` | 409 | 只有 CONFIRMED 复盘可沉淀知识（当前 DRAFT） |
| `POST /retrospectives/8/reject` `{reason:"  "}` | 409 | 状态校验先于原因校验（DRAFT 不可驳回） |
| `PATCH /retrospectives/8` `{outcome:"maybe"}` | 400 | outcome 必须为 (won, lost, invalid, abandoned, unknown) |
| `GET /retrospectives/8`（X-Tenant-ID: 5） | 404 | 租户或资源不存在 |
| `POST /retrospectives/8/findings`（tenant 5） | 404 | 租户或资源不存在 |

创建幂等：同 `tender_id` 再次 `POST /retrospectives` → `200 {created:false, id:8}`，**未覆盖**已有 summary。

正路径（won）：

```
POST /findings ×4 (success/failure/risk/improvement) → 200  id=10..13
POST /submit  → 200  status=PENDING_REVIEW  submitted_by=管理员
POST /confirm → 200  status=CONFIRMED       confirmed_by=管理员
POST /confirm → 409  仅 PENDING_REVIEW 可确认（当前 CONFIRMED）
PATCH /{id}   → 409  CONFIRMED 状态不可编辑（仅草稿/驳回可改）
```

驳回路径（abandoned，复盘 #11）：

```
submit → 200 PENDING_REVIEW
reject {reason:""}          → 400 驳回必须填写原因
reject {reason:"结论缺少金额依据"} → 200 REJECTED
PATCH  summary               → 200 REJECTED 仍可编辑
submit → 200 PENDING_REVIEW（重提）
confirm → 200 CONFIRMED
PATCH → 409（终态不可变）
```

> 说明：`confirm` 允许提交人自审（单账号租户必须能闭环），但路由层把
> `self_review=true` 写入审计 detail，可事后追责。此为既定设计，本轮未改。

---

## 2. 案例投影：按 outcome 分流

| 复盘 | outcome | 沉淀返回 | 落库 |
|---|---|---|---|
| #8（tender 13） | won | `case_kind=success, case_id=5, created=true` | `bid_cases#5`：`case_code=RETRO-8`、`project_id=20`、`biz_project_id=20`、`tender_id=13`、`source_retrospective_id=8`、`lifecycle_status=APPROVED`、`human_approval_state=APPROVED` |
| #9（tender 15） | lost | `case_kind=failure, case_id=3` | `failure_cases#3`：`source_retrospective_id=9`、`biz_project_id=22`、`failure_reasons` 两条、`improvement_suggestions`、`competition_analysis` 均已填 |
| #10（tender 17） | unknown | `case_kind=null, skipped="outcome=unknown 不生成案例"` | `bid_cases` / `failure_cases` 中 `source_retrospective_id=10` 均为 **0 行**；知识文档 #14 仍正常生成 |
| #11（tender 10） | abandoned | `case_kind=failure, case_id=4` | `failure_cases#4` |

计数变化（前后对比）：

```
retrospectives      7  → 11   (+4)
retrospective_findings 9 → 19 (+10)
knowledge_documents 11 → 16   (+5：4 条复盘沉淀 + 1 条 tender 级飞轮沉淀)
bid_cases           4  →  5   (+1，won)
failure_cases       2  →  4   (+2，lost/abandoned)
```

> `bid_cases` 共 5 行，其中 1 行为 REPAIR-24A 之前的历史案例（`source_retrospective_id IS NULL`），
> 因此 `GET /api/cases?kind=success` 返回 4 条——这不是丢数据，是「只暴露来源为复盘的案例」的设计。

unknown **没有**被当成失败案例，这是本轮重点核对的边界。

---

## 3. 知识沉淀与可追溯性

`POST /retrospectives/8/deposit` 首次：

```json
{"retrospective_id":8,"knowledge_document_id":12,"deposited":true,
 "idempotent":false,"case_kind":"success","case_id":5,"created":true}
```

二次（幂等重放）：

```json
{"retrospective_id":8,"knowledge_document_id":12,"deposited":false,
 "idempotent":true,"case_kind":"success","case_id":5,"created":false}
```

落库核对：

- `knowledge_documents#12`：`source_type=retrospective`、`source_id=8`、`knowledge_base_id=1`、`content_hash` 非空
- `provenance`：`{"retrospective_id":8,"tender_id":13,"biz_project_id":20,"outcome":"won","confirmed_by":"管理员","confirmed_at":"2026-12-06 15:59","finding_count":4}`
- `knowledge_chunks` 正文含【成功经验】【失败原因】【问题与风险】【改进措施】四段，条目带 `(证据 tender#13)`
- 重算 `sha256(chunk.content) == knowledge_documents.content_hash` → **True**（逐字节一致）

案例详情双向追溯（`GET /api/cases/success/5`）：

```json
{"kind":"success","case_id":5,"title":"R24A 案例联动招标","tender_id":13,
 "retrospective_id":8,"approval":"APPROVED",
 "retrospective":{"id":8,"outcome":"won","status":"CONFIRMED","summary":"47A08 成功链路验证", ...}}
```

跨租户读取案例/案例列表 → 404；`kind` 非法 → 400。

---

## 4. 缺陷 1（P1）：飞轮 run / 知识沉淀可跨租户写入

### 现象

```bash
# 以 tenant-1 用户（admin，仅属于 tenant 1）调用
POST /api/tenants/5/flywheel/run {"tender_id":3}
→ 200 {"tender_id":3,"ops_loop":{"job_id":13,"status":"completed", ...}}
# 数据库出现 ai_jobs#13, tenant_id=5
```

```bash
POST /api/tenants/5/tenders/3/deposit-knowledge {"confirmed":true}
→ 500 {"detail":"知识库编码已存在: bid-experience", ...}
# 500 只说明业务层报错，鉴权层根本没有拦截：请求已进入 _ensure_knowledge_base
```

对照：同文件读端点 `GET /api/tenants/5/knowledge/bases` → 404（BP-SEC-FIX-09 已加成员校验）。

### 根因

`backend/routers/flywheel.py` 的 `run_flywheel` / `deposit_knowledge` 使用
`user=Depends(get_optional_current_user)`，**从未调用 `resolve_tenant_for_user`**，
路径 `tenant_id` 被直接当作可信租户使用。

### 修复

```python
def _member_tenant(db, user, tenant_id) -> int:
    if user is None:
        raise HTTPException(401, "未登录或缺少凭证")
    return resolve_tenant_for_user(db, user.id, tenant_id)
```

`run_flywheel`（tender_id 校验后）与 `deposit_knowledge`（Knowledge Gate 校验后）
各插入一次调用，非成员 → 404（不泄露存在性）。同时把
`DuplicateKnowledgeBaseError` 映射为 409（原先落到 500 并回传内部文本）。

### 复测

| 调用 | 修复前 | 修复后 |
|---|---|---|
| `POST /api/tenants/5/flywheel/run`（tenant-1 用户） | 200 + 写入 ai_jobs#13 | **404**，`ai_jobs` 无新行 |
| `POST /api/tenants/5/tenders/3/deposit-knowledge` | 500（已进入业务层） | **404**，无知识文档写入 |
| `POST /api/tenants/1/flywheel/run` | 200 | 200（无回归） |
| `POST /api/tenants/1/tenders/13/deposit-knowledge` | 200 | 200，doc#16 |

---

## 5. 缺陷 2（P1）：`knowledge_bases.code` 全局唯一 → 多租户沉淀不可用

### 现象

`rag.create_knowledge_base` 用 `filter(KnowledgeBase.code == code)` 判重，
数据库上 `knowledge_bases_code_key` 也是**全局**唯一索引。第二个租户沉淀复盘时
必然抛 `DuplicateKnowledgeBaseError`，HTTP 层表现为 500：

```
{"detail":"知识库编码已存在: bid-experience","error_code":"INTERNAL_ERROR","retryable":true}
```

这与业务语义直接冲突：`flywheel._ensure_knowledge_base` 按 `(tenant_id, code)` 查询，
`legacy_rag` 使用 `legacy-sources-{tenant_id}` 的按租户编码。也就是说：**全平台只有一个租户能用经验库**。

### 修复

1. `models.KnowledgeBase`：`code` 去掉 `unique=True`，新增
   `UniqueConstraint("tenant_id", "code", name="uq_knowledge_base_tenant_code")`。
2. `rag.create_knowledge_base`：判重限定到租户。
3. 迁移 `144032`：`DROP CONSTRAINT knowledge_bases_code_key` → `CREATE UNIQUE INDEX uq_knowledge_base_tenant_code (tenant_id, code)`。

### 迁移踩坑（已修）

第一版只 `DROP INDEX`，PostgreSQL 报
`DependentObjectsStillExist: cannot drop index knowledge_bases_code_key because constraint ... requires it`
→ 必须先 `DROP CONSTRAINT`。SQLite 分支的 `batch_alter_table` 在 `with` 退出时才执行 DDL，
`try` 必须包住整个 `with`，否则「本来就没有该约束」的新库会被 `ValueError` 打断。

### 复测

```
knowledge_bases 索引（PG16）：
  knowledge_bases_pkey            UNIQUE (id)
  uq_knowledge_base_tenant_code   UNIQUE (tenant_id, code)
alembic_version = 144032
```

单测：两个租户各自创建 `bid-experience` 成功；同租户重复仍抛 `DuplicateKnowledgeBaseError`。

---

## 6. 缺陷 3（既有红）：迁移用例表数断言漂移

`tests/test_alembic_migration.py::test_upgrade_head_creates_all_tables` 失败：
`assert 161 == 159`。

**不是本轮引入**。证据：在**我的 144032 之前**（upgrade 到 144031）统计业务表即为 161，
且 `retrospectives` / `retrospective_findings` 已存在——REPAIR-24（144029）加表后常量未同步。

处理：把 `EXPECTED_HEAD_TABLES` 从 159 更正为 161 并写明来源。
本轮迁移 144032 只改索引，不增减表。

> 剩余 1 例失败属**他人未提交工作**，本轮不改：
> `test_legacy_db_stamped_without_data_loss` 先 `Base.metadata.create_all`（模型已含
> retrospectives）再 `init_db` → 迁移 144029 再次 `create_table("retrospectives")`
> 抛 `table retrospectives already exists`。根因是 144029 对「表已存在」不幂等，
> 修复需改动另一会话的未提交迁移文件，不在本轮授权范围。已如实记录，未擅自修改。

---

## 7. 案例中心：从 U 类到可点击入口

排查发现：

- `frontend/src/api.js` 有 9 个复盘方法，`RetrospectiveCenter.tsx` 覆盖了
  create/open/patch/finding/submit/confirm/reject/deposit（A 类）；
- **`GET /api/cases`、`GET /api/cases/{kind}/{id}` 全仓无任何调用者** → U 类。
  也就是说复盘沉淀后用户只能看到「成功案例 #5」这个 Tag，无法进入案例列表与详情。

本轮补齐：

- `api.js`：`listCases(params, tenantId)`、`getCase(kind, caseId, tenantId)`
- `api.d.ts`：对应类型声明
- `RetrospectiveCenter.tsx`：新增 `CaseCenterPanel`（全部/成功/失败筛选 + 列表 + 详情，
  详情回溯来源复盘与条目）

### 浏览器验证（Playwright + Chromium，真实后端 18097）

```
GET /  →  /retrospective 页面加载，0 个 pageerror
/api/cases?limit=50                 200  items=8
/api/cases?limit=50&kind=success    200  items=4   表格 4 行，首列全为「成功」
/api/cases?limit=50&kind=failure    200  items=4   表格 4 行，首列全为「失败」
/api/cases/failure/3                200  详情：失败案例 · 招标 #15 · 来源复盘 #9 · 审批 APPROVED
                                          复盘结果 未中标 · 确认人 管理员 · 摘要：47A08 失败链路验证
                                          失败原因×2 / 改进措施 / 问题与风险 四类条目齐全
```

截图已核对：面板「案例中心（4）」、筛选按钮、表格列（类型/编号/标题/招标/复盘/操作）、
右侧详情均无重叠或溢出。

构建：`npx tsc --noEmit` 干净；`npx vite build --outDir D:/tmp_r47a08_dist` 成功
（默认 `dist` 目录因沙箱 safe-delete 垫片清空超时失败，属环境限制，非代码问题）。

---

## 8. 测试证据

新增 `backend/tests/test_repair47a08_flywheel_tenant.py`（6 例）：

| 用例 | 断言 |
|---|---|
| `test_flywheel_run_cross_tenant_rejected` | 403/404，且 `ai_jobs` 计数不变（零写入） |
| `test_deposit_knowledge_cross_tenant_rejected` | 403/404，且知识文档计数不变 |
| `test_flywheel_run_same_tenant_allowed` | 200（不得一律拒绝） |
| `test_knowledge_base_code_unique_per_tenant` | 跨租户同名库可共存；同租户重复仍拒绝 |
| `test_deposit_knowledge_duplicate_kb_is_409` | 编码冲突映射为 409 且文案含「知识库编码已存在」 |
| `test_deposit_backfills_case_when_document_exists_without_link` | 幂等分支同样产生案例投影 |

回归（真实退出码 + 点阵计数）：

| 测试文件 | 结果 |
|---|---|
| `test_repair47a08_flywheel_tenant.py` | 6 passed |
| `test_flywheel_rest.py` + `test_repair21_flywheel_deposit.py` + `test_security_tenant_path_batch2.py` | 37 passed（exit 0） |
| `test_alembic_migration.py` | 21 passed / 1 failed（既有，见 §6） |

> 环境注记：本机 starlette 与 httpx 版本组合在 `-W error` 下会在
> `from fastapi.testclient import TestClient` 处抛 `StarletteDeprecationWarning`，
> 导致**既有**的 `test_flywheel_rest.py` 同样 collection error。故本地按默认告警策略执行；
> CI 依赖矩阵不同，最终以真实 runner 为准。

---

## 9. 本轮未做（不得视为通过）

1. Provider 配置→执行→飞轮复测（沿用 REPAIR-43 结论，本轮 NOT_RUN）。
2. 带真实项目/招标归属的 AI 任务人工确收（REPAIR-47A-05 遗留）。
3. 报价 `calculate` 的 MANUAL `unit_bid_price` 字段契约（仍 400，未盲改）。
4. 其余 U 类写接口（101 条）与 559 端点中尚未逐条定论部分。
5. 平台级（非登录）限流：仍为设计文档，未实现。
6. 全量 pytest（约 50 分钟）未跑；本轮只跑受影响文件。

---

## 10. 变更文件

```
backend/routers/flywheel.py                                   跨租户成员校验 + 409 映射
backend/models.py                                             KnowledgeBase 唯一性收敛到租户
backend/rag.py                                                create_knowledge_base 按租户判重
backend/retrospective_service.py                              幂等分支补 sync_case
backend/alembic/versions/144032_knowledge_base_tenant_code_unique.py   （新增）
backend/tests/test_repair47a08_flywheel_tenant.py              （新增，6 例）
backend/tests/test_alembic_migration.py                       EXPECTED_HEAD_TABLES 159→161
frontend/src/api.js                                           listCases / getCase
frontend/src/api.d.ts                                         类型声明
frontend/src/pages/RetrospectiveCenter.tsx                    CaseCenterPanel
```

未 stage、未 commit、未 push；未触碰生产库。

---

## 入库说明（2026-12-25）

- 随复盘/飞轮模块依赖链单独入库：`retrospective_service.py`、`routers/retrospective.py`（含 `main.py` 仅挂载
  retrospective 路由的 hunk）、`flywheel.py`（复盘知识回流幂等键）、`routers/flywheel.py`（`_member_tenant`
  成员校验 fail closed + `DuplicateKnowledgeBaseError → 409`；同文件另含 47A-12 的 RBAC 403 映射）、
  `rag.py`（知识库编码唯一性收敛到租户内）、`bid_knowledge_service.py`（仅 FailureCase 名称取 `project_name` hunk）。
- 测试：`test_repair24_retrospective.py`、`test_repair24a_case_link.py`、`test_repair47a08_flywheel_tenant.py`、
  `test_repair21_flywheel_deposit.py`。
