# Phase 50 — D-02 内置官方模板包

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-02**（用户裁决「内置官方模板包」，
> 由工程侧起草模板正文，标注平台预置，可被客户覆盖/派生；**不得虚构**具体招标事实、
> 评分条款或客户信息）。

## 1. 交付内容

| 模板 | 章节数 | 定位 |
| --- | --- | --- |
| `tech-solution-standard` 技术方案（标准结构） | 8 | 需求理解 → 技术方案 → 架构 → 实施 → 质量安全 → 运维 → 培训 → 附录 |
| `commercial-solution-standard` 商务方案（标准结构） | 6 | 资格资质 → 商务响应 → 履约业绩 → 项目团队 → 风险合规 → 服务承诺 |
| `ops-service-standard` 服务与运维方案（标准结构） | 5 | 服务范围 → 服务体系 → 响应升级 → 工具备件 → 持续改进 |

每章含 `title` / `sections`（子节骨架）/ `guide`（写作指引）。

### 发布形态（为什么不写库）

内置包以**仓库内只读数据**存在（`backend/builtin_templates.py`），
不建表、不建租户、不做种子数据：

- 复用既有 `solution_templates` 表（`chapter_structure` 存 JSON）→ **零迁移**；
- 采纳（adopt）时才在目标租户下生成副本，客户随后可自由修改/派生，
  与内置包互不影响（内置包升级不会覆盖客户改动）。

## 2. 内容红线（写成硬断言，不靠自觉）

`tests/test_phase50_builtin_templates.py::TestBuiltinPackContent` 用正则拦截四类虚构：

| 拦截项 | 正则 | 理由 |
| --- | --- | --- |
| 分值表述 | `\d+\s*分` | 不得虚构评分条款 |
| 金额 | `[¥￥]\s*\d`、`\d+\s*万元` | 不得虚构报价/预算事实 |
| 具体工期/时限 | `\d+\s*(日历天|工作日|小时|个月)` | 不得把未确认的承诺写成既定事实 |
| 指引指向性 | 每章 `guide` 必须含「招标文件/招标编号/合同/核验/证据/证明材料/授权/澄清」之一 | 指引必须指向可核验依据 |

**实现过程中的一次自我修正**：初版有 **8 处**指引缺少指向性表述（如「实施计划与组织」
只写「不承诺数字」却没写以谁为准）。处置是**改内容**（补「以招标文件要求与内部确认结果
为准」「以合同约定为最终口径」「作为可核验证据」等），**不是放宽 lint**；
lint 词表只补充了「招标编号 / 证明材料 / 澄清」这类同义指向，语义未削弱。

## 3. 采纳语义（避免制造假权威）

`POST /api/solution-templates/builtin/{code}/adopt`：

- **幂等**：同租户同 `template_code` 已存在 → 返回既有行，`adopted=false`，不重复插入；
- **不冒充已评审**：`human_approval_state` 写 `PENDING` —— 采纳是「拿到骨架」，
  不等于该模板已被质量评审或已被项目采用；
- **只记一次审计**：仅首次创建时写 `AuditLog(entity_type=solution_template, action=adopt)`，
  幂等重复调用不重复记账（否则审计会被无意义刷量）；
- **租户隔离**：不同租户各自持有副本，互不可见（测试用双租户断言）。

## 4. REST 面

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/solution-templates/builtin` | 目录（code/name/type/summary/chapter_count/source） |
| GET | `/api/solution-templates/builtin/{code}` | 单模板正文（含每章指引） |
| POST | `/api/solution-templates/builtin/{code}/adopt` | 采纳为租户副本（需登录 + 租户成员） |

三条均在 `main.py` 的 `PROTECTED` 列表下注册（统一 `require_password_current`）。

## 5. 未做（诚实边界）

1. ~~**无 UI**：只提供 API，前端接入属后续工作。~~ **已在 Phase 53 落地前端入口**
   （`/templates` 接目录/详情/采纳，见 `docs/phase-53-d02-builtin-template-ui.md`）。
2. **不按模板生成正文**：本期只交付「骨架 + 指引」文本资产，
   AI 按模板扩写属独立能力（且需先解决"生成内容不得虚构"的校验链）。
3. **不做模板质量评审**：`human_approval_state=PENDING` 明确表示未评审。

## 6. 门禁

- 新增 `tests/test_phase50_builtin_templates.py`（7 例）：红线正则 4 类、
  每章结构与指引质量、目录/详情/404、采纳幂等且仅首次审计、双租户副本隔离。
- 守卫：`COVERED_MODULES` 增 `solution_templates.py`（采纳是写端点，必须带审计）。
- 回归：`knowledge_products` / `phase47_wave_f_audit` / `phase42_audit_coverage` 全绿。
- 后端全量回归：**2836 例 collected，无失败**（27m07s；本地耗时随时间累积上升，
  CI runner 侧单轮仍 ~9-10 分钟，低于 30 分钟 job 上限）。
- CI（push `0a835c3`）：run **40202997904** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40202997897** success。
