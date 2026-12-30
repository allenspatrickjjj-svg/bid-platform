# ARCHITECTURE_DECISION_LOG

> 记录已生效的架构决策与**支撑证据**。新决策追加，不覆盖历史；推翻旧决策须写明原因与替代方案。
> 更新：2026-12-04 · HEAD `f41e77c`

---

## ADR-001 Project 主数据以 `biz_projects` 为权威

- **决策**：业务数据一律挂 `biz_projects.id`；legacy `projects` 仅经 `canonical_entity_links` 桥接，不再写新关系。
- **证据**：`models.py` 中 `BizProject` / `CanonicalEntityLink`；`import_intel_service.commit_session()` 同时建两者并写 link。
- **后果**：任何"按项目过滤"的查询都必须 JOIN 到 `biz_projects`，不得用 legacy id 冒充。

## ADR-002 Tender 是项目下的一等业务子对象

- **决策**：`tenders.biz_project_id` 为唯一归属；评分卡、分析、方案、报价均经 tender 或 requirement 挂回项目。
- **证据**：项目级端点实现 `project_context.py` 中 `JOIN Tender` 过滤。
- **后果**：新增业务表若需项目过滤，必须能 JOIN 回 tender/project，否则不接受。

## ADR-003 项目上下文由前端 store + 服务端校验共同保证

- **决策**：`projectStore`（localStorage，按 tenantId 绑定）+ `useProjectScope`（路由 id 优先），**禁止** `projects[0]` 兜底；服务端 `_require_project()` 校验 `tenant_id + project_id`。
- **证据**：`frontend/src/store/projectStore.ts`、`hooks/useProjectScope.ts`、`project_context.py::_require_project`。
- **后果**：页面若未接入 store，则无法共享"当前项目"（当前 13/65 页面接入，见能力矩阵）。

## ADR-004 租户隔离 fail-closed

- **决策**：`require_legacy_tenant` 解析租户；`resolve_principal` 返回 None → 403/404，不猜测身份；跨租户一律 404（不泄露存在性）。
- **证据**：`identity_bridge.resolve_principal`、`rbac.permissions_of_user` 的 tenant 校验、项目级端点跨租户 404 测试。
- **后果**：任何新增端点必须走同一依赖链，不得自行解析 body 里的 tenant_id。

## ADR-005 Alembic 迁移图必须单 head

- **决策**：`alembic heads` 只允许一个；发布链目标 `144025 → 144027 → 144028`（排除 144026）。
- **证据**：COMPAT-02/03 实测；`144027.down_revision` 当前仍为 `144026`（待正式调整）。
- **后果**：排除 144026 须同步处理历史库（`stamp --purge 144025`），且不能留下孤儿 revision。

## ADR-006 发布模式禁止 `create_all`

- **决策**：`BID_RELEASE_MODE=1` 或 `APP_ENV=prod` 时，`init_db()` 即使 `BID_AUTO_MIGRATE=0` 也不执行 `Base.metadata.create_all`。
- **证据**：COMPAT-03 实测——修复前启动把 `remediation_tasks` 从 159 建到 160；修复后场景 B 启动仍 159。
- **后果**：发布环境结构只能由 Alembic 决定；运维必须确保部署前已 `alembic upgrade`。

## ADR-007 未纳入发布的功能用配置闸门隔离

- **决策**：质量整改（144026）默认关闭（`BID_FEATURE_QUALITY_REMEDIATION=0`），命中即 503 `QUALITY_REMEDIATION_NOT_INCLUDED`；判断只看配置，不看表是否存在。
- **证据**：场景 A（库里有表+1 条记录）仍返回 503；场景 B 同样 503。
- **后果**：数据库异常一律 503 `..._STORAGE_UNAVAILABLE`，禁止把 SQL/堆栈写进响应。

## ADR-008 字段级来源追溯不伪造位置

- **决策**：`import_fields` 记录 page_no/section_title/table_index/row_index/col_index/sheet_name/cell_range 与 `raw_excerpt`；解析器拿不到的位置保持 NULL，UI 显示"未定位"。
- **证据**：`docparse.extract_blocks()`；DOCX 无分页 → page_no 恒为 NULL；TXT 全 NULL。
- **后果**：新增格式解析必须同时给出真实位置，否则不允许声称"可追溯"。

## ADR-009 禁止用 Mock 数据填充"已完成"页面

- **决策**：页面若无真实数据源，必须显式标注"未接入/规划中"，不得用硬编码数组冒充。
- **证据**：`ProjectWorkspace.tsx` 的 `NotWired` 组件是正确范式；反例见 5 个 Mock 页面。
- **后果**：本轮审计将 Mock 页面列为 P0 风险，禁止标记为 RELEASED。

---

## 待决事项

| 编号 | 事项 | 现状 | 需要谁决策 |
|---|---|---|---|
| OD-01 | 144026 是否随发布一起上 | 约束要求排除，代码已在主干 | 产品/运维 |
| OD-02 | 5 个 Mock 页面：补接口还是下线入口 | 未决 | 产品 |
| OD-03 | 51 个未使用 API：接入 UI 还是标记内部接口 | 未决 | 前端/后端 |
| OD-04 | 分析条目确认链路（confirm/submit）无 UI 入口 | 未决 | 产品 |

---

## ADR-2026-12-05-A — 流程编排持久化

**状态**：**PROPOSED（未批准，禁止实施）**
**背景**：`routers/workflow.py` 明确"定义体不落库、试运行纯内存"；数据库无任何 workflow 表。
REPAIR-19 因此判 BLOCKED。

**决策**：新增四层持久化，但**保留 Phase 10.4 工具执行门槛**：

| 层 | 表 | 说明 |
|---|---|---|
| 定义 | `workflow_definitions` | tenant 级，含 `status(draft/published)`、`version_no` |
| 版本 | `workflow_definition_versions` | append-only，published 不可改，变更派生新版本 |
| 执行实例 | `workflow_runs` | 关联 definition_version + tenant + 可选 project_id，状态机 pending/running/succeeded/failed |
| 节点记录 | `workflow_run_nodes` | run_id + node_id + status + output_json + error |

**边界**：`workflow_runs` 只记录**确定性试运行**；真实 Agent 工具执行仍受 Phase 10.4
（legacy User ↔ TenantUser 身份桥 + 逐次授权）约束，不在本 ADR 放行。

**影响**：需一次新迁移；现有 `/api/workflow/run` 保持无副作用语义，新增 `/api/workflow/runs` 写入路径。
完整设计见 `docs/tasks/TASK-REPAIR-34A-WORKFLOW-PERSISTENCE-DESIGN.md`。
**实施任务 `REPAIR-34B = NEEDS_APPROVAL`**：未授权前不得建表、不得写迁移、不得开放 Phase 10.4 工具执行。

## ADR-2026-12-05-B — 评分体系以 V2 为权威

**状态**：**已实施**（2026-12-05，服务端适配，无迁移、无双写）
**证据**：
- `score_items`（legacy）**全仓无写入点**，表内 0 行
- `score_cards` 19 张 / `score_items_v2` 68 行，是唯一活数据
- `/api/projects/{id}/dashboard` 原读 legacy → 项目 12 明明有 3 张卡却返回 `scores: []`

**决策**：V2（`score_cards` + `score_items_v2`）为唯一权威；旧模块由**服务端适配**
（读时投影，不双写），响应新增 `scores_source` 标注真实来源：
`score_cards_v2` / `score_items_legacy`（仅 V2 完全无数据时回退）/ `empty`。

**禁止**：v2→legacy 双写、前端自行换算、按 ID 猜映射。

**实施**：`routers/projects.py` dashboard 段已改；项目 12 由 0 → 18 条评分项。

## ADR-2026-12-05-C — 治理员初始化

**状态**：提议（需审批，不自动赋权）
**背景**：`governance.py` 要求 `TenantGovernanceGrant` + 成员关系，而系统无创建首个 grant 的入口，
全新库治理中心必然 404。

**决策**：提供**一次性显式初始化命令**（CLI），不写入任何自动授权逻辑：

```
python -m scripts.governance_bootstrap --tenant <id> --user <username> --confirm
```

约束：
1. 仅在目标租户 `TenantGovernanceGrant` 计数为 0 时可执行（幂等，二次执行报错退出）
2. 必须显式 `--confirm`，不接受隐式默认
3. 输出审计行（谁、何时、为哪个租户）
4. 不随启动自动运行，不通过 HTTP 暴露

**未做**：命令本身尚未实现，属权限边界变更，需审批后落地。

## ADR-2026-12-05-D — 飞轮复盘数据模型（已实施）

**背景**：REPAIR-21 只能把拼接文本写进知识库，无法承载 成功经验/失败原因/风险/改进措施，
也无法表达 DRAFT→PENDING_REVIEW→CONFIRMED 的状态机。

**决策**：新增两张表（迁移 `144029`，纯新增、可回滚），**不新造知识文档表**。

| 表 | 作用 | 关键约束 |
|---|---|---|
| `retrospectives` | 一次投标的复盘 | `uq_retrospective_tender(tenant_id, tender_id)` 防重复；`ck_retrospective_status`；`ck_retrospective_outcome` |
| `retrospective_findings` | 条目（success/failure/risk/improvement） | `ck_retrospective_finding_kind`；`evidence_kind + evidence_id` 指向真实对象 |

**与知识库的关系**：回流仍写 `knowledge_documents`，以
`source_type='retrospective' + source_id=复盘 id` 参与既有唯一约束 `uq_knowledge_document_legacy_source`，
`provenance` 存 JSON 溯源（复盘/招标/项目/结果/确认人/条目数）。

**关键规则**：
1. 只有 `CONFIRMED` 可沉淀；`DRAFT/PENDING_REVIEW/REJECTED` 一律 409。
2. AI/自动流程**不得**写 `CONFIRMED`；确认动作只走 `/confirm` 且需 `review.accept`。
3. 单账号环境允许自审（否则新租户永远无法完成闭环），但审计写 `self_review=true`。
4. 跨租户一律 404；列表按 tenant 过滤。

**迁移与回滚**：`alembic upgrade head` 新增；`downgrade -1` 删除两表（先 findings 后 retrospectives）。
已在独立库 `bid_mig_test` 验证 upgrade → downgrade → 再 upgrade，开发库同样升至 144029。

**保留策略**：复盘为业务事实，默认不清理；知识文档随复盘沉淀产生，删除复盘不自动删文档（保留审计痕迹），
如需清理须走治理流程。

## ADR-2026-12-05-E — 复盘 → 案例联动（投影，不复制正文）

**背景**：`retrospectives` 是复盘权威；`bid_cases` / `failure_cases` 是案例中心展示源
（`BidKnowledgeService.search_assets` 直接读这两张表）。二者此前无关联字段，
导致新复盘进不了案例中心，案例也回溯不到招标/项目。

**决策**：
1. **不新建案例表、不复制正文字段**：案例行的 `case_name` 只存标题，
   正文与证据保留在 `retrospectives`/`retrospective_findings`，通过 `source_retrospective_id` 关联。
2. 两张案例表各新增三列：`source_retrospective_id`、`biz_project_id`、`tender_id`，
   并对 `(tenant_id, source_retrospective_id)` 加唯一约束（PG 对 NULL 不冲突，历史行为不受影响）。
3. 同步时机：**复盘 CONFIRMED 且沉淀知识时**触发（`deposit`），不在草稿/待审阶段写案例。
4. 幂等：按 `source_retrospective_id` upsert，重复调用只更新不新增。
5. 关系统一：won → `bid_cases`；lost/invalid/abandoned → `failure_cases`；
   `unknown` 不生成案例（避免把"未知结果"当经验）。

**兼容**：新列 nullable；旧案例行为 NULL，读取侧不受影响；`project_id` 旧列保持不动
（历史语义为 legacy 项目），新代码用 `biz_project_id`。

**回滚**：`downgrade -1` 删除三列与两个唯一约束。

## ADR-2026-12-05-F — AI 任务的项目归属（最小增量）

**背景**：`ai_jobs` 只有 `tenant_id`，无 `project_id`/`tender_id`，导致
「按项目看 AI 任务与成本」无法实现（REPAIR-20 遗留、REPAIR-28 审计确认）。

**事实**：任务创建点只有 `job.create_job()`（含 flywheel、外部执行器回调），
不存在按标题/名称猜测归属的可靠替代链路。

**决策**：最小增量迁移（`144031`），新增四列，全部 nullable，不动执行与确收规则：

| 列 | 含义 |
|---|---|
| `biz_project_id` | canonical 项目 id（有则写，无则 NULL） |
| `tender_id` | 来源招标（适用时） |
| `source` | 任务来源标签（flywheel / external / api …） |
| `created_by` | 创建者标签（principal 名，避免跨平面 id 混用） |

**回填策略**：只从 `input_json` 中**已存在的** `tender_id` / `project_id` 迁移，
不做名称推断；无法确定的一律保持 NULL，页面显示"未关联项目"。

**列表**：`list_jobs` 增加 `project_id` 过滤（服务端），前端不自行筛。

**回滚**：`downgrade -1` 删除四列与索引。

## ADR-2026-12-05-G — 风险等级定义（分级阈值待产品确认）

**状态**：提议（信号已实现，等级阈值不实施）

**背景**：REPAIR-25 把 `risk_level` 标为 null，本轮（25A）盘点真实信号后确认：
系统里**有 7 类可计算信号，但没有"风险等级"的业务定义**（几级、阈值多少、权重如何）。
按章程"不得编造业务指标"，本轮只交付信号，不编等级。

**已实现的信号**（`GET /api/projects/{id}/dashboard` → `risk_signals`）：

| key | 含义 | 数据源 | 可计算性 |
|---|---|---|---|
| `deadline_coverage` | 有截止时间的招标数/总数 | `tenders.bid_deadline` | 部分（该列为**文本**，无法算逾期天数） |
| `pending_analysis_items` | 待评审分析条目 | `analysis_items`（经 3 跳 JOIN） | ✅ |
| `score_target_missing` | 缺目标分的评分项 | `score_items_v2` | ✅ |
| `score_below_target` | 当前分 < 目标分 | `score_items_v2` | ✅ |
| `open_tasks` | 未完成工作任务 | `wb_tasks` | ✅（无到期日，不能判逾期） |
| `historical_failures` | 本项目未中标/废标复盘 | `retrospectives` | ✅ |
| `retro_risk_findings` | 复盘 risk 条目 | `retrospective_findings` | ✅ |
| `document_completeness` | 资料完整性 | — | ❌ 无"必需资料清单"模型 |
| `quote_anomaly` | 报价异常 | — | ❌ 无成本/报价偏离阈值 |

**未实施**：`risk_level` 数值/枚举。需产品定义：
1. 等级枚举（如 LOW/MEDIUM/HIGH）与各级阈值；
2. 多信号如何合成（加权？取最严？）；
3. 时间窗（当前仅"存量快照"，无时间范围）。

**约束**：在阈值确定前，前端显示"未建模"，不得用任何默认阈值冒充。

## ADR-2026-12-05-H — canonical / legacy 渐进收敛策略（推荐，待批）

**现状（REPAIR-28 实测）**：两套项目平面并存
- canonical：`biz_projects` ← `tenders.biz_project_id`、`wb_tasks.biz_project_id`、`delivery_packages.biz_project_id`（真 FK）
- legacy：`projects` ← `bid_results`、`bid_tasks`、`products`、`cost_quotes`、`inquiries`、`bid_documents`（真 FK）

跨平面目前靠 `canonical_entity_links` 显式桥接（无桥 = 空集合，禁止按 ID 相等推断）。

**推荐策略：只增不改、读时适配、逐表退役**

| 阶段 | 动作 | 风险 | 回滚 |
|---|---|---|---|
| S1（现状） | 新表一律 canonical；旧表只读投影 | 低 | 无需 |
| S2 | 补齐 `canonical_entity_links` 覆盖（逐业务表盘点缺口） | 中：映射错→数据串台 | 删除 link 行 |
| S3 | 页面全部改读 canonical 投影，legacy 页面下线入口 | 中 | 恢复路由 |
| S4 | legacy 表停止写入（先冻结写入口，观察一个发布周期） | 高 | 恢复写入口 |
| S5 | 归档 legacy 表（改名 `_archive_` 前缀，不 DROP） | 高 | 改回表名 |

**明确不做**：
1. 不做双写（ADR-B 已禁同类做法）；
2. 不按 ID 相等或名称把 legacy 行"自动归"到 canonical 项目；
3. 不在同一迁移里既改 schema 又迁数据。

**待批**：S2 的映射清单与 S4 的冻结时间点，需业务确认（涉及历史报表口径）。

## 三项历史 ADR 的当前边界（本轮复核）

| ADR | 状态 | 未授权部分 |
|---|---|---|
| A 流程持久化 | 提议 | 建 4 张表；开放 Phase 10.4 工具执行 |
| C 治理员初始化 | 提议 | 一次性 bootstrap 命令；首个 grant 不得自动赋权 |
| G 风险等级 | 提议 | 等级枚举与阈值；多信号合成规则 |

## ADR-2026-12-05-C 补充（REPAIR-35 安全设计边界）

**状态**：PROPOSED（未批准，禁止实施）
治理员初始化 CLI 的设计原则：
1. 只能由带运维凭据的本地命令行执行，不提供 HTTP 端点；
2. 必须显式 `--tenant --user --reason --confirm` 四参数，缺一报错；
3. 目标租户 `TenantGovernanceGrant` 计数 > 0 时直接退出（首个治理员只初始化一次）；
4. 写入前校验目标是真实 TenantUser 且在该租户有有效成员关系；
5. 成功后写 `governance_events` 审计，输出操作者、时间、租户、用户；
6. 不允许自动赋给"第一个访问者"，不允许随启动执行，不允许 CI 默认调用。
未完成授权前，仓库中不得存在该 CLI 的实现文件。

## ADR-2026-12-05-G 补充（REPAIR-36 风险等级规则边界）

**状态**：PROPOSED（未批准，禁止实施）
风险等级业务规则的设计输入已齐（`docs/RISK_SIGNALS.md` 9 类信号），
但等级枚举、阈值、合成规则仍缺产品定义。设计原则：
1. 规则以数据形式存放（版本化规则集），不硬编码在接口里；
2. 每次计算必须记录规则版本 + 输入信号快照 + 结果，`risk_level` 可复核；
3. 未配置规则时返回 `null` + `null_reason`，不得回退到默认阈值；
4. 规则变更必须走人工确认与审计，不能由 AI 自动调阈值。
未完成授权前，`risk_level` 继续返回 null。

## ADR-2026-12-05-H 补充（REPAIR-37 收敛实施计划边界）

**状态**：PROPOSED（未批准，禁止实施）
收敛计划按 S1→S5 推进，每步启动条件：
- S2 补映射：需逐表盘点清单与业务确认（映射错误会导致数据串台）；
- S3 页面改读：需旧看板下线时间表；
- S4 停写 legacy：需发布窗口与回滚预案；
- S5 归档：只改名前缀 `_archive_`，**不 DROP 任何表**。
禁止在同一迁移里同时改 schema 与迁数据；禁止按 ID 相等自动补映射。

## ADR-2026-12-13-A — 迁移幂等扩展：144030/144031（REPAIR-47A-38/39）

**状态**：已实施（代码 + SQLite 已验证；PostgreSQL 16 验收因 Docker 不可用待补）

延续 `ADR-47A-37`（144029）确立的范式，扩展到 `144030`（复盘→案例联动）与
`144031`（AI 任务项目归属）。

1. **幂等 = 存在性探测 + 结构核验**，两者缺一不可。只探测存在会让「名字对、结构
   不对」的半残状态静默通过；只核验不探测则无法区分正常与异常。
2. **索引核验维度 = 列 + 顺序 + 唯一性**。任一不符即 `RuntimeError`，不自动重建
   （重建可能与他人的手工 DDL 或其他会话冲突）。
3. **唯一约束核验先查 `get_unique_constraints`，再兼容同名唯一索引**。PostgreSQL
   的唯一约束与唯一索引在反射层表现不同，只查其一会在另一方言上误判。
4. **downgrade 只删除本迁移创建的对象，且删除前核验定义**。定义不符时不删除、
   直接失败；对象缺失时跳过，保证重复降级不报错。
5. **不吞异常**：禁止 `except Exception: pass`。反射接口按方言能力使用，缺能力
   时按「未知即不匹配」处理，不静默降级为跳过。
6. **回填语义不变**：`144031` 只填 `* IS NULL` 的行，来源是 `input_json` 中已存在
   的 `tender_id` 或 `tenders` 的既有归属映射；不按 id 相等猜归属，不覆盖已有合法来源。
7. **数据风险显式声明**：两迁移的 `downgrade()` 都会删除列，**列内数据永久丢失**；
   只允许在隔离库/独立 schema 验证，禁止对真实业务库执行降级。

**后果**：正面——可重复执行、半残状态显影、失败可诊断；负面——历史脏库升级会
直接失败需人工介入（故意），PG 侧行为尚待实测。

**被否决**：`checkfirst` 只判存在不判结构；存在即无条件跳过；发现不匹配自动重建
索引；用宽泛 except 兜住方言差异；用删表重建解决迁移冲突。

**复核方式**：`D:/tmp_r47a3839_sqlite.py`（20 项）、`D:/tmp_r47a3839_pg.py`（14 项，
含 public 快照）、联合回归 JUnit `D:/tmp_r47a3839_after.xml`。

## ADR-2026-12-13-B — 制品根与业务数据根必须分离（发布阻塞级）

- **背景**：`artifact_store` 在制品根下拼 `tenant-<id>/`，而 `template_library` /
  `import_intel_service` 在数据根下拼 `templates/<tenant>/`、`imports/<tenant>/`。
  2026-11-30 的发布覆盖把两者共用的变量改成 `/data`：模板恢复，但制品读取路径变成
  `/data/tenant-N/…`（实际文件在 `/data/bid-artifacts/tenant-N/…`）→ 所有制品下载 409。
- **决策**：拆为两个独立变量。
  * `BID_ARTIFACT_ROOT`（默认 `<backend>/data/bid-artifacts`）——只给 `artifact_store`；
  * `BID_DATA_ROOT`（默认 `/data`）——只给模板 / 导入原件。
  任何发布覆盖**禁止**再用单一变量同时满足两侧；`BID_ARTIFACT_ROOT=/data` 属禁止配置。
- **证据**：`backend/artifact_store.py:33` `tenant_root = (self.root / f"tenant-{tenant_id}")`；
  `backend/template_library.py:63` 与 `backend/import_intel_service.py:107` 读 `BID_DATA_ROOT`；
  `backend/config/__init__.py:130-140` 记录该故障与拆分理由。
- **后果**：
  1. 既有落盘文件**零迁移**（两个根都指向原位置）。
  2. `deploy/local-prod/compose.release.yml` 必须同时设置两值；
     工作树已改为 `BID_ARTIFACT_ROOT=/data/bid-artifacts` + `BID_DATA_ROOT=/data`。
  3. **HEAD `f41e77c` 的 overlay 仍是 `BID_ARTIFACT_ROOT="/data"`**（错误配置），
     且代码侧拆分（`config/__init__.py` 的 `bid_data_root`）也**未提交**
     → 按 HEAD 构建的镜像制品全 409，属发布阻塞级缺陷（见
     `RELEASE_ENVIRONMENT_STATUS.md` §9.2 C3）。
- **状态**：代码与部署配置均已修复但**未提交**；发布候选必须包含该修复，
  不得以 HEAD 直接构建。


### 状态更新（2026-12-13 · C3-ARTIFACT-ROOT-01 实施）

- **决策已实施（代码/配置层）**：`compose.release.yml` 与 `docker-compose.yml` 均改为
  `BID_ARTIFACT_ROOT=/data/bid-artifacts` + `BID_DATA_ROOT=/data`；
  `config.Settings.bid_data_root` 落地；`template_library._root()` 与
  `import_intel_service.artifact_root()` 统一改走 `get_settings()`，消除「`.env` 只对一半模块生效」的分叉。
- **新增不变量（本 ADR 的强制条款）**：`Settings` 在构造期校验
  `BID_ARTIFACT_ROOT != BID_DATA_ROOT`，相等即 `ValidationError` 拒绝启动。
  理由：相等意味着制品落到 `<root>/tenant-<id>/`，与历史落盘 `<root>/bid-artifacts/tenant-<id>/`
  不一致，必然 409；宁可在启动期 fail closed，也不要运行期静默错位。
- **历史兼容**：真实 dev 制品 32 文件 / 1,177,578 B 全部只读回读成功（32/32），
  **零迁移、零移动**；修复只改读取侧取值。
- **验证边界**：离线（SQLite + 本地文件系统）与真实部署配置加载均 PASS；
  **容器内真实下载 200 未验证**（Docker 不可用），故发布矩阵中制品维度由 `FAIL` 前进到
  `UNVERIFIED`，**不是 PASS**。
- **仍待提交**：全部改动停留在工作树（staged 0 / HEAD 未变），需下一阶段授权。
