# Phase 42 — 业务写审计清偿（Wave A）

> 依据：Phase 40 §7 诚实披露的 backlog——**219 个写端点中仍有 135 个未接
> `record_audit`**；该项属工程债务，无架构/产品裁决需求。
> 本文件记录 Wave A（核心业务域 4 模块）的方法、结果与剩余清单。

## 1. 方法与口径

- **盘点口径**：AST 扫描 `backend/routers/*.py`，写端点 = 装饰器为
  `post/put/patch/delete` 的路由函数；已留痕 = 函数体（含其调用的本模块 helper）
  出现 `record_audit` / `_audit` / `audit_write` 标识符。
  > 踩坑记录：早期用源码字符串 `record_audit(` 匹配 AST dump 会**假阴性**
  > （dump 呈现为 `Name(id='record_audit')`），已改为标识符匹配。
- **统一入口**：新增 `backend/audit_ops.audit_write(...)`，各模块只传
  `entity_type / action / entity_id / detail`，`user_id` 由 Identity Bridge 主体派生，
  避免 6 行样板在 100+ 端点重复并漂移口径。
- **身份补齐**：`workspace.py` 9 个端点、`projects.py` 2 个端点原先只有全局认证、
  无会话对象可追溯 → 补 `user=Depends(require_password_current)`
  （**仅增加依赖，不改变请求契约与响应**）。
- **只读豁免必须自证**：`POST` 只作请求体载体的只读端点列入豁免清单，
  守卫测试断言其函数体**不含** `db.add/commit/delete/flush`。

## 2. Wave A 交付明细（34 个写端点 + 2 个只读豁免）

| 模块 | 写端点 | 覆盖 | 说明 |
| --- | --- | --- | --- |
| `scorestrategy.py` | 13 | **13/13** | 评分卡/评分项/证据；策略创建、`submit`/`approve`/`reject` 分别记不同 action；SWOT 生成与四类条目 |
| `workspace.py` | 10 | **10/10** | 方案/章节/小节/需求映射/正文写入/评审/模拟/重算/结果管线/人工确认（Human Review 独立 action） |
| `bidops.py` | 9 | **9/9** | 企业、作战项目 create/update/delete、项目成员、招标、招标章节/需求/文档 |
| `projects.py` | 4 | **2/2 真实写** | 开标记录 create/delete；`parse_basic_info`、`parse_from_document` 为确定性只读解析 → 豁免并断言不落库 |
| `audit_ops.py` | — | 新增 | 跨模块审计统一入口 |
| `tests/test_phase42_audit_coverage.py` | — | 新增守卫 | 8 个已覆盖模块 0 未审计写端点；豁免端点必须证明只读 |

**全局数字：未审计写端点 135 → 101（-34）**；已留痕 84 → 118。

## 3. 守卫机制（防回退）

`tests/test_phase42_audit_coverage.py`：

1. `COVERED_MODULES`（8 个：scorestrategy / workspace / bidops / projects 之外，
   含 Phase 38–40 已清偿的 `v11` / `crud` / `milestones` / `logistics` / `inquiries`）
   → 断言每个模块**0 个未审计写端点**；模块新增写端点却不接审计 → 测试直接红。
2. `EXEMPT_READ_ONLY` → 断言豁免端点仍存在（清单不会腐烂），且函数体无数据库写操作；
   若某天它开始写库，豁免失效 → 强制补审计。

## 4. 关键设计取舍

- **approve / reject / human_review 单独 action**：这些是「决策动作」，与普通 create
  在审计报表里必须可区分（Phase 40 的 `bid.decision` 口径一致）。
- **detail 记录业务关键坐标**（tender/solution/card/section 等 id），便于按业务实体
  反查；不记录敏感内容（正文、密钥、报价明细）——`record_audit` 仅保留前 500 字符。
- **不改变既有权限模型**：本 Phase 只补审计与身份可追溯性，未新增权限点
  （避免与 Phase 40 的 `bid.*` / `sourcing.write` 产生交叉授权语义）。

## 5. 剩余 backlog（101 个，按模块）

| 模块 | 数量 | 备注 |
| --- | --- | --- |
| `proposal_generation.py` | 13 | 方案生成编排（已有 job/状态机，但缺操作留痕）→ **Wave B 首选** |
| `tenant.py` | 9 | 租户/组织/成员/资源治理（治理面应有独立审计策略） |
| `external_agent_collaboration.py` | 8 | 外部 Agent 任务（approve/dispatch 属决策动作） |
| `external_dispatch.py` | 8 | 派发与尝试（attempt 表本身即证据，需补「谁发起」） |
| `governance.py` | 8 | 治理域（已有 governance 审计通道，需核对其口径） |
| `auth.py` | 7 | 会话/用户管理（含敏感操作，需谨慎不记敏感值） |
| `ai.py` | 6 | AI 配置写入（**禁止记录 api_key 明文**，只记「已变更」） |
| `workflow.py` | 5 | 流程编排 |
| `knowledge*`（4 文件） | 7 | 知识入库/质量/飞轮 |
| `agent_execution.py` / `agents.py` | 6 | Agent 执行与确认 |
| 其余（`capability` / `canonical` / `business_ai` / `platform` / `mcp` / `ops` / `identity_binding` / `rbac` / `bid_commander` / `bid_knowledge_center` / `biddoc` / `flywheel` / `matches`） | 24 | 多数为平台/内部运维面，需先判定「是否应进业务审计」再补 |

推进建议：Wave B 取 `proposal_generation`（13）＋ `external_agent_collaboration`（8）
＋ `external_dispatch`（8）＝ 29，均为业务可感知链路；`tenant/auth/rbac/platform`
类建议单独评估（含敏感字段与治理双通道口径），不与业务域混批。

## 6. 门禁

- 聚焦：`test_phase42_audit_coverage.py`（10 例）+
  `test_scorestrategy.py` / `test_workspace.py` / `test_capability_api.py` /
  `test_bidops.py` / `test_opening_records_analysis.py` / `test_phase40_governance.py` 全绿。
- 后端全量回归：**2753 例 collected，100% 进度 0 F/E**（18m06s）。
- CI（push `0c2ec05`）：run **40079986267** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / browser-e2e）；
  docker-build run **40079986268** success。
- 前端未改动。
