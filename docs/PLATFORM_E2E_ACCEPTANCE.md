# PLATFORM_E2E_ACCEPTANCE

> 全平台端到端验收标准与当前证据。**只记录跑过的，未跑写 NOT_RUN。**
> 更新：2026-12-04 18:40 · HEAD `f41e77c`

---

## 1. 验收分层

| 层 | 内容 | 判定方式 |
|---|---|---|
| L1 单元 | pytest / vitest | 命令 + 计数 |
| L2 接口 | API 契约、租户/项目隔离 | HTTP 状态 + 响应体断言 |
| L3 持久化 | 写入后重新查询数据库 | SQL 结果对比 |
| L4 浏览器 | Chromium 真实操作 | Playwright 断言输出 |
| L5 跨模块 | 业务链跨模块联动 | 一条 JOIN 链 + 页面跳转 |

## 2. 14 模块运行时验收（L4 基础层）

命令：`node .tmp/v3/modules.js`

| 结果 | 数值 |
|---|---|
| 模块数 | 14 |
| 页面渲染成功 | **14/14** |
| 未捕获 JS 异常 | **0** |
| 模块级接口错误 | 2（导入 POST 403、治理 /members 404，均为环境权限/数据缺失） |

> 说明：渲染成功只证明"页面能打开且有事内容"，**不等于业务闭环**。闭环见 §4。

## 3. 单页闭环验收（L3+L4，已完成的）

### REPAIR-02 PricingCenter — PASS（11/11）

| 项 | 证据 |
|---|---|
| 真实数据加载 | canonical 招标 `2024-JKDWLD-W1001/…` |
| 写入持久化 | 创建版本 1→2；DB `quote_versions` 两条 |
| 服务端算价 | `calculation_digest=9f9d36131a`，净额 3600.00 |
| 刷新恢复 | reload 后新分项仍在 |
| 无假数据 | 三板块显式"暂无后端服务" |

### REPAIR-06 BidAICenter — PASS（7/7）

| 项 | 证据 |
|---|---|
| 真实案例数据 | `bid_cases` 插入 1 条 → 页面渲染该行 |
| 未中标 tab | 切换正常（空态） |
| 推荐显式未接入 | `data-testid=ai-recommend-not-wired` |
| 无旧 Mock | 断言页面不含旧 mock 文案 |
| 死按钮处理 | 3 个 disabled 且带 title 原因 |

### REPAIR-01 路由 / QualityAlerts / BidDashboard — PASS（11/11）

见 `docs/tasks/TASK-PLATFORM-INTEGRATION-REPAIR-01.md`。

## 4. 跨模块闭环（L5）

| 链路 | 状态 | 证据/缺口 |
|---|---|---|
| 项目 → 招标 → 分析 → 报价 → 交付 | **PASS（REPAIR-14）** | project 20→tender 10→analysis v8(2 items)→quote v3(1 item, 已算价)→pkg 3 FROZEN；DB 链路 4 项断言为真、无孤立记录；Chromium 11/11 |
| 招标导入 → 项目工作台 | **NEXT** | 导入页 403 已解（补 `project.write`），端到端未跑 |
| 交付成果包闭环 | **PASS** | REPAIR-13 创建→加项→冻结→导出；REPAIR-14 补：重复导出字节一致 |
| 评分 → 驾驶舱 | **PASS** | REPAIR-22：project 12 `scores` 0→18，`scores_source=score_cards_v2` |
| 飞轮 → 知识库 | **PASS** | REPAIR-24：DRAFT→待审→确认→沉淀全链路，Chromium 9/9；重复沉淀幂等 |
| 复盘 → 案例中心 | **PASS** | REPAIR-24A：won→bid_cases / lost→failure_cases，案例详情回溯源复盘（Chromium 4/4） |
| 项目工作台 → 评分策略 → 方案 | **NOT_RUN** | 未执行跨模块浏览器链路 |
| 方案 → 交付成果包 | **BLOCKED** | 无直接外键（见 DEPENDENCY_MAP D1），需业务确认 |
| AI 执行 → 确收 → 复盘 | **NOT_RUN** | `ai_executions` 无项目关联（D2） |
| 治理 → 身份/权限/审计 | **PARTIAL** | 治理中心 404（本库无治理成员） |
| 可观测性覆盖所有 API | **NOT_RUN** | 未做全链路 tracing 验证 |

## 5. 通过标准（后续任务必须满足）

1. 页面真实打开且无 JS 异常
2. 至少一条真实数据由后端返回并渲染
3. 至少一次写操作落库（可在库中查到）
4. 刷新后状态可恢复
5. 空/错/加载态存在且可触发
6. 跨租户访问返回 404/403
7. 跨项目访问不串数据
8. 前后端字段名一致
9. 无 Mock 数据残留
10. 文档同步

## 5.1 跨模块链路证据（2026-12-05 09:30）

```
biz_projects(20,'R14-E2E-084139',tenant 1)
  └─ tenders(10, biz_project_id=20, tenant 1)
       ├─ tender_analysis_versions(8, PENDING_REVIEW, 2 items)
       ├─ quote_versions(3, tenant 1, 1 item, calculation_digest 非空)
       └─ delivery_packages(3, biz_project_id=20, FROZEN, export_digest 非空)
导出: 34,838 bytes, entries=[01_basic.docx, manifest.json], 重复导出 sha256 一致
```

## 6. 当前不可宣称 COMPLETE 的原因

- 6/14 模块只做到"渲染通过"，未做写操作与刷新恢复
- 跨模块链路 0 条完整走通
- 导入、治理两个模块存在环境阻塞未解
- 项目工作台 13 分区中仍有 NotWired 占位

> 平台整体：**PARTIAL**。任何单页 PASS 不得推导平台 PASS。


## 7. REPAIR-30 总验收（2026-12-05 21:45）

| 维度 | 结果 | 证据 |
|---|---|---|
| 19 步主链路 | **PASS** | 项目 21/招标 14，31 项断言 |
| 18 模块接口 | **PASS** | 全部 200 |
| 18 路由浏览器 | **PASS** | 无 JS 异常、无 5xx |
| 项目/租户隔离 | **PASS** | 案例 0 条、403/404 |
| 持久化/重启 | **PASS** | 复盘 6 / 案例 3 / 包 4 可读 |
| 回归 | **PASS** | 54 passed |
| 并发建项 | **NOT_RUN** | — |
| DB 断连恢复 | **NOT_RUN** | — |


## 8. 2026-12-05 设计门禁说明

| 任务 | 状态 | 说明 |
|---|---|---|
| REPAIR-34A 流程持久化设计 | PASS (DESIGN_ONLY) | 设计文档 + ADR-A PROPOSED，无表/迁移 |
| REPAIR-34B 实施 | NOT_RUN | NEEDS_APPROVAL |
| REPAIR-35/36/37 | PASS (DESIGN_ONLY) | 实施未授权 |
| 案例中心失败案例标题 | PASS | 7 pytest |


## 9. REPAIR-42（2026-12-06）
| 场景 | 结果 |
|---|---|
| 401/404/422/409 真实 API | PASS（统一结构） |
| 500 脱敏 | PASS |
| 20 路由浏览器 | 20/20，0 JS 异常，0 非 2xx |
| 429 / 全量反向映射 | NOT_RUN |


## 10. REPAIR-43（2026-12-06）
| 项 | 结果 |
|---|---|
| Provider 创建/掩码/测试 | PASS（真实 HTTP） |
| 停用后阻断 | PASS |
| 未确认阻断 / 超时失败 / 重复发送拒绝 | PASS |
| 外部真实调用 | NOT_RUN |


## 11. REPAIR-44（2026-12-06）
| 场景 | 结果 |
|---|---|
| 项目 A→B→C 切换数据隔离 | PASS（5/2 条任务；交付包随项目出现） |
| 刷新恢复 | PASS |
| 直接 URL 覆盖 | PASS |
| 跨租户浏览器 | 未测（pytest 覆盖） |


## 12. REPAIR-47 综合验收（2026-12-06）
| 项 | 结果 |
|---|---|
| 20 模块浏览器 | 20/20 渲染，0 JS 异常，0 非 2xx（本轮重采） |
| 前端实际使用端点 | 41 条路径（559 方法级条目中 A=52） |
| API 处置清单 | 485 路径全量导出，A=52 / C=50 / F=1 / U=456（U 未逐条人工判定） |
| 权限矩阵 | 20 模块 × 4 身份静态推导 + 9 用例实测 |
| 429 限流 | **NOT_IMPLEMENTED**（全仓无限流实现），已出设计 |


## 13. REPAIR-48 数据完整性（2026-12-06）
| 项 | 结果 |
|---|---|
| 只读完整性审计 | 通过（0 悬空 / 0 跨租户 / 0 重复） |
| 归属缺失 | 3 条历史数据，保留 |
| 数据修复 | 未执行（无依据不猜测） |
