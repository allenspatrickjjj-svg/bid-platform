# Phase 48 — 审计清偿 Wave G（收口）：真实缺口归零

> 前置：用户「确认」Phase 47 §4 的建议分级 —— 纳入 `identity_binding` / `bid_commander` /
> `bid_knowledge_center`，并对 `platform` / `mcp` / `ops` 做判定。
> 本 Phase 把 **8 个剩余写端点全部处置**：7 处留痕 + 1 处只读豁免。

## 1. 处置明细

| 端点 | 通道 | action | detail（脱敏） |
| --- | --- | --- | --- |
| `identity_binding` bind | **GovernanceEvent** | `identity.bound` | binding id + target user；不记凭据 |
| `identity_binding` revoke | **GovernanceEvent** | `identity.revoked` | target user |
| `platform` AI 配置写入 | **GovernanceEvent** | `platform.ai_config_updated` | `kind` + 载荷**键名**（密钥本就被本路由拒绝入库） |
| `bid_commander` advisory | **AuditLog** | `commander_advisory/run` | project + command ID |
| `bid_knowledge_center` review | **AuditLog** | `knowledge_asset/review:<status>` | type + 审核人；**notes 不入审计** |
| `mcp` execute | **AuditLog** | `mcp_tool/execute` | tool 名 + execution_id；**params 不入审计** |
| `ops` backup | **GovernanceEvent** | `ops.backup` | 仅时间；**不记服务器路径** |
| `platform` test-provider | 只读豁免 | — | 探测连通性，不写配置、不落库 |

### 通道选择的依据（与前面各 Wave 一致）

- **有租户上下文的业务写** → `AuditLog`（commander / 知识审核 / MCP 工具）。
- **安全或平台级动作**（发生在租户之外或跨租户）→ `GovernanceEvent`
  （身份绑定 / 平台配置 / 备份），可从 `GET /api/governance/system/audit` 查询。

### 顺带补上的历史缺口

`bid_knowledge_center.review_knowledge_asset` 原代码留有注释
「暂时跳过 AuditEvent 创建（模型不存在，后续新增），只写日志」——
本 Phase 用既有 `AuditLog` 补齐，知识审核从此可追溯（不新建模型、不改语义）。

## 2. 最终口径（全仓写端点审计）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | **168** |
| 路由层未留痕 | 51 |
| 其中：服务层已审计（链路证明） | 30 |
| 其中：治理/安全事件留痕 | 1（`tenant.deleted`，Phase 44） |
| 其中：恒 403 非写 | 4（tenant 2 + rbac 2） |
| 其中：只读豁免（逐条登记） | 16 |
| **真实缺口** | **0** |

> 51 的逐模块构成：proposal_generation 11、external_agent 8、governance 8、rbac 4、
> tenant 4、ai 3、api_bid_knowledge 3、knowledge_flywheel 2、projects 2、workflow 2、
> business_ai 1、knowledge_quality 1、matches 1、platform 1 —— 全部有据可查，
> 边界由 `tests/test_phase42_audit_coverage.py` 的 23 模块守卫逐条锁定。

## 3. 从 Phase 42 到 Phase 48 的收敛曲线

| Phase | 范围 | 真实缺口 |
| --- | --- | --- |
| 42 | 评分/策略/方案/企业项目/开标（34） | 135 → 101 |
| 43 | 方案生成 / 外部 Agent / 派发（29） | → 72 |
| 44 | 租户/组织/资源 + 治理域（17） | → 55 |
| 45 | 账号/会话 + AI 配置（13，脱敏规） | → 39 |
| 46 | 工作流 / RAG / RBAC（16） | → 23 |
| 47 | Agent / 飞轮 / 业务 AI / 能力库 / 解析 / 规格（21） | → 8 |
| 48 | 身份绑定 / 平台配置 / Commander / 知识审核 / MCP / 备份（8） | **→ 0** |

## 4. 残留风险与观察项（不掩盖）

1. **6 个知识系端点仍不落库**（Phase 46 已登记）：反馈 / 经验 / 评估结果无持久化 →
   属功能缺口，不是审计缺口。一旦改为落库，守卫会强制补审计（豁免同时失效）。
2. **只读豁免依赖「当前实现无 db 写」**：守卫对每条豁免断言「函数体无 db 写」，
   但不能防止服务层在未来偷偷写库 → 已用注释与 ACTION 提示约束，属可接受残余风险。
3. **`biddoc` 无租户上下文时跳过审计**（Phase 47 决策）：宁可留缺口+告警，
   也不写错租户；该路径在正常 legacy 请求中上下文齐备。

## 5. 门禁

- 新增 `tests/test_phase48_wave_g_audit.py`（2 例）：平台配置审计含 `kind`/键名
  但不含密钥片段；备份审计不泄露 `/srv` 路径。
- 回归：`identity_binding`(+http) / `mcp`(+launcher_auth) / `ops` / `platform_console` /
  `platform_provider_probe` / `bid_commander_api` / `knowledge_center_phase5` /
  `phase42_audit_coverage` / `phase48_wave_g_audit` 全绿。
- 后端全量回归：**2822 例 collected，无失败**（24m55s）。
- CI（push `d0af4eb`）：run **40170339354** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40170339370** success。
- 前端未改动。
