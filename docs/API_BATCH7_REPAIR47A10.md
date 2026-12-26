# REPAIR-47A-10 — 选型/方案/项目招标写接口与「父子对象绑定」专项

- 执行时间：2026-12-06
- 基线：HEAD `f41e77c`（未 stage / 未 commit / 未 push），Alembic `144032`
- 环境：dev PostgreSQL 16 `127.0.0.1:55445/bid`；HTTP 验证实例 `127.0.0.1:18097`（修复后重启加载新代码）
- 结论：**修复 3 组真实缺陷（含 1 组写入数据错位），拒绝 4 项"看起来像缺陷"的改动，1 项判定为他人未提交 WIP 导致的既有红灯**

---

## 1. 结论速览

| # | 事项 | 状态 | 关键证据 |
|---|---|---|---|
| 1 | 选型写接口缺参数返回 500 | **FIXED** | `_req_int`；`add_candidate`/`matches`/`confirm` 缺字段 → 400 且带字段名 |
| 1b | `enforcement` 非法值错误信息不可诊断 | **FIXED** | detail 现含 `['HARD','WARNING']` |
| 2 | 选型空版本可提交评审（疑似同报价域死路） | **REJECTED（不是缺陷）** | `EDITABLE_VERSION_STATUSES=("DRAFT","REVIEWING")`；实测空版本提交 200 REVIEWING → **在 REVIEWING 内补需求/候选/匹配 → confirm 200 CONFIRMED** |
| 3 | 方案正文写入未校验「小节属于方案」 | **FIXED（P1 写侧 / P2 读侧）** | 修复前 live PG：`CROSS-WRITE → 200`，正文落进**方案 8** 的小节、`SolutionVersion` 记在**方案 7** 名下、`方案7.current_version 0→2`；修复后同请求 `404 小节不存在`，落库零污染 |
| 4 | 模板跨页合并决策忽略 `template_id` 路径参数 | **FIXED（P3 契约违约）** | 修复前 `POST /api/templates/2/continuations/{模板1的 merge}/decide → 200 {"status":"merged"}`；修复后 404 |
| 5 | 质量覆盖分析跨项目取评分项 | **FIXED（P2 结论伪造）** | 绕开守卫时 `GET projects/PA/items/{PB 评分项} → 200`（返回 PB 评分项名 + 用 PA 的方案正文算出的比率）；有守卫 `404` |
| 6 | `PATCH/DELETE /tenants/{tid}/projects/{pid}` | **PASS（无需改动）** | 已有 `_require_project_permission` + 服务层 `_assert_project_tenant`；专项 `test_f2_project_update_delete_authorization` 全绿 |
| 7 | `POST /jobs/{jid}/process` | **PASS（无需改动）** | `_assert_job_tenant` 先行；f2_12 已覆盖跨租户/不存在租户 |
| 8 | 开标记录删除 / 招标要求核对 / 复盘条目删除 / 治理授权 | **PASS（无需改动）** | 均按 `(id, tenant, parent_id)` 三元定位（逐条读码核实） |
| 9 | `product.write` 创建产品 403 | **REPORTED（非缺陷）** | 权限点已注册（`rbac.py:86`），租户自定义角色未被授予；最小权限设计，非环境 bug |
| 10 | `test_phase42_audit_coverage[ai.py]` 红 | **REPORTED（他人 WIP）** | `apply_review` 在 HEAD 存在、在工作树被**其它会话**未提交的 `routers/ai.py` 改动删除；本轮未触及该文件 |

---

## 2. 方法：双 id 路由普查

父子绑定类缺陷的形态是：**路由收下两个 id，只校验其中一个的归属**，另一个被当成"既然父 id 已校验，子 id 就可信"。用正则枚举全部双路径 id 路由（22 条），逐条判定：

| 路由 | 是否校验父子关系 | 处置 |
|---|---|---|
| `POST /solutions/{sid}/sections/{sec}/content` | **否** | 修复 |
| `GET /solutions/{sid}/sections/{sec}/versions` | **否** | 修复 |
| `POST /solutions/{sid}/mappings`（body 带 `section_id`） | **否** | 修复 |
| `POST /api/templates/{tid}/continuations/{mid}/decide` | **否**（`tid` 完全未用） | 修复 |
| `GET /api/quality/projects/{pid}/items/{iid}` + `/brief` | **否** | 修复 |
| `DELETE /{pid}/opening-records/{rid}` | 是（三元过滤） | 无改动 |
| `PATCH /tenders/{tid}/requirements/{rid}/check` | 是（三元 + 行锁） | 无改动 |
| `DELETE /api/retrospectives/{rid}/findings/{fid}` | 是（`retrospective_id == row.id`） | 无改动 |
| `GET /{pid}/tasks/{tid}/coverage` | 是（`biz_project_id == pid`） | 无改动 |
| `GET /{pid}/solutions/{sid}` | 是（JOIN `tenders.biz_project_id`） | 无改动（此前已修） |
| `PATCH/DELETE /tenants/{tid}/projects/{pid}` | 是（权限 + 服务层租户断言） | 无改动 |
| `POST /tenants/{tid}/members/{uid}/remove`、`roles/{rid}/permissions`、`principals/{tuid}/roles`、`principals/{tuid}/permissions` | 是（`filter_by(tenant_id=…)`） | 无改动 |
| `POST /tenants/{tid}/tenders/{tender_id}/deposit-knowledge`、`solutions/{sid}/final/deposit-knowledge`、`knowledge/bases/{kb}/documents` | 是（`resolve_tenant_for_user` + 服务层） | 无改动 |
| `GET /tenders/{tid}/analysis/versions/{vid}`、`GET /tenants/{tid}/users/{uid}/permissions`、`authorized` | 是 / 平台管理员分支 | 无改动 |

---

## 3. 缺陷一：方案正文写入未绑定「小节属于方案」

### 3.1 根因

`solution_sections` **没有** `solution_id` 列，归属链是
`solution_sections.chapter_id → solution_chapters.solution_id`。
`write_content` / `list_section_versions` / `map_requirement` 三个函数都只做了两道校验：

1. `_assert_solution_tenant(solution_id)` —— 方案属于本租户；
2. `sec.tenant_id == tenant_id` —— 小节属于本租户。

**从未校验小节属于该方案**。父子两个 id 各自"合法"，组合起来却是错的。

### 3.2 复现（真实 PostgreSQL dev 库，`127.0.0.1:18097`）

```
tenant=1  tender=4
CREATE solA -> 200 id=7        CREATE solB -> 200 id=8
CREATE chapter(B) -> 200 id=6 (solution_id=8)
CREATE section(B) -> 200 id=7 (chapter_id=6)
POST /api/solutions/7/sections/7/content   -> 200 {"content_id":7,"version_no":1}
GET  /api/solutions/7/sections/7/versions  -> 200 [{"section_id":7,"content":"越界正文"}]
```

落库三处同时被污染：

```
solutions:        (7, 'R47A10 绑定验证A', current_version=2)   ← 被无意义递增两次
                  (8, 'R47A10 绑定验证B', current_version=0)
solution_contents: (7, section_id=7, 'ai_draft', '越界正文')   ← 正文落在方案 8 的小节
solution_versions: (7, solution_id=7, v1) (8, solution_id=7, v2) ← 版本记在方案 7 名下
```

即"正文在 A 方案的 URL 下写进了 B 方案的小节，版本号却记在 A 方案上"。

### 3.3 修复

`solution.py` 新增单一守卫 `_assert_section_in_solution(db, tenant_id, solution_id, section_id)`：
取 section → 校验租户 → 取 chapter → 校验 `chapter.solution_id == solution_id` 且 chapter 租户一致。
不一致一律 `SolutionNotFoundError` → **404**（与 `get_biz_project_api` 一致，不泄露"该 id 存在但属于别的方案"）。
三处调用点全部替换。

### 3.4 修复后同一请求（同一实例、同一数据库）

```
POST /api/solutions/9/sections/9/content  -> 404 {"detail":"小节不存在: 9","error_code":"NOT_FOUND"}
GET  /api/solutions/9/sections/9/versions -> 404 同上
POST /api/solutions/9/sections/10/content -> 200 {"content_id":9,"version_no":1}   # 同方案仍正常
```

落库：

```
solutions: (9, current_version=1)  (10, current_version=0)
solution_contents: 只有 section_id=10（方案 9 自己的小节），section 9 无任何正文
solution_versions: (9, solution_id=9, v1)  —— 无错位行
```

### 3.5 未改项（如实记录）

- 响应错误文案由"小节不存在或不属于该租户"改为"小节不存在: {id}"，状态码由 `400` 变为 `404`。这是**有意收紧**：跨租户/跨方案一律不可区分，且与 `_assert_solution_tenant` 的 404 语义对齐。既有测试无一处断言旧文案，回归 563 例中相关用例全绿。
- 三处守卫共用一次额外查询（section 与 chapter 各一次）。未做 JOIN 合并：三处调用频率低，可读性优先。

---

## 4. 缺陷二：模板合并决策忽略 `template_id`

### 4.1 根因

`POST /api/templates/{template_id}/continuations/{merge_id}/decide` 在签名里收下 `template_id`，
但函数体只把它传给……没有任何地方。服务层 `decide_continuation(db, tenant_id, merge_id, ...)`
按 `(id, tenant_id)` 定位 `doc_template_merges`，而该表**明明有** `template_id` 列。

### 4.2 复现与修复

```
修复前：POST /api/templates/2/continuations/1/decide -> 200 {"status":"merged","decided_by":"admin"}
        （merge 1 属于模板 1，路径声明模板 2）
修复后：404，且 merge 仍 status=pending、decided_by=NULL
```

修复：`decide_continuation` 增加关键字参数 `template_id`，非空时参与 WHERE；路由透传路径值。

### 4.3 严重度判定：P3

`prev_section_id` / `next_section_id` 都从该 merge 记录自身派生，所以**不会**写错模板的内容，
同租户内也不越权。属路径契约违约：前端按模板页发起请求，会以为自己在操作另一个模板。

---

## 5. 缺陷三：质量覆盖分析跨项目取评分项

### 5.1 根因

`score_items_v2` 没有 `biz_project_id`，归属链是
`BizScoreItem.score_card_id → ScoreCard.tender_id → Tender.biz_project_id`。
`analyze_item` 只按 `(id, tenant_id)` 取评分项，**不校验项目**；紧接着
`_proposal_for_item(db, tenant_id, project_id, item_id)` 却是按**路径里的 project_id** 取方案正文。

于是 `GET /api/quality/projects/{PA}/items/{PB 的评分项}` 会拿 **PA 的方案正文**去比对
**PB 的评分项**，算出一个既不属于 PA 也不属于 PB 的覆盖率。

### 5.2 证据（旁路守卫对照）

```
WITHOUT-GUARD: 200 {'coverage_ratio': 0.0, 'item': {'id': 1, 'name': 'PB-item'}, ...}
WITH-GUARD   : 404 {'detail': '评分项不存在或不属于当前项目'}
```

### 5.3 修复策略：能证明不一致才拒

新增 `_assert_item_belongs_to_project`：JOIN 到 `Tender.biz_project_id`，
**只有当归属解析出确定值且与路径不符**才 404。
`Tender.biz_project_id IS NULL`（legacy 招标未绑定 canonical 项目）时保持原行为。

理由：若一律强制 INNER JOIN 相等，会把所有未绑定项目的历史评分项打成 404，
属于用一个更严重的可用性缺陷换掉一个准确性缺陷。为此专门写了 `test_item_of_unbound_tender_still_ok` 锁住这条边界。

`/brief` 与 `/items` 同源，一并受保护（同一条用例覆盖）。

### 5.4 影响面核查

`multiformat_export._quality_data` 是唯一内部调用方，调用点已 `except Exception: pass`。
修复后该类行会被跳过而不是写入伪造比率，**不会抛错中断导出**。

---

## 6. 判定为「不是缺陷」的四项

### 6.1 选型空版本可提交（最需要论证的一项）

现象与报价域 47A-09 的缺陷**形态完全相同**：`submit` 只校验状态 → 空版本进 REVIEWING；
而 `confirm_version` 第一道业务校验是"该版本没有任何选型需求，无法确认"。

差别在**可编辑集合**：

| 域 | 子资源写入门禁 | 提交后能否补内容 | 结论 |
|---|---|---|---|
| 报价 | `quote_items` 仅 DRAFT 可改 | **不能** → 永远锁不住 | 真实缺陷（已修） |
| 选型 | `EDITABLE_VERSION_STATUSES = ("DRAFT","REVIEWING")` | **能** | 自愈，非死路 |

实测证据（`test_repair47a10_selection_submit_semantics.py`，3 例）：

```
空版本 submit            -> 200 status=REVIEWING
空版本 confirm（无候选）  -> 404 资源不存在或不属于当前租户
有候选无需求 confirm      -> 409 该版本没有任何选型需求，无法确认
REVIEWING 内补 需求+候选+匹配+复核 -> confirm 200 status=CONFIRMED，快照 1 条
```

因此**不给选型 submit 加"必须有需求"的硬门禁**：那会禁掉"先提交评审、由评审方补需求"的协作路径，
是把 U 类业务语义当缺陷改。保留为 REPORTED 的不对称：`submit` 与 `confirm` 前置条件不对齐（UX 提示问题，非状态机不可达）。

### 6.2 `product.write` 403

权限点已注册（`rbac.py:86` "canonical 产品主数据写"），租户自定义角色未被授予。
本平台 RBAC 是"租户自建角色 + 逐点授予"，未授予即无权限**是设计**，不是 seed 遗漏。

### 6.3 其余三项写接口

`PATCH/DELETE projects`、`POST /jobs/{jid}/process`、开标记录删除均已在前轮修复并各有专项测试覆盖，
本轮只做复核，未改动。

### 6.4 `test_phase42_audit_coverage[ai.py]` 红灯归属

```
HEAD:backend/routers/ai.py  -> apply_review 出现 2 次
工作树 backend/routers/ai.py -> 0 次（被其它会话未提交改动删除）
```

本轮未触及 `routers/ai.py`。该红灯**不是本轮引入**，也不应在本轮修 —— 按纪律"先验证（HEAD + 该文件）再提交，别重写"，
留给该 WIP 的拥有者。合并回归因此记为 563 例 / 562 通过 / 1 例既有红。

---

## 7. 测试证据

新增 5 个测试文件 / **21 例**，全部通过（junit 计数，非控制台回显）：

| 文件 | 例数 | 覆盖 |
|---|---|---|
| `test_repair47a10_selection_params.py` | 6 | 缺/非整数/非正整数参数 → 400 且带字段名；合法请求仍 200；`enforcement` 非法值给出合法集合 |
| `test_repair47a10_selection_submit_semantics.py` | 3 | 空版本提交 200 REVIEWING；空版本确认业务拒绝；**REVIEWING 可补齐后确认成功** |
| `test_repair47a10_solution_section_binding.py` | 4 | 跨方案写 404 且零污染（正文/版本/current_version 三项断言）；跨方案读 404；跨方案映射 404；同方案 200 |
| `test_repair47a10_template_merge_binding.py` | 3 | 路径模板不符 404 且 merge 仍 pending；同模板 200 落库；跨租户 404 |
| `test_repair47a10_quality_item_binding.py` | 5 | 跨项目评分项 404；同项目 200；**未绑定项目仍 200**；`/brief` 同源 404；跨租户 404 |

合并回归（42 个文件，覆盖本轮全部影响面）：

```
tests=563  failures=1  errors=0  skipped=0
1 例失败：tests.test_phase42_audit_coverage::test_service_layer_audit_chain[ai.py]
          → 他人未提交 ai.py 改动删除 apply_review，非本轮引入（见 §6.4）
```

分批回归（junit，均为 0 失败）：

| 批次 | 文件数 | 例数 |
|---|---|---|
| 选型域 | 3 | 31 |
| 方案/工作区/F2 | 11 | 129 |
| 项目更新删除 + bidops + enterprise | 3 | 53 |
| 模板域 | 4 | 102 |
| 质量域 | 4 | 48 |
| 跨模块（飞轮/人工确收/方案生成/导出） | 11 | 137 |

---

## 8. dev 库变更与清理

| 动作 | 对象 | 结果 |
|---|---|---|
| 创建（验证用） | `solutions` id 7,8,9,10 + 各自 chapter/section/content/version | — |
| 观测到污染 | `solution_contents#7` 落在 section 7（属方案 8）；`solution_versions#7,8` 记在方案 7；`方案7.current_version=2` | 缺陷实证 |
| 清理 | 精确按 id 删除上述 4 个方案及其子行（`contents → versions → sections → chapters → solutions`） | 剩余 0 行；`solutions` 总数回到 **6**，与验证前一致 |
| 未清理 | `audit_logs` 中对应 write/create 记录 | 审计表 append-only，属预期留存 |

未触碰任何生产库；未 stage / commit / push。

---

## 9. 本轮未做

- **未**给选型 `submit` 加需求数量门禁（§6.1 已论证不应加）。
- **未**修 `routers/ai.py` 的 `apply_review` 缺失（他人 WIP，§6.4）。
- **未**改 5 个飞轮 capability 命名、`strategy_suggest` 主模型、`ai_infra` 双轨（47A-09 已报，属配置/架构决策）。
- 其余单 id 写接口未逐条定论；双 id 路由已全部判定（§2）。

## 10. 变更文件

| 文件 | 改动 |
|---|---|
| `backend/solution.py` | 新增 `_assert_section_in_solution`；接入 `write_content` / `list_section_versions` / `map_requirement` |
| `backend/template_library.py` | `decide_continuation` 增加 `template_id` 关键字并参与 WHERE |
| `backend/routers/template_library_api.py` | 透传 `template_id` |
| `backend/quality_analysis.py` | 新增 `_assert_item_belongs_to_project`；`analyze_item` 接入 |
| `backend/routers/selection.py` | 新增 `_req_int`；替换 `add_candidate` / `upsert_match` / `confirm` 三处裸 `int()`（注：该文件另有**他人**未提交的 `/api/selections` 列表端点等改动，不属本轮） |
| `backend/selection_service.py` | `enforcement` 错误信息补合法取值 |
| `backend/tests/test_repair47a10_*.py` | 5 个新文件 / 21 例 |

---

## 11. 三条经验

1. **"两个 id 都合法"不等于"这对 id 合法"。** 租户校验只证明"这两个对象各自属于你"，不证明"这个子对象属于这个父对象"。凡是路由同时收父子 id 的地方，都必须独立验证父子关系，否则同租户内的错位写入不会被任何租户隔离测试发现——本轮的 P1 就是这样活了很久。

2. **修一类缺陷前先确认"修复形态"是否可移植。** 报价域"提交前必须可算价"的门禁看着能直接搬到选型域，但选型 REVIEWING 仍可编辑，搬过去只会砍掉合法协作路径。同一现象背后可能是"死路"也可能是"自愈"，判别标准是**提交之后还能不能补内容**，而不是两个状态机的形状像不像。

3. **归属校验要区分"证明不一致"和"无法证明"。** 评分项的项目归属经过三级链接，legacy 数据上可能为 NULL。此时一律 fail closed 会把可用性问题放大成新缺陷；正确做法是只在能解析出确定值且与路径冲突时拒绝，并为"无法证明"单独写一条用例把边界钉住。

---

*本轮全程未 stage / commit / push；工作树仍含其它会话的未提交改动，报告中已逐项标注归属。*

---

## 入库说明（2026-12-26）

- 后端六文件随本链入库：`quality_analysis.py`（评分项→ScoreCard→Tender→项目归属校验）、
  `solution.py`（`_assert_section_in_solution`：写正文/列版本/需求映射跨方案一律 404）、
  `template_library.py` + `routers/template_library_api.py`（`decide_continuation` 按 `template_id` 定位，错模板 404）、
  `routers/selection.py`（`_req_int` 必填整型 400 校验；同文件含 `GET /api/selections` 列表与租户解析修正）、
  `selection_service.py`（enforcement 报错列出允许值）。
- 测试：`test_repair47a10_*`（5 套）+ `test_repair05_selection_list.py`（列表端点，随 `GET /api/selections` 入库）。
