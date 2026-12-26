# API BATCH 7 · REPAIR-47A-12：零覆盖动作端点的 HTTP 门禁验证

- 任务：`零覆盖动作端点 HTTP 门禁验证（12 条零命中写端点）`
- 领取时间：2026-12-06T20:19:52+08:00
- 完成时间：2026-12-06T21:10 前后
- HEAD：`f41e77c`（未 commit / 未 push / 未 stage，`git diff --cached` = 0）

---

## 1. 结论速览

| # | 结论 | 状态 |
|---|---|---|
| 1 | 12 条零命中动作端点**全部**获得 HTTP 级门禁用例（正/负/幂等三层） | 完成 |
| 2 | 新增 `backend/tests/test_repair47a12_zero_coverage_gates.py`，**46 例**全通过 | PASS |
| 3 | 发现并在本轮修复 **2 个真实缺陷**（均为「错误码错配」族） | FIXED |
| 4 | 其余 10 条读码 + 实调一致：**实现正确，纯覆盖缺口**，未改实现 | PASS |
| 5 | 相关 20 个既有套件宽回归 **276 例 0 失败**，零回归 | PASS |
| 6 | 测试隔离红线复查：新增文件零命中；2 处红仍为他人未跟踪文件 | PASS（附注） |
| 7 | 真实 18097 探针：飞轮沉淀 **500 复现**；执行器数据面 401/403 正确 | 部分（1/2 缺陷线上可复现） |

> 关键判断：探针只能证明"从未被测"，不能证明"可用"。本轮沿用 REPAIR-47A-11
> `/reject` 的教训——**只有真调一次才能区分"没测试"和"不能用"**。结果证明确实
> 藏着两条 README 看不出的错误码缺陷。

---

## 2. 12 条端点 × 覆盖矩阵

| # | 端点 | 落点 | 用例数 | 实现是否正确 | 处理 |
|---|---|---|---|---|---|
| 1 | `POST /api/score-cards/{id}/confirm` | `routers/scorestrategy.py:627` | 4 | ✅ | 补测试 |
| 2 | `POST /api/templates/{id}/confirm` | `routers/template_library_api.py:156` | 3 | ✅ | 补测试 |
| 3 | `POST /api/clarification/letters/{id}/confirm` | `routers/clarification.py:201` | 3 | ✅ | 补测试 |
| 4 | `POST /api/ai-authoring/cancel` | `routers/ai_authoring_api.py:213` | 4 | ✅ | 补测试 |
| 5 | `POST /api/bid-knowledge/review` | `routers/bid_knowledge_center.py:305` | 7 | ❌ **缺陷 A** | 修复 + 补测试 |
| 6 | `POST /api/bid-intel/documents/{id}/confirm` | `routers/bid_intel.py:89` | 6 | ✅ | 补测试 |
| 7 | `POST /api/proposal-generation/section-tasks/{id}/cancel` | `routers/proposal_generation.py:570` | 3 | ✅ | 补测试 |
| 8 | `POST .../section-tasks/{id}/submit-external-result` | `proposal_generation.py:515`(svc) | 3 | ✅ | 补测试 |
| 9 | `POST /api/inquiry-letters/{id}/cancel` | `routers/inquiries.py:293` | 5 | ✅ | 补测试 |
| 10 | `POST /api/logistics/records/{id}/cancel` | `routers/logistics.py:208` | 4 | ✅ | 补测试 |
| 11 | `POST /api/external-dispatch/attempts/{id}/deposit-knowledge` | `routers/external_dispatch.py:407` | 2 | ✅（数据面守卫正确） | 补测试（双层） |
| 12 | `POST /api/tenants/{tid}/solutions/{sid}/final/deposit-knowledge` | `routers/flywheel.py:177` | 2 | ❌ **缺陷 B** | 修复 + 补测试 |

---

## 3. 缺陷 A：知识资产审批把「不存在 / 跨租户」映射成 **500 + retryable**

### 3.1 复现

有 `knowledge.approve` 权限的主体，对一个不存在的资产发起审批：

```
POST /api/bid-knowledge/review?asset_id=999999&asset_type=BidCase&status=APPROVED
→ 500 {"detail":"审批失败: 资产不存在/无权限",
       "error_code":"INTERNAL_ERROR","retryable":true}
```

期望 `404`。跨租户（资产属于其它租户）同样 500，且响应体把服务端内部异常文本直接透出。

### 3.2 根因

`bid_knowledge_service._get_owned_asset()` 对「查不到 / 不属于本租户」抛
`KnowledgeTraceReferenceError`，其继承链是：

```
KnowledgeTraceReferenceError → KnowledgeTraceError → Exception
```

而 `routers/bid_knowledge_center.py` 的 `review_knowledge_asset` 只显式捕获
`ValueError` / `PermissionError` / `HTTPException`，**这条异常穿过了全部三档**
落到末尾：

```python
except Exception as e:
    raise HTTPException(status_code=500, detail=f"审批失败: {str(e)}")
```

于是"资源定位失败"被打成 `500 INTERNAL_ERROR`，还被 `api_errors` 标注
`retryable: true` —— 调用方会把它当成瞬时故障反复重试一个永远不会成功的请求。

### 3.3 修复

`routers/bid_knowledge_center.py`：

```python
from knowledge_traceability import KnowledgeTraceReferenceError
...
    except KnowledgeTraceReferenceError as e:
        # REPAIR-47A-12：_get_owned_asset 抛的基类是 Exception，
        # 既非 ValueError 也非 PermissionError，此前落到 except Exception → 500。
        # 语义上是"资源定位失败"，且 500+retryable 会让调用方误判为瞬时故障。
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(e))
```

### 3.4 修复后（同一套 HTTP 栈实测）

| 场景 | 修前 | 修后 |
|---|---|---|
| 资产不存在 | 500 | **404** |
| 跨租户资产 | 500 | **404**，状态不变 |
| `asset_type=FailureCase` 且该行存在 | 500 | **400**「仅 BidCase 支持状态机变更」 |
| `asset_type=FailureCase` 且该行不存在 | 500 | **404**（先定位再判语义，正确） |
| DRAFT→ACTIVE 非法迁移 | 400 | 400（本已正确） |
| 缺 `knowledge.approve` | 403 | 403（本已正确） |
| DRAFT→WAITING_HUMAN | 200 | 200，`lifecycle_status` 与 `human_approval_state=PENDING` 均落库 |

### 3.5 为什么长期隐身

1. 探针证明该路由**测试源码零命中**，从未有人调用过；
2. 权限检查在前，dev 库 tenant 1 的 admin **没有** `knowledge.approve`
   （只读核实：29 个权限点中不含它），所以真实服务上先返回 403，
   500 分支要"有审批权但资产不存在"才暴露；
3. `KnowledgeTraceReferenceError` 的名字像"追踪引用问题"，不像"资源不存在"，
   读码时极易误判为已处理。

---

## 4. 缺陷 B：飞轮终稿沉淀把「权限不足」映射成 **500 + retryable**

### 4.1 复现（真实运行服务 127.0.0.1:18097）

```
POST /api/tenants/1/solutions/1/final/deposit-knowledge  {"final_version":1}
→ 500 {"detail":"飞轮操作失败","message":"飞轮操作失败",
       "error_code":"INTERNAL_ERROR","retryable":true}
```

### 4.2 根因

`routers/flywheel.py:177` 用 `rbac.assert_permission(..., "knowledge.deposit")`，
无权限时抛 `PermissionDeniedError(RbacError)`。而 `_err()` 的分支表里
**没有 PermissionDeniedError**，最后一行：

```python
return HTTPException(status_code=500, detail="飞轮操作失败")
```

### 4.3 同一权限、两个端点、两种答案

这是本轮最有说服力的横向证据：dev PG tenant 1 的 admin 主体
**同时缺** `knowledge.approve` 与 `knowledge.deposit`（只读核实），

| 端点 | 缺失权限时的响应 |
|---|---|
| `/api/bid-knowledge/review` | **403 FORBIDDEN**（router 显式 `has_permission` 判定） |
| `/api/tenants/1/solutions/1/final/deposit-knowledge` | **500 INTERNAL_ERROR, retryable:true** |

同一个"没权限"，一个诚实、一个伪装成服务端故障。

### 4.4 修复

`routers/flywheel.py`：

```python
def _err(e: Exception) -> HTTPException:
    from rbac import PermissionDeniedError
    from identity_bridge import IdentityNotBoundError
    if isinstance(e, (PermissionDeniedError, IdentityNotBoundError)):
        return HTTPException(status_code=403, detail=str(e))
    ...
```

同时覆盖 `IdentityNotBoundError`（身份未绑定同属"拒绝"而非"故障"）。

### 4.5 修复后

| 场景 | 修前 | 修后 |
|---|---|---|
| 缺 `knowledge.deposit` | 500 | **403**，`detail` 含权限点名 |
| 身份未绑定 | 500 | **403** |

---

## 5. 十个"实现正确、只是没人测"的端点

读码与实调结论一致，均**未改实现**。要点：

### 5.1 `score-cards/{id}/confirm`（4 例）
- 空矩阵 → 400「评分矩阵为空，不能确认」，**状态仍 draft**
- 合计 70 ≠ 100 → 400 `SCORE_TOTAL_MISMATCH`，`expected/actual/delta/items` 全给出
- 权重漂移（`weight=0.9` vs `50/100=0.5`）→ 400 `SCORE_WEIGHT_DRIFT`
- 合法 → 200 `status=active, actual_total=100.0`；二次 → 200 `idempotent=True`
- `check_card_total` 返回 `float(actual)`（不是 dict），`confirm_card` 的
  `actual_total` 类型正确——读码时曾怀疑此处形状错，实测排除。

### 5.2 `templates/{id}/confirm`（3 例）
- 跨租户 → 404 且目标行 `confirmed` 仍为 0（不泄露存在性、不越权写）
- 不存在 → 404
- 正常 → `confirmed=1`；重复 → 200 且仍为 1

### 5.3 `clarification/letters/{id}/confirm`（3 例）
- 唯一条目 `included=False` → 409，`status` 仍 DRAFT、`confirmed_by` 未写
- 正常 → CONFIRMED + `confirmed_by` 落库；**重复确认不递增 `version`**（真幂等）
- 跨租户 → 404

### 5.4 `ai-authoring/cancel`（4 例）
- 不存在 → 404
- `pending` → `cancelled`，且 `external_called=False`（取消不产生外部调用）
- `sent` → 200 但**状态保持 sent 不被改写**（幂等，不"再推一次就过"）
- 跨租户 → 404 且原请求仍 `pending`

### 5.5 `bid-intel/documents/{id}/confirm`（6 例）
- 未关联项目 → 409；无有效提取 → 409 且 `score_items` 零写入
- 空 `item_ids` → 400；未知提取项 → 400 且零写入
- 正常 → 2 条 `score_items`，**分值取服务端已保存的提取结果**（40/30），
  不采信客户端提交；重复 → `created=[]`、`skipped=2`、行数仍 2
- 同名不同分值 → 409 conflicts，**不静默覆盖**，且不新建行

### 5.6 `section-tasks/{id}/cancel`（3 例）
- PENDING → CANCELLED；**二次 cancel → 409**（`ALLOWED_TRANSITIONS[CANCELLED] == set()` 真终态）
- 跨租户 → 404 且原状态不变
- ASSEMBLED（终态）→ 409

### 5.7 `section-tasks/{id}/submit-external-result`（3 例）
- 空正文 → 400/409，草稿零写入、状态不变
- `execution_mode=internal` → 拒绝，草稿零写入
- 正常 → 正文进 `proposal_section_drafts` 且 `status=PENDING`，
  章节推进到 `WAITING_HUMAN_REVIEW`，`result_hash` 锚定章节任务
  —— **验证「外部正文绝不直接成为 final」红线**

### 5.8 `inquiry-letters/{id}/cancel`（5 例）
- DRAFT → CANCELLED
- SENT → 409（`ck_inquiry_letter_sent_needs_body` 也要求 SENT 带正文，构造时需满足）
- CLOSED → 409
- 跨租户 → 404；缺 `inquiry.write` → 403

### 5.9 `logistics/records/{id}/cancel`（4 例）
- planned → cancelled；done → 409 且不回写；二次 cancel → 409；跨租户 → 404

### 5.10 执行器数据面（4 例，双层）
两条 `deposit-knowledge` 属 `EXECUTOR DATA PLANE`，HTTP 面**只允许拒绝**：

| 层 | 断言 | 实测 |
|---|---|---|
| HTTP | 未认证 | **401**「未登录或缺少凭证」 |
| HTTP | 人工会话 | **403**「…属 External Executor 数据面…人类会话禁止使用」 |
| HTTP | flywheel 沉淀（人工） | **403**（修复后） |
| 函数层 | `authenticated_principal=TenantUser` + `user=None`，attempt 为 RUNNING | **409**「仅已提交结果可沉淀」，状态不变 |

> 诚实标注：执行器正路径只能经 MCP authenticated executor（纯函数复用）进入，
> **HTTP 面无法构造**。故第 4 例以直接调用路由函数的方式覆盖，形态与 MCP 实际
> 调用一致，但这不等于"HTTP 正路径已验证"。

---

## 6. 真实运行服务探针（127.0.0.1:18097，**未重启**）

| 请求 | 结果 | 判读 |
|---|---|---|
| `POST /api/bid-knowledge/review?asset_id=999999...` | 403 FORBIDDEN | dev 库 admin 无 `knowledge.approve`，权限先于存在性 → 缺陷 A 线上不暴露 |
| `POST /api/tenants/1/solutions/1/final/deposit-knowledge` | **500 INTERNAL_ERROR retryable** | **缺陷 B 线上复现** |
| `POST /api/external-dispatch/attempts/999999/deposit-knowledge`（人工会话） | 403 | 数据面守卫正确 |
| 同上（无凭证） | 401 | 认证前置正确 |

**为什么缺陷 A 线上没复现**：只读查询 dev PG tenant 1 的 admin 主体 29 个权限点，
不含 `knowledge.approve`。要复现需先授该权限——属修改 dev 库授权状态，
本轮**未做**（避免干扰其它会话）。

**18097 未重启**：进程命令行 `uvicorn main:app --host 127.0.0.1 --port 18097`，
**无 `--reload`**，因此线上跑的仍是修复前代码。两处修复的验证凭证是
TestClient（真实 ASGI 栈：路由/依赖注入/中间件/异常处理器全走），
**不是**线上服务。restart 需授权，本轮按指令保留现有服务。

---

## 7. PostgreSQL 只读核对

```
alembic_version = 144033          （与上轮一致，本轮未产生迁移）
tenant 1 admin principal 权限点 = 29
  knowledge.approve : False
  knowledge.deposit : False
```

两条缺陷均为**纯 Python 异常映射**，不涉及 SQL/方言，故 SQLite 上的映射结论
与 PG 等价；未在 PG 上做写操作验证（本轮无新增写路径）。

---

## 8. 测试与回归

### 8.1 新增用例（46 例，全通过）

| 类 | 例数 | 覆盖 |
|---|---|---|
| `TestScoreCardConfirmGate` | 4 | 空矩阵/总分不符/权重漂移/合法+幂等 |
| `TestTemplateConfirmGate` | 3 | 跨租户/不存在/幂等 |
| `TestClarificationConfirmGate` | 3 | 无条目/合法+幂等/跨租户 |
| `TestAiAuthoringCancelGate` | 4 | 不存在/pending/sent 不改写/跨租户 |
| `TestKnowledgeReviewGate` | 7 | 404×3、400×2、200 落库、403 |
| `TestBidIntelConfirmGate` | 6 | 409×2、400×2、200+幂等、409 冲突 |
| `TestSectionTaskCancelGate` | 3 | 终态 409/跨租户/ASSEMBLED 409 |
| `TestSectionExternalResultGate` | 3 | 空正文/internal 拒绝/暂存落库 |
| `TestInquiryLetterCancelGate` | 5 | DRAFT/SENT/CLOSED/跨租户/403 |
| `TestLogisticsRecordCancelGate` | 4 | planned/done/二次/跨租户 |
| `TestExecutorDataPlaneGates` | 4 | 401/403×2、函数层 409 |

```
tests=46 failures=0 errors=0 skipped=0    time≈93s
```

### 8.2 宽回归（20 个相关套件）

```
tests=276 failures=0 errors=0 skipped=0   time≈182s   exit=0
```

覆盖：ai_authoring / bid_intel / clarification / external_dispatch（pipeline+identity）
/ flywheel（rest+repair21+repair47a08）/ phase28（knowledge_deposit+external_executor）
/ phase39（inquiry+logistics）/ phase57 / proposal（external_result+generation_api）
/ scorestrategy / score_points_total / template_library / w2_c01_knowledge_traceability

### 8.3 隔离红线复查

`tests/test_test_isolation.py`：`9 tests, 2 failed`，两处红仍是**他人未跟踪文件**：

```
?? test_repair33a_pool_timeout.py:15   from database import engine
?? test_repair43_provider_chain.py:29  create_all(bind=engine)
?? test_repair45_permission_matrix.py:37 create_all(bind=engine)
```

新增文件 `test_repair47a12_zero_coverage_gates.py` **零命中**（引擎变量一律 `tmp_engine`）。

### 8.4 已知预存在红

`test_phase42_audit_coverage[ai.py]`：`ai.py::apply_review 路由已不存在`
—— 与本轮无关（未触碰 `routers/ai.py`），上轮报告已记录。

---

## 9. 局限（诚实标注）

1. **缺陷 A 未在真实服务复现**：需 `knowledge.approve` 权限，dev 库 admin 没有，
   授权属修改 dev 库状态，本轮未做。凭证是 TestClient。
2. **两处修复均未在线上生效**：18097 无 `--reload` 且按指令不重启。
   "修复有效"的凭证是同一份代码下的 ASGI 实测，**不是**线上 200/403。
3. **执行器数据面正路径未在 HTTP 层验证**：只能经 MCP 函数复用，故第 4 例
   为直接函数调用。若需 HTTP 正路径证据，需要可用的 executor 凭证链路，本轮未具备。
4. **`bid_knowledge_center.update_asset_status` 有一个未修的小问题**：
   `APPROVED` 分支写 `asset.last_verified_at = utcnow()`，但 `BidCase` 模型
   **没有** `last_verified_at` 列（`models_bid_knowledge.py` 全文无此字段），
   赋值只落在 Python 实例属性上、**不落库**。审核时间因此没有持久化。
   本轮**未修**：改它要么加列（需迁移），要么改用既有 `approved_at`，
   属字段语义决策，不在"补门禁测试"范围内。已记录待裁。
5. 未跑全量 4320 例（约 50 分钟）。理由：本轮改动仅限两个 router 的异常分支，
   已用 20 个相关套件 276 例覆盖其调用面；全量留待下一次门禁。

---

## 10. 三条经验

1. **"零覆盖"与"不可用"是两件事，只有实调能分开。** 12 条端点里 10 条实现正确、
   2 条有真缺陷，比例接近 1:5。若沿用读码判断（"看着有守卫，应该是覆盖缺口"），
   这两条会继续留在库里，而它们恰好都属于**最危险的一类错误码**：把"拒绝"和
   "找不到"包装成 `500 + retryable:true`，让调用方对确定性失败反复重试。
2. **同一个缺失权限，两个端点给出两种答案，是定位映射缺陷最快的信号。**
   缺陷 B 是靠 `/bid-knowledge/review` 的 403 与 `final/deposit-knowledge` 的 500
   并排比对出来的——不是靠读 `_err`。以后做同类普查，先按"同一前置条件的多个端点"
   分组，比逐文件读异常分支有效得多。
3. **`except Exception → 500` 是这类缺陷的共同母体。** 两处缺陷都不是分支写错，
   而是"新增异常类型后没人回头补映射"，最后被兜底 `except` 静默吸收。
   兜底分支应当**只用于真正的未知错误**，且不应携带 `retryable: true`——
   本轮未动全局兜底策略（影响面大），只补了两个已知类型，已记为后续待裁项。

---

## 入库说明（2026-12-26）

- `backend/bid_knowledge_service.py`：47A-15 修复随本链入库 —— `SUPPORTED_ASSET_TYPES`/`ASSET_MODELS` 唯一事实来源、
  `review_asset` 类型能力校验**先于**存在性查询（未知/非 BidCase 一律 400 与数据无关）、`approved_at = utcnow()`
  写入模型真实列（原 `last_verified_at` 不存在于 BidCase，审批时间从未落库）、`_get_asset_query` 未知类型 ValueError
  （非 KeyError → 500）。已入库的 FailureCase `project_name` hunk（`86476b7`? 前序链）保持不变。
- 新增测试：`backend/tests/test_repair47a11_state_machine_negative.py`、`test_repair47a12_zero_coverage_gates.py`；
  干净树验证 47A-11 + 47A-12 共 **62 passed**。
