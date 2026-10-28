# Phase 58 — 废标/否决条款「只读自查清单」消费区块（零迁移）

> 承接 Phase 56（`docs/phase-56-abolition-autofill.md`）：一键分发已能把废标/否决条款
> 落为 `requirements` 表中 `category='disqualification'` 的自查项，但唯一消费面
> 「招标作战中心」（/tenders）`TenderCenter` 把它们与普通招标要求平铺在同一张表，
> 直接渲染英文裸值 `disqualification`，无中文语义、无红色警示、无「仅自查」提示。
> Phase 58 把这类条款**分离为独立的红色中文自查区块**。
> **零 schema 变更、零写端点、零权限点、纯前端只读展示。**

## 1. 背景与断点

- Phase 56 落库契约：废标/否决条款写入既有 `requirements` 表，
  `category='disqualification'`、`requirement_type='must'`、
  `source_ref='招标文件解析自动填充（废标/否决条款自查）'`，仅作投标前人工自查清单。
- 断点（只读 discovery 实证）：
  - `GET /api/tenders/{id}/requirements`（`routers/bidops.py` → `tender.list_requirements`）
    **不按 category 过滤**，废标项与普通技术/商务/资格/价格要求一并返回。
  - `TenderCenter.tsx` 通用「招标要求」表 `.map` 全量 requirements，
    类别列 `<Tag tone="blue">{r.category}</Tag>` 直接渲染英文裸值 `disqualification`，
    用户在工作位无法区分「这是会导致废标的硬约束」与「普通评分/技术要求」。
  - UI 新增要求表单的 category 下拉只有 `technical/business/qualification/price`，
    即废标项**只能由解析自动落库**，无手工入口——更需要在展示面给足语义与血缘。
- Phase 58 只改**消费展示**：让已落库的废标自查项在正确工作位「看得懂、分得清、
  知道是自查而非系统判定」。不引入任何写路径。

## 2. 范围：零迁移只读

| 维度 | Phase 58 |
| --- | --- |
| 数据库 schema | 不变（`requirements` 表零改动，无 Alembic 迁移） |
| 后端端点 / 服务 | 不变（继续复用只读 `GET .../requirements`，全字段序列化已含 `source_ref`） |
| 权限点 | 不变（纯只读，沿用招标读取权限） |
| 前端 | `TenderCenter.tsx` 拆分展示 + `styles.css` 新增 `tc-*` 语义类 |
| 写/判定 | **无**：不新增可核对状态、不自动判定废标、不改变任何招标/投标状态 |

明确**不做**（用户已拍板推迟，需再次授权）：可核对自查状态存储
（满足/不满足/未核 + 核对人/时间），那需要新表或加列 + Alembic 迁移 + PATCH 写端点
+ `tender.write` RBAC + 审计，属下一阶段。

## 3. 前端实现契约

文件：`frontend/src/pages/TenderCenter.tsx`

1. 从 `detail.requirements` 派生两个集合：
   - `abolishItems = requirements.filter(r => r.category === 'disqualification')`
   - `normalRequirements = requirements.filter(r => r.category !== 'disqualification')`
2. **独立红色区块**（仅当 `abolishItems.length > 0` 渲染）：
   - 标题 `⚠️ 废标/否决条款自查（N）`，Panel 挂 `tc-abol-panel`（红色描边）。
   - 固定声明：「以下条款来自招标文件解析……本清单仅用于自查提醒，
     **不会自动判定废标或否决投标**……」（`tc-abol-note`）。
   - 每条展示：`⚠️ 条款名`、强制标记（`must`→红色「强制条款」）、`content`、
     以及 `source_ref` 解析血缘（`来源：招标文件解析自动填充（废标/否决条款自查）`）。
3. **通用「招标要求」表排除废标项**：计数与遍历都改为 `normalRequirements`，
   废标条款名不出现在通用表；类别/类型列中文化（`CATEGORY_LABEL` /
   `REQ_TYPE_LABEL`），不再裸渲染英文 `category`。
4. `TenderRequirement` 类型补 `source_ref?: string | null`（后端序列化本就返回）。
5. 零内联样式：全部新样式以 `tc-` 前缀入 `styles.css`（TenderCenter 已是
   design-system 收敛页，守卫要求内联清零且每个 `tc-*` 类都有定义）。

## 4. 治理红线（与 Phase 56 / D-03 一致）

- **只展示、不判定**：区块文案显式声明仅为投标前自查提醒，平台不据此自动判定废标/否决。
- **血缘诚实**：每条标明来自招标文件解析（`source_ref`）；解析结果是待核对输入，不是结论。
- **租户隔离不变**：数据仍来自带 `_assert_tender_tenant` 守卫的只读端点，前端零新请求。
- **不开放手工造废标项**：新增要求表单 category 仍不含 `disqualification`，
  该语义类别只由 Phase 56 解析链产生，避免人工误标。

## 5. 边界：方案编制上下文不在本期改动

`ProposalGenerationWorkbench.jsx` 的「招标要求与评分项（只读上下文）」也渲染
`context.requirements`（来自独立的 proposal_generation 聚合上下文）。废标硬约束
作为投标限制被方案编写者看到在语义上是合理的（方案需规避废标点），不属于
「普通要求表英文裸值」这一展示断点。本期零迁移只读范围**聚焦 TenderCenter**，
未改动方案上下文；如后续要在该处也做红色区分/中文化，另行评估。

## 6. 测试门禁

- 新增前端契约测试 `frontend/tests/phase58-tender-abolishment.test.tsx`（6 例）：
  子集拆分与通用表只渲染普通项、独立红色区块标题/计数/不自动判定声明、
  条款名/强制标记/source_ref 血缘、类别类型中文化（不再裸渲染英文）、
  新增表单不含 disqualification、`tc-*` 样式齐备且页面零内联。
- `design-system.test.js` 既有 TenderCenter `tc-` 收敛守卫继续通过。
- E2E `tests-e2e/tenders.spec.ts` 新增第三个用例：真实 UI 建招标 → 经 API 种入
  一条废标项 + 一条普通技术要求 → 展开详情断言红色自查区块（计数 1、强制条款、
  不自动判定声明、解析血缘）与通用表（计数 1、不含废标项）。
- 本地门禁：tsc=0、全量 vitest 串行 339 passed、vite build exit 0；
  CI 以真实 runner（browser-e2e job）为最终门禁。

## 7. 不做边界

- 不做可核对状态（满足/不满足/未核、核对人/时间）及其持久化/写端点/审计。
- 不做通用要求表以外页面（方案编制上下文等）的分类/配色改造。
- 不新增任何解析、写库、发函或状态流转逻辑。
