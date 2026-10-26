# Phase 53 — D-02 内置官方模板包 · 前端入口

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-02**「内置官方模板包」
> 已授权范围中明确列出的未落地项 **前端入口**。后端（目录/详情/采纳三端点 +
> 内容红线 lint + 采纳幂等与租户副本隔离）已在 **Phase 50** 交付
> （见 `docs/phase-50-d02-builtin-template-pack.md`）。本期只做前端接入，
> **不做**「按模板 AI 扩写正文」（该能力需先建"生成内容不得虚构"校验链，属独立项）。

## 1. 交付内容

把 `/templates`（`TemplatesCenter.tsx`，导航「企业模板/知识库」）从**硬编码假数据**
改为接入 Phase 50 的真实内置模板包：

| 交互 | 端点 | 行为 |
| --- | --- | --- |
| 目录 | `GET /api/solution-templates/builtin` | 卡片展示 code/名称/类型/摘要/章节数，标注「平台预置」 |
| 详情 | `GET /api/solution-templates/builtin/{code}` | Modal 展示每章「子节骨架 + 写作指引」 |
| 采纳 | `POST /api/solution-templates/builtin/{code}/adopt` | 在本租户复制骨架副本；按钮转「已采纳 · 待评审」 |

- API 封装：`api.js` 新增 `listBuiltinTemplates / getBuiltinTemplate /
  adoptBuiltinTemplate`；编译期契约见 `api.d.ts`
  （`BuiltinTemplateSummary / BuiltinChapter / BuiltinTemplateDetail /
  BuiltinAdoptResult`）。
- 加载/错误走统一 `LoadingBlock` + `notify`，无数据走 `EmptyBlock`。

## 2. 不虚构 / 不制造假权威（硬约束在 UI 同样成立）

1. **移除全部硬编码假模板**：旧页面写死的「技术方案（政务云）· 某省政务云项目 ·
   2025 中标」「报价测算表」等含虚构项目名/事实的 8 条 mock 与无功能的
   「预览 / 套用重写」按钮全部删除。所有展示内容来自后端内置包（其正文已被
   Phase 50 的红线 lint 拦截分值/金额/具体工期/客户信息）。
2. **显著提示事实口径**：页头与详情明确「不含具体招标事实/评分条款/客户信息，
   分值、金额、工期与客户信息以招标文件、澄清结果与合同为准」。
3. **采纳不冒充已评审**：副本状态由后端写 `PENDING`，UI 按钮态显示
   「已采纳 · 待评审」，文案明示「需经质量评审/项目确认后再用」。
4. **平台预置 · 只读**：详情标注「采纳仅复制骨架，不改变内置模板，后续可在本租户内
   自由修改/派生，互不影响」。

## 3. 采纳幂等的前端呈现

后端同租户同 `template_code` 重复采纳返回既有行且 `adopted=false`（不重复插入、
不重复记审计）。前端：

- 首次采纳 `adopted=true` → toast「已采纳为本租户模板副本（状态 PENDING…）」；
- 重复采纳 `adopted=false` → toast「本租户此前已采纳过该模板（幂等，未重复创建）」；
- 两种结果按钮都进入「已采纳 · 待评审」态（副本确实存在），但措辞区分，
  不把"已存在"误报成"新建成功"。

## 4. 样式收敛

`templates` 页本就在 `tests/design-system.test.js` 的 CONVERGED 清单
（前缀 `tp-`，零内联）。本次重写保持**零内联 style**，新增视觉全部走
`styles.css` 的 `tp-*` 语义类（`tp-notice / tp-summary / tp-busy /
tp-detail-head / tp-chapters / tp-chapter / tp-ch-title / tp-sections /
tp-sec / tp-guide`），复用既有 `tp-actions / tp-btn-sm / tp-sm`。
门禁自动校验「内联清零 + 引用类均已定义」。

## 5. 未做（诚实边界）

1. **不按模板 AI 扩写正文**：D-02 已注明该能力需先有"生成内容不得虚构"校验链，
   本期不提供「一键生成正文」。
2. **不做副本管理 UI**：采纳后的租户副本编辑/派生/评审在知识资产相关页面演进，
   本页只负责"发现内置模板 → 看结构 → 采纳"。
3. **后端零改动**：三端点与数据均为 Phase 50 既有实现，本期无后端提交。

## 6. 门禁

- 新增 `frontend/tests/phase53-builtin-templates.test.tsx`（6 例）：只接三端点、
  平台预置/PENDING 语义、幂等区分、详情渲染服务端章节、内联清零、SSR 加载态。
- 更新 `tests/static-pages.test.tsx`：旧用例断言的是硬编码假数据（8 条 mock +
  「套用重写」），改为「标题恒在 + SSR 走加载态」契约（与其它真实数据页一致）。
- `tsc --noEmit` = 0；前端全量单测 **320 passed**；`vite build` exit 0。
- 无 browser-e2e 触达 `/templates`（已全量检索 spec 确认）。
- CI（push `408594a`）：CI run **40264949128** `success`，**六 job 全 success**
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**，
  无跳过）；docker-build run **40264949193** success。
