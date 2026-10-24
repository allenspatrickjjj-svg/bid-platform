# Phase 40 — 横切治理收口（实施记录）

> 权威 spec：`docs/phase-31-v1.2-product-gap-discovery.md` §Phase 40（P1）
> Goal：补齐横切层——业务写全量审计、关键动作权限点+身份绑定、结果双轨统一。
> Acceptance：关键动作 100% 留痕 + 权限控制 + 身份绑定；结果统计单一口径。
> Non-goals：不改 RBAC 模型本身（只补 assert + 权限点）。

## 1. 盘点方法与基线（只读，可复算）

用 AST 扫描 `backend/routers/*.py` 的 POST/PUT/PATCH/DELETE 端点，统计三类信号：
是否触达 `record_audit`、是否做权限断言、是否从请求体读取身份字段。

| 指标 | 收口前 | 收口后 |
| --- | --- | --- |
| 写端点数 | 219 | 219 |
| 无审计（NO_AUDIT） | **148** | **135** |
| 无权限断言（NO_PERM） | 54 | 52 |
| `crud.py` 模块审计覆盖 | 0 / 8 | **8 / 8** |
| `v11.py` 模块审计覆盖 | 0 / 5 | **5 / 5** |

> 说明：`NO_PERM` 数量下降有限是**有意**的——大量写端点由 `require_write` /
> `require_legacy_tenant` 统一保护，本 Phase 只对 spec 点名的「关键动作」补独立权限点，
> 不为所有端点虚构权限点（避免权限爆炸与授权空转）。

## 2. 关键动作：决策 / 提交 / 结果（v11）

| 端点 | 权限点 | 身份来源 | 审计 |
| --- | --- | --- | --- |
| `POST /api/v11/projects/{id}/decision` | `bid.decision` | 会话（`decided_by`） | `decide` |
| `POST /api/v11/projects/{id}/submit` | `bid.submit` | 会话（`submitted_by`） | `submit` |
| `POST /api/v11/projects/{id}/result` | `bid.result` | 会话（`recorded_by`） | `result` |
| `POST /api/v11/projects/{id}/artifacts` | `bid.submit` | 会话（`created_by`） | `create` |
| `POST /api/v11/projects/{id}/quote-snapshots` | `bid.submit` | 会话 | `create` |

- 请求体中的 `decided_by` / `submitted_by` / `recorded_by` / `created_by` **一律被忽略**
  且不再必填（测试以伪造值 `冒名者` 实证被覆盖为会话身份 `admin`）。
- 权限断言为「Identity Bridge 主体 + `has_permission`」双条件，任一缺失 → **403**。
- 新增权限点 `bid.decision` / `bid.submit` / `bid.result` 已并入 `BIZ_ADMIN_PERMISSIONS`。

## 3. 关键动作：寻源 / 问询（legacy CRUD）

`/api/crud/{entity}`（create/patch/delete）+ 三个项目级写端点：

- **问询函收敛**：`entity=inquiry` 的 create/patch/delete → **409
  `LEGACY_INQUIRY_WRITE_DISABLED`**，detail 指引 `/api/inquiry-letters`
  （Phase 39 canonical 域；legacy 数据保持只读，不双写）。
- **寻源写权限**：`entity∈{product, spec}` 写需 `sourcing.write`（新增权限点，
  并入 BIZ_ADMIN）；跨租户/无主体 → 403。
- **全实体审计**：8 个写端点全部 `record_audit`（`legacy_<entity>`，含操作人与变更字段），
  包括 `PUT /projects/{id}/cost`、`PUT /projects/{id}/result`、
  `POST /projects/{id}/products/import`、`POST /biddoc/apply`、
  `POST /projects/{id}/tasks/batch`。
- `PUT /projects/{id}/result`（legacy 中标结果写）额外需 `bid.result` 权限；
  保留兼容能力，但**不计入单一口径统计**（见 §4）。

## 4. 结果统计单一口径

新增唯一实现 `result_metrics.compute(db, tenant_id)`（任何统计必须走它）：

1. **canonical 优先**：租户存在 canonical `SubmissionEvidence` 结果时只统计 canonical；
   未建显式桥的 legacy `BidResult` **不并入**，仅以 `unmapped_legacy_count` 披露规模。
2. **legacy 兼容兜底**：租户完全没有 canonical 结果时统计 legacy，并以
   `source=legacy_compat` 显式标注（demo/历史租户可读，但口径可见）。
3. **显式桥投影**：legacy 行若有 `bid_result → submission_evidence` 显式桥，
   由 `canonical_view.result_view` 归入 canonical，不重复计数。
4. **取值归一化**：`won/中标` → won，`lost/未中标` → lost，其余 → other（不猜）。

`/api/stats` 改造：

- `win_rate` / `won_amount` / `won_count` / `lost_count` / `top_units` / `lost_reasons`
  全部来自 `result_metrics`；
- 新增 `result_source`（canonical / legacy_compat / empty）、
  `result_mapped_legacy_count`、`result_unmapped_legacy_count`、`other_result_count`；
- `trend` 保留但标注 `trend_basis = project_deadline`——它是**投标活跃度**口径，
  与结果口径分离，避免再次混用。

`canonical_view.result_view` 同步补齐 `award_amount / procuring_unit / agency_unit /
reference / recorded_by`（加法字段，不改变既有键），使统计无需回查 legacy 表。

## 5. llm.py 弃用收口

- 模块头显式 `DEPRECATED` 标记 + `DEPRECATION_NOTE`（指向
  `ai.service.get_service().generate_with_fallback`）。
- 静态守卫测试锁定允许清单（新增未获准引用即失败）：
  `routers/ai.py`（配置页）、`routers/biddoc.py`（解析回退）、`ai/service.py`（回退实现）、
  `main.py`（装配）、`agent_console.py`、`proposal_outline_builder.py`、
  `inquiry_service.py`、`match_service.py`（均为 `legacy_chat_json` 第二优先回退）。

## 6. 测试

`tests/test_phase40_governance.py`（17 例）：

- v11：403 权限、身份覆盖（伪造 → 会话）、`decide/submit/result` 审计落库；
- legacy CRUD：inquiry 三方法 409 + 指引、product 无权限 403、有权限 200 且审计；
- 结果口径：canonical 优先、未建桥 legacy 不并入、legacy_compat 兜底、空态、
  租户隔离、取值归一化、`/api/stats` 响应暴露 `result_source`；
- llm 弃用：标记存在 + 允许清单守卫。

需同步的既有套件（契约变更，非放宽）：`test_result_chain_r2.py` /
`test_result_canonical_chain.py` 的成员 helper 升级为「TenantUser + Role + 权限 +
Membership + LegacyUserMembership 桥」；`test_phase32_canonical.py` 的写切面 actor
补授 `sourcing.write`（保持「闸在改动前拦截」原语义）。

## 7. 未覆盖面（诚实披露，后续 backlog）

仍有 **135** 个写端点未接 `record_audit`，集中在：

| 模块 | 未审计写端点 | 性质 |
| --- | --- | --- |
| `proposal_generation.py` | 13 | 方案生成编排（有自己的 job/状态留痕） |
| `scorestrategy.py` | 13 | legacy 评分/策略写 |
| `workspace.py` | 10 | legacy 工作区写 |
| `bidops.py` / `tenant.py` | 9 / 9 | 运营与租户治理 |
| `external_agent_collaboration.py` / `external_dispatch.py` | 8 / 8 | 外部 Agent 协同 |
| `governance.py` | 8 | 治理（另有 governance 审计通道） |
| `auth.py` / `ai.py` / `workflow.py` 等 | 7 / 6 / 5 | 会话、AI 配置、工作流 |

这些端点**不属** spec 点名的「decision/submit/result/sourcing/inquiry」关键动作，
且部分已有各自的事件表（如 AI 任务、派发尝试、治理审计）。后续建议以
「每模块独立审计切片」推进（Phase 40.x / 下一 wave），不在本 Phase 内一次性大改，
避免与业务面稳定性冲突。

## 8. 门禁证据

- 聚焦：`test_phase40_governance.py` **17 passed**；
  结果链两套件 **64 passed**；`test_phase32_canonical.py` + 治理 **全绿**；
  `test_phase33_cutover.py` 全绿。
- 后端全量（CI runner 权威）：**2740 passed**（Full regression 430s + Strict test 426s）；
  本地全量同版本代码 2740 collected 全绿（仅 1 次环境性 sandbox 拦截临时文件写入，
  非用例失败，已在 CI 复现为通过）。
- CI FULL 门禁：run **40067734604** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40067734623** success。

### 8.1 过程中被 CI 拦下的两个真实缺陷（已修）

1. **browser-e2e 2 例**（`pricing.spec.ts:58` / `sourcing-closed-loop.spec.ts:38`）：
   新增 `sourcing.write` 权限先行，把「canonical 靶 → 409 LEGACY_PROJECT_CANONICAL」
   盖成 403。修正为统一顺序 **409 路由可用性 → 404 归属/存在性 → 403 权限**，
   并新增顺序锁定测试。
2. **test job 超时**：`timeout-minutes: 15` 与「两轮全量回归 ≈14.3m + 安装」贴边，
   导致 2740 例全绿后 job 仍被 cancel（两轮复现）。按证据有界上调至 **30**，
   并加静态守卫（断言 ≥30 且不得删除任一 pytest 步骤）。
- 前端未改动（仅 `/api/stats` 为加法字段，既有 `win_rate/trend/top_units/brands/
  lost_reasons` 键全部保留）：`tsc` 0 错、`vitest` 304 passed、`vite build` 成功。
