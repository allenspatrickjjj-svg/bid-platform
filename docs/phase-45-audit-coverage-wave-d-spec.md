# Phase 45 — 审计清偿 Wave D（账号 / 会话 / AI 配置与审核决策）

> 承接 `docs/phase-44-audit-coverage-wave-c-spec.md` §5 的 Wave D 建议。
> 范围：`auth.py` 7 个写端点 + `ai.py` 6 个写端点。
> 本批**先定脱敏规则，再补审计**——这是与前三波最大的不同：这两域天然接触
> 口令、令牌、API Key，稍不注意就会把它们写进审计表（等于把密钥复制一份到
> 长期存储）。

## 1. 脱敏规则（先立规，再落码）

**铁律**：审计 `detail` / 事件 `reason` 只允许出现「动作 + 字段名 + 业务坐标」，
**禁止**出现口令、口令哈希、会话令牌、API Key 及其任何片段。

| 场景 | 允许记录 | 禁止记录 |
| --- | --- | --- |
| 登录 | `ip=<来源IP>`、账号 id | 口令、token |
| 改密 | `sessions_revoked=all` | 新旧口令 |
| 改号（管理员重置口令） | `password:reset`（仅标记） | 口令值 |
| AI 配置 | `api_key:changed`、`provider` | `api_key` 值 |
| 建号/删号 | `username`、`role` | 初始口令 |

敏感键清单（大小写无关，防止换名漏网）：`api_key` / `apikey` / `key` / `token` /
`secret` / `password`。

## 2. 通道选择：为什么不是 AuditLog

`AuditLog.tenant_id` 是 **NOT NULL 外键**，而登录 / 改密 / 建号发生在
**租户上下文之前**（一个账号可属多租户，或尚未被授予租户）。

→ 统一写 `GovernanceEvent`（模型注释即定义为 *append-only security event*，
`actor_user_id` 非空、`tenant_id` 可空），并可通过 Phase 44 新增的
`GET /api/governance/system/audit` 查询（`scope=system`）。

AI 审核决策（approve / reject）**有**租户上下文 → 写 `AuditLog`
（`entity_type=ai_review`），与业务域口径一致。

## 3. 处置明细（13 个端点）

### 3.1 auth.py（7/7 → GovernanceEvent）

| 端点 | action | detail |
| --- | --- | --- |
| `POST /login` | `auth.login` | `ip=...` |
| `POST /refresh` | `auth.refresh` | — |
| `POST /logout` | `auth.logout` | — |
| `POST /change-password` | `auth.password_changed` | `sessions_revoked=all` |
| `POST /users` | `auth.user_created` | `username=... role=...` |
| `PATCH /users/{id}` | `auth.user_updated` | 变更字段名白名单；口令→`password:reset` |
| `DELETE /users/{id}` | `auth.user_deleted` | `username=...` |

> `logout` 原本不解析用户（只销毁 token）：现在先按 token 查 `user_id` 再销毁，
> 使「谁登出」可追溯；查不到用户时跳过事件（保持幂等语义）。

### 3.2 ai.py（6）

| 端点 | 处置 |
| --- | --- |
| `PUT /config` | → `ai.config_updated`（GovernanceEvent，**仅字段名**，敏感键标 `<key>:changed`） |
| `POST /reviews/{id}/approve` | → `AuditLog(ai_review, approve)`，detail=`execution=...` |
| `POST /reviews/{id}/reject` | → `AuditLog(ai_review, reject)`，detail=`execution=...` |
| `POST /test` | **只读豁免**：仅读配置并探测连通性，不落库 |
| `POST /rewrite` | **只读豁免**：AI 改写，只读上下文并返回文本 |
| `POST /strategy` | **只读豁免**：AI 策略建议，只读上下文并返回值 |

## 4. 守卫修复（本轮的真实缺陷）

**传递展开**：此前守卫/盘点只展开**一层** helper。本批审计链是
`handler → _audit_account → _security_event → _event`（两级 helper），
一层展开导致 7 个已审计端点在报告中显示「零审计」——这是**判据假阴性**，
不是代码缺失。

修正：`_expand()` 递归展开本模块 helper（最多 3 层），盘点脚本同步。

同时修正 helper 可见性判定：由 `"_audit("` 精确匹配改为标识符包含
（`_audit_account` / `_audit_route` 等命名都算）。

## 5. 数字（口径）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | **143**（Wave C 的 132 + 本批 11 → 见下注） |
| 路由层未留痕 | 76 |
| 其中：服务层已审计（链路证明） | 26（Wave B 18 + Wave C 8 治理 + 2 tenant 转发） |
| 其中：治理/安全事件留痕 | 1（`tenant.deleted`，Phase 44） |
| 其中：恒 403 非写 | 2 |
| 其中：只读豁免 | 8（`plan_staleness`、`ai.test/rewrite/strategy`、`projects` 两个 parse、`matches.evaluate`） |
| **真实缺口** | **39** |

> 上表「路由层已留痕 143」含本批 10 个真正新增审计点（auth 7 + ai 的 config/approve/reject 3）
> 与 1 个由传递展开后重新计数的 `delete_tenant_api`。

## 6. 剩余真实缺口 39（Wave E 候选）

| 模块 | 数量 | 处置建议 |
| --- | --- | --- |
| `workflow.py` | 5 | 流程编排；先看是否已有 workflow 运行记录表可作证据 |
| `rbac.py` | 4 | 角色/权限写：**治理域**属性明显 → 建议并入 GovernanceEvent（与 Phase 44 口径一致），并先核对是否已被 `governance.grant_*` 覆盖 |
| `agent_execution.py` / `agents.py` | 3 / 3 | Agent 执行与确认：先核 `ExecutionPersistence` 是否已留痕 |
| `api_bid_knowledge.py` / `knowledge.py` / `knowledge_quality.py` / `knowledge_flywheel.py` | 3 / 1 / 1 / 2 | 知识入库与质量；需定「知识变更是否需要业务审计」 |
| `flywheel.py` | 3 | 飞轮编排 |
| `business_ai.py` / `capability.py` / `identity_binding.py` / `platform.py` | 2 / 2 / 2 / 2 | 平台/内部运维面，先判定是否纳入业务审计 |
| `biddoc.py` / `canonical.py` / `mcp.py` / `ops.py` / `bid_commander.py` / `bid_knowledge_center.py` | 各 1 | 单点补齐 |

**建议 Wave E**：`rbac` 4（并入治理事件，口径统一）+ `workflow` 5 + 知识系 7；
`platform`/`mcp`/`ops` 先出「是否纳入业务审计」判定再动。

## 7. 门禁

- 新增 `tests/test_phase45_auth_ai_audit.py`（7 例）：
  登录事件不含口令；续期/登出留痕；改密事件固定文案；账号 CRUD 三事件且
  **全表明文零泄露**；AI 配置提交真实密钥串后事件中不含该值；
  approve/reject 落 `AuditLog`（用桩替换 Human Gate，专注于路由层审计行为）。
- 回归：`test_login_rate_limit` / `test_password_change` / `test_session_expiry` /
  `test_governance_security` / `test_platform_provider_probe` / `test_ai_metrics` /
  `test_human_review_authorization` / `test_phase42_audit_coverage` /
  `test_phase45_auth_ai_audit` 全绿。
- 后端全量回归：**2786 例 collected，无失败**（21m37s；登录/改密/建号新增事件提交，
  本地整轮耗时由 ~19m 升至 ~21.6m，CI runner 侧单轮仍约 7-8 分钟，远低于 30 分钟 job 上限）。
- CI（push `0d68b44`）：run **40107717053** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40107716964** success。
- 前端未改动。
