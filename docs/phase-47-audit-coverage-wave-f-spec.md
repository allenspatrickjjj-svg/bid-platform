# Phase 47 — 审计清偿 Wave F（Agent / 飞轮 / 业务 AI / 能力库 / 解析 / 产品规格）

> 范围：`agent_execution` 3 + `agents` 3 + `flywheel` 3 + `business_ai` 2 +
> `capability` 2 + `biddoc` 1 + `canonical` 1（本批 21 条路由，20 处需审计 + 1 只读豁免）。

## 1. 处置明细（全部脱敏：只记坐标/统计）

| 模块 | action | detail 内容 |
| --- | --- | --- |
| `agent_execution` | `execute` / `approve` / `reject` | agent + project（批准/驳回另记 `by=<用户名>`）；**不记任务输入与驳回评语** |
| `agents` | `chat` / `issue` / `execute` | agent、tool 名、confirmation_id；**不记对话内容与工具参数** |
| `flywheel` | `run` / `deposit` / `deposit_final` | 返回体键名 / tender / solution；**不记语料** |
| `business_ai` | `execute` | `execution=<id>`；`context-preview` 为 Phase 37.2 明示只读预览 → 豁免 |
| `capability` | `create` / `generate_from_capabilities` | 能力名称 / strategy + enterprise |
| `biddoc` | `analyze` | `name` + `engine`；**不记原文** |
| `canonical` | `create`（`canonical_product_spec`） | `product=<id>`；**不记规格值** |

### 身份可见性

`flywheel` 的 `run`/`deposit` 与 `capability` 两条此前没有会话身份参数 →
补 `user=Depends(get_optional_current_user)`（内部非 HTTP 调用不受影响），
使 `user_id` 可追溯；`biddoc` 在**租户上下文缺失时不伪造租户**，跳过审计并
`warning` 记录（宁可留缺口，也不把审计写到错误租户）。

## 2. 本批踩到的事故（已修复，记录以免重犯）

1. **文件被截断**：脚本里写了
   `open(path,'w').write(open(path).read())` —— 打开写模式先截断，再读同一路径
   得到空串，`capability.py` 被清空为 0 字节。处置：`git show HEAD:...` 恢复 →
   重新实施。**教训**：读写同一文件必须「先读进内存变量，再单独写」。
2. **多行签名替换未命中**：`flywheel` 的函数签名是一行一个参数，单行精确匹配
   失败 → 审计里引用 `user` 造成 `NameError`（回归暴露）。改为按函数体定位插入。
3. **复用既有 helper 的签名差异**：`canonical.py` 早已有
   `_audit(db, tenant_id, *, action, principal, ...)`，新调用按新 helper 的
   位置参数传 `user` → `TypeError`。改为沿用既有签名（`principal=` 关键字）。

## 3. 数字（口径）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | **161**（Wave E 的 147 + 本批 14 个新增审计点） |
| 路由层未留痕 | 58 |
| 其中已解释 | 50（服务层链路 36 / 治理事件 1 / 恒 403 4 / 只读豁免 9） |
| **真实缺口** | **8** |

> 逐模块解释求和（50）：proposal_generation 11（10 服务层 + 1 只读）、
> external_agent 8（服务层）、governance 8（服务层）、rbac 4（2+2）、tenant 4（2+2）、
> ai 3（只读）、api_bid_knowledge 3（只读）、knowledge_flywheel 2（只读）、
> projects 2（只读）、workflow 2（只读）、business_ai 1（只读）、
> knowledge_quality 1（只读）、matches 1（只读）。

## 4. 剩余 8 个 —— 需要「是否纳入业务审计」的判定（不由我单方决定）

| 模块 | 数量 | 性质 |
| --- | --- | --- |
| `platform.py` | 2 | 平台运维/诊断面 |
| `identity_binding.py` | 2 | 身份绑定（**我建议纳入**：安全相关，走 GovernanceEvent，与 auth 同通道） |
| `mcp.py` | 1 | MCP 工具注册/调用 |
| `ops.py` | 1 | 运维动作 |
| `bid_commander.py` | 1 | 作战指挥台写操作 |
| `bid_knowledge_center.py` | 1 | 知识中心写操作 |

**建议**：`identity_binding` 2 + `bid_commander` 1 + `bid_knowledge_center` 1 直接纳入
（业务可感知或安全相关）；`platform` / `mcp` / `ops` 4 个建议先明确「是否属于运维面、
是否需要业务审计」再决定补或写入白名单。**这需要你确认口径**，我不单方落定。

## 5. 门禁

- 新增 `tests/test_phase47_wave_f_audit.py`（2 例）：能力登记审计含名称、
  **不含规格值**；Agent 驳回审计**不含主观评语**。
- `canonical` 规格写入需完整 `product.write` RBAC 装配，运行期用例成本过高 →
  该路径由静态守卫覆盖（已在测试文件内注明原因，非静默跳过）。
- 回归：`flywheel_rest` / `phase32_canonical` / `capability`(+api) / `agent_executor` /
  `agent_confirmation` / `agent_console` / `agent_runtime` / `flywheel` / `demo_flywheel` /
  `business_ai_launcher` / `phase37_business_ai` / `result_canonical_chain` /
  `phase42_audit_coverage` / `phase47_wave_f_audit` 全绿。
- 后端全量回归：**2813 例 collected，无失败**（21m11s）。
- CI（push `6aad617`）：run **40166364068** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40166364065** success。
- 前端未改动。
