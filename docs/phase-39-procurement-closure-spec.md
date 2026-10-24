# Phase 39 — 递交物流 + 问询函 + 指标匹配接线（实施记录）

> 权威 spec：`docs/phase-31-v1.2-product-gap-discovery.md` §Phase 39（P1）
> Goal：补闭环阶段 20（递交/封装/异地开标）+ 问询函产品化 + product_match 接线。
> Acceptance：递交全过程留痕；问询函落库可跟踪；指标自动比对出符合/偏离建议。
> 依赖：Phase 38（里程碑域）、Phase 35（requirement ↔ spec）。

## 1. 交付切片

| 切片 | 内容 | 提交 |
| --- | --- | --- |
| 39.1 | 递交/封装/开标物流留痕（`submission_logistics` + 迁移 `140002` + API） | `e79bcab` |
| 39.2 | 问询函 canonical 域（`inquiry_letters` + 迁移 `140003` + AI 起草 + 跟踪） | `a3c4544` |
| 39.3 | 指标自动比对接线（复用 Phase 35 引擎 + product_match advisory） | `4841cf5` |
| 39.4 | 前端：问询函真实生成 / 寻源自动比对 / 递交留痕 | `932fb4b` |

## 2. 递交/封装/开标物流（39.1）

### 2.1 模型 `submission_logistics`

- `record_type ∈ {package, upload_receipt, final_submit, opening}`（库层 CheckConstraint）。
- `status ∈ {planned, done, cancelled}`；`planned → done` 后不可回退、不可取消。
- 复用 Phase 38：`milestone_id` 可选关联计划节点（**计划**在里程碑，**实际发生**在物流记录）。
- 留痕字段：`occurred_at / carrier / tracking_no / receipt_no / receipt_channel /
  location / handler / note`；`handler` 为现场经办人（业务事实，允许人工填写），
  与 `confirmed_by`（服务端身份）严格区分。
- 索引：`(tenant_id, tender_id)`、`(tenant_id, milestone_id)`。

### 2.2 证据与序列校验（fail closed）

| 类型 | 确认前必须满足 |
| --- | --- |
| `package` | 承运方 / 物流单号 / 经办人 三者至少其一 |
| `upload_receipt` | `receipt_no` 必填（渠道默认 electronic） |
| `final_submit` | `receipt_no` 或渠道为 onsite/courier |
| `opening` | 需先有 `final_submit`（done） |

序列：`final_submit` 确认前需有 `package` 或 `upload_receipt`（done）；`opening`
确认前需有 `final_submit`（done）。缺失 → 409 且明确指出缺哪一步。

## 3. 问询函（39.2）

### 3.1 模型 `inquiry_letters`（canonical，与 legacy `inquiries` 并存）

- legacy `inquiries`：V0.1 单体域（挂 legacy projects、无路由/AI）——**保持只读兼容，不双写**。
- canonical：挂 `tenders`，承载 `DRAFT → SENT → REPLIED → CLOSED`（`DRAFT → CANCELLED`、
  `SENT → CLOSED`）可跟踪生命周期。
- 库层 CheckConstraint：状态枚举、发函渠道枚举、**SENT 必须有正文**。

### 3.2 AI 起草（advisory，绝不自动发函）

- 能力路由新增 `inquiry_draft`（`packages/config/routing.json`）。
- 调用链：`get_service().generate_with_fallback("inquiry_draft", …)` → 平台 AI 优先 →
  legacy LLM → 均不可用则**规则化草稿**。
- 归因诚实：响应返回 `ai_engine`（`llm` / `simulated`）与 `ai_note`（降级原因）；
  人工改写后清除 AI 归因（`ai_note = 人工编辑`）。
- 红线验证：AI 起草后 `status` 仍为 `DRAFT`、`sent_by/sent_at` 为空（测试断言）。
- 发函：`sent_by/sent_at` 服务端派生；请求体伪造 `sent_by` 被忽略（测试实测 hacker → admin）。

## 4. 指标自动比对（39.3）

- **唯一比较权威**：复用 Phase 35 `selection_service.evaluate_match`（不复制第二份逻辑）。
- **显式关联，不猜**：仅 `canonical_product_specs.requirement_id ==
  selection_requirements.tender_requirement_id`；未关联 → `linked=false` +
  `deviation="未建立 requirement↔spec 显式关联"`。
- 输出：`COMPLIANT` / `UNKNOWN`（引擎对"不满足"保持保守，严重性交人工）+ deviation +
  建议动作；`advisory_only=true`。
- **不写正式结论**：不写 `product_requirement_matches`（测试断言 0 行）；正式匹配仍须
  `upsert_match` + Human Match Review。
- AI advisory：能力路由 `product_match`（已存在配置）→ `engine/note` 如实标注；
  不编造参数、不改状态；AI 调用落审计 `product_match/ai_assist`（成本可追溯）。
- 便利入口：`POST /api/matches/evaluate` 支持传 `tender_id` 自动定位该招标**最新选型版本**
  （`resolve_version_for_tender`；无工作区/版本 → 404，不猜）。

## 5. 权限（RBAC）

| 权限点 | 语义 |
| --- | --- |
| `logistics.read` / `logistics.write` | 查看留痕 / 登记与确认（确认人服务端身份） |
| `inquiry.read` / `inquiry.write` | 查看 / 起草、发函、回函、关闭 |
| `selection.read`（复用） | 指标比对与 AI 建议（advisory 只读） |

四点新增均并入 `BIZ_ADMIN_PERMISSIONS`（非系统独占）。

## 6. HTTP 面

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| POST/GET | `/api/logistics/records` | logistics.write / read |
| GET | `/api/logistics/progress?tender_id=` | logistics.read |
| POST | `/api/logistics/records/{id}/confirm`、`/cancel` | logistics.write |
| POST/GET | `/api/inquiry-letters` | inquiry.write / read |
| GET | `/api/inquiry-letters/summary` | inquiry.read |
| PATCH | `/api/inquiry-letters/{id}` | inquiry.write（拒 status/sent_by/reply_body → 400） |
| POST | `/api/inquiry-letters/{id}/draft`、`/send`、`/reply`、`/close`、`/cancel` | inquiry.write |
| POST | `/api/matches/evaluate`、`/ai-assist` | selection.read |

安全口径统一：`require_legacy_tenant`（X-Tenant-ID 优先、body tenant_id 仅选择项）→
`resolve_principal` → `has_permission`；跨租户 **404**、权限 403、生命周期 409、参数 400；
写操作全部 `record_audit`。

## 7. 前端

| 页面 | 变更 |
| --- | --- |
| `InquiryCenter`（/inquiries） | 重写为 canonical 问询函：新建草稿 → AI 起草（engine 如实标注）→ 确认发函 → 登记回函 → 关闭/取消；legacy 疑问只读区保留 |
| `SourcingCenter`（/sourcing） | 新增「指标自动比对」面板：选招标 → 服务端比对当前选型版本 → 符合/待判定/偏离 + 建议动作 |
| `TimelineWorkspace`（/timeline） | 新增「递交留痕」区块：四类登记 + 四步进度徽标 + 确认/取消 |

TD-13：新增 `iq-*` / `lg-*` / `mt-*` 语义类全部落 `styles.css`，零内联样式；
`InquiryCenter` 前缀由 `inq-` 调整为 `iq-` 并同步 `design-system.test.js` 清单
（`allowInline` 1 → 0）。

## 8. 门禁证据

- 后端聚焦：`test_phase39_logistics.py` **35**、`test_phase39_inquiry.py` **33**、
  `test_phase39_match.py` **15** → 合计 **83 passed / 0 failed（exitstatus=0）**。
- 迁移：`EXPECTED_HEAD_TABLES` 127 → 128 → **129**；140002/140003 双向对称、legacy 幂等、零漂移。
- 前端：`tsc --noEmit` 0 错；`vitest run` **304 passed**（新增 `procurement.test.ts` 10 例）；
  `vite build` 成功。
- 开发库：`alembic upgrade head` → `140003`，两表实证存在。
- 后端全量回归与 CI 逐 job 结论见收口提交说明。

## 9. 已知边界（诚实标注）

- 未对接真实电子招标平台 API（spec Non-goals）：上传回执为**人工登记**，不做平台回执拉取。
- 不做 CA 硬件驱动（spec Non-goals）：`ca_ukey` 仅作为里程碑随行信息与物流备注字段。
- 指标比对仅在存在显式 `requirement_id` 关联时给出结论；无关联时明确要求先建立关联，
  不做名称模糊匹配（NO guessed mapping）。
- `product_match` / `inquiry_draft` 在无可用模型凭据时返回 `simulated` 规则化结果并标注，
  不冒充模型输出。
