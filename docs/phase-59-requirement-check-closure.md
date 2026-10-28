# Phase 59 — 废标/否决自查项「人工核对闭环」（状态持久化）

> 承接 Phase 58（`docs/phase-58-abolishment-self-check.md`）：废标/否决条款已在
> 「招标作战中心」（/tenders）`TenderCenter` 独立成红色中文自查区块，但当时是
> **只读清单**——无法记录某条是否已核对、由谁核对、是否满足。投标前逐条核对的
> 结果无处沉淀，清单"看得懂"却"用不起来"。
> Phase 59 让该清单真正可用于投标前核对：每条可人工设置 **满足 / 不满足 / 未核**，
> 记录核对人与核对时间，区块给出未决计数与红色提醒。
> **核对状态只能人工设置；平台绝不据此自动判定废标或否决投标。**

## 1. 背景与断点

- Phase 56：废标条款经一键分发落为 `requirements` 行（`category='disqualification'`、
  `requirement_type='must'`、`source_ref='招标文件解析自动填充（废标/否决条款自查）'`）。
- Phase 58：前端把这类行从通用「招标要求」表拆出，独立红色区块只读展示。
- 断点：`Requirement` 模型无任何核对状态字段，团队无法回答"这 N 条废标点我们
  到底逐条核对完没有、哪条不满足、谁核的"。本期补齐这一最小可核对闭环。

## 2. 范围

| 维度 | Phase 59 |
| --- | --- |
| 数据库 schema | `requirements` 新增 3 列：`check_status`（默认 `unchecked`，兼容既有行）、`checked_by`（可空）、`checked_at`（可空）；Alembic 迁移 `142001`（幂等 inspect + SQLite batch，up/downgrade 对称） |
| 后端服务 | `tender.set_requirement_check(...)`：行锁 `with_for_update` + 租户/招标守卫 fail-closed，**仅 `disqualification` 可改**，服务端派生核对人与时间 |
| 后端端点 | `PATCH /api/tenders/{tender_id}/requirements/{requirement_id}/check`，body `{tenant_id, check_status}`；canonical 授权链（成员 404 / 身份 403 / `tender.write` 403）+ 全量审计 |
| 前端 | `TenderCenter` 自查区块行内三态核对按钮 + 进度计数 + 未决/不满足红色提醒 + 核对人/时间；`api.js`/`api.d.ts` 新增 PATCH 封装 |
| 写/判定 | 仅人工改自查状态；**解析/simulated/doc_autofill 路径一律不写状态**；不自动判定废标、不改任何招标/投标状态 |

## 3. 数据模型与迁移

`backend/models.py` `Requirement` 新增：

```python
check_status = Column(String, default="unchecked", nullable=False, server_default="unchecked")
checked_by = Column(String, nullable=True)   # 服务端由身份主体派生，禁客户端传入
checked_at = Column(String, nullable=True)   # 服务端生成 'YYYY-MM-DD HH:MM'
```

- 三态枚举：`unchecked`（未核）/ `satisfied`（满足）/ `unsatisfied`（不满足）。
- `server_default='unchecked'` 保证：① 既有行迁移后全部为未核；② 解析/simulated/
  doc_autofill 新增的废标行天然不写状态（这些路径不触碰新列）。
- 迁移 `backend/alembic/versions/142001_requirement_check_status.py`：
  - `down_revision='141001'`（上一 head）；
  - 先 `inspect` 列集合，列/表已存在或缺失则跳过（幂等）；
  - SQLite 用 `batch_alter_table` 加列；`downgrade` 对称删三列。
  - 已在干净临时 SQLite 验证 baseline→142001（三列就位、版本号正确）、
    downgrade -1（三列移除、回 141001）、再 upgrade（恢复）。

## 4. 服务层契约（`backend/tender.py`）

`set_requirement_check(db, tenant_id, tender_id, requirement_id, check_status, *, checked_by)`：

1. `_assert_tender_tenant`：招标不属于该租户 → `CrossTenantError`（路由映射 404）。
2. 校验 `check_status ∈ {unchecked,satisfied,unsatisfied}`，否则 `TenderError`（400）。
3. 按 `(id, tenant_id, tender_id)` 三键 **`with_for_update()` 行锁**定位；
   不存在 → `RequirementNotFoundError`（404，不暴露存在性）。
4. **仅 `category=='disqualification'` 可核对**；普通 qualification/technical/
   business/price 要求 → `TenderError("仅废标/否决条款自查项可设置核对状态")`（400），
   不借本通道改普通要求。
5. 写状态：
   - `unchecked`：清空 `checked_by/checked_at`；
   - `satisfied/unsatisfied`：`checked_by` 取服务端传入的身份主体显示名（空则 None），
     `checked_at` 用服务端当前时间（**忽略任何客户端传入的核对人/时间**）。
6. `commit + refresh` 返回；`serialize` 自动带回新列（只序列化列字段）。

## 5. 端点与授权（`backend/routers/bidops.py`）

`PATCH /api/tenders/{tender_id}/requirements/{requirement_id}/check`

- 复用与 scorestrategy 一致的 **canonical 授权链**（本文件新增本地 `_authorize`）：
  `resolve_tenant_for_user`（非成员 → 404）→ `resolve_principal`（未绑定身份 → 403）
  → `rbac.has_permission(..., 'tender.write')`（缺权 → 403）。
- 核对人 `checked_by = principal.name or principal.username`（**服务端派生**）。
- 成功后写审计：`entity_type='tender_requirement'`、`action='check'`、
  `detail='tender={id} check_status={status}'`，主体经身份桥 `principal_of`。
- 错误经既有 `_err` 映射：HTTPException 穿透；NotFound/CrossTenant → 404；
  TenderError → 400。

前端封装（`api.js`，`X-Tenant-ID` 由 `request()` 全局注入）：

```js
setTenderRequirementCheck: (tenderId, requirementId, checkStatus) =>
  request(`/api/tenders/${tenderId}/requirements/${requirementId}/check`, {
    method: 'PATCH',
    body: JSON.stringify({ tenant_id: defaultTenant(), check_status: checkStatus }),
  })
```

请求体**只含 `tenant_id` 与 `check_status`**，不发送 `checked_by/checked_at`。

## 6. 前端交互（`frontend/src/pages/TenderCenter.tsx`）

- `TenderRequirement` 接口补 `check_status/checked_by/checked_at`（均可空）。
- 自查区块（仍仅 `abolishItems.length>0` 渲染）在每条下新增行内控件：
  - 三个按钮「满足 / 不满足 / 置为未核」（`tc-check-btn`，`aria-pressed` 标识当前态，
    零内联），点击调 `setAbolishCheck`；同值不重复提交；保存中禁用。
  - 当前态以彩色 Tag 展示（满足=green / 不满足=red / 未核=gray，中文标签）。
  - 已核对显示 `核对：{核对人} · {时间}`（服务端返回血缘）。
- 区块顶部：
  - 进度行「核对进度：满足 X · 不满足 Y · 未核 Z（共 N 条）」；
  - `Z>0` 时红色提醒「还有 Z 条……尚未核对，请在投标前逐条核对完毕」；
  - `Y>0` 时加粗红色提醒「有 Y 条核对为『不满足』，存在废标/否决风险，请重点处置
    （系统仅提示，不自动判定废标）」。
- 状态归一化 `normCheck`：`null/缺省/未知值` 一律回落 `unchecked`。
- 全部新样式以 `tc-` 前缀入 `styles.css`（`tc-abol-progress/pending/risk/who/
  controls/ctl-label` 与 `tc-check-btn`），页面零内联，design-system `tc-` 守卫继续兜底。

## 7. 治理红线

- **状态只能人工设置**：解析器、`_simulate_analysis`、`doc_autofill._run_abolishments`
  落库路径均不写三列；新行靠 `server_default` 恒为未核。
- **不自动判定废标**：`unsatisfied` 仅记录人工核对结论与提醒，不触发任何否决/状态流转。
- **仅自查项可核对**：普通要求 PATCH 核对 → 400，防止写面扩大。
- **服务端身份/时间**：核对人来自身份桥 TenantUser，时间服务端生成，客户端不可伪造。
- **租户严格隔离**：行锁 + 三键定位 + canonical 授权链，跨租户/他招标 → 404，缺权 → 403。
- **全量审计**：每次核对写 `tender_requirement/check` 审计。

## 8. 测试门禁

- 新增后端测试 `backend/tests/test_phase59_requirement_check.py`（12 例）：
  默认未核与 GET 回显；满足落核对人/时间；不满足不触发任何否决；重置未核清空人/时间；
  客户端伪造 checked_by/checked_at 被忽略；普通要求核对 → 400；非法状态 → 400；
  缺 `tender.write` → 403；要求不存在 → 404；跨租户招标 → 404；他招标要求 → 404；
  解析分发落库行恒未核。
- 新增前端契约测试 `frontend/tests/phase59-requirement-check.test.tsx`（8 例，
  **.tsx 不 import `node:*`**）：API PATCH 封装、接口字段、handler、三态按钮、
  进度/红色提醒/不自动判定文案、核对人时间血缘、状态归一化、零内联。
- 迁移在干净 SQLite 验证 up/downgrade/再 up。
- 回归：phase56 / phase55(doc_autofill) / bidops 无回归；全量后端 pytest 与全量
  vitest（串行）以本地与 CI 真实 runner 为准；tsc=0、vite build 通过；
  E2E `tests-e2e/tenders.spec.ts` 覆盖真实链接（行级定位、CONCURRENCY=4）。

## 9. 不做边界

- 不做核对人指派、@提醒、核对截止时间/通知。
- 不做按核对状态筛选/导出或在列表页汇总。
- 不做普通要求（qualification/technical/business/price）的可核对化。
- 不做核对意见/附件/复核流；不自动判定废标、不触发任何投标状态流转。
- 不增强解析器（章节结构、资格/技术/商务要求自动解析仍属后续未授权候选）。
