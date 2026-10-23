# Phase 38 — 项目时间控制 + 提醒/通知基础设施（实施记录）

> 权威 spec：`docs/phase-31-v1.2-product-gap-discovery.md` §Phase 38（P1）
> 目标：建立 ProjectMilestone + Reminder，覆盖投标全过程时间节点与主动提醒。
> 验收：可由 `bid_deadline` 倒排各里程碑并主动提醒；计划 vs 实际可视。

## 1. 交付切片

| 切片 | 内容 | 提交 |
| --- | --- | --- |
| 38.1 | `project_milestones` / `reminders` 持久化 + 迁移 `140001` + RBAC 四点 | `20ea463` |
| 38.2 | 倒排计划服务 `milestone_service.backplan`（纯函数 + 幂等语义） | `7e774fd` |
| 38.3 | 里程碑 HTTP 面（6 端点）+ main 接线 | `dd8d22f` |
| 38.4 | 提醒服务 + 到期扫描（后台循环 + 手动触发端点） | `08afe71` |
| 38.5 | 项目时间控制台前端（`/timeline`）+ 纯函数层 | `0ed9ee4` |

## 2. 数据模型

### 2.1 `project_milestones`（七类节点）

- `milestone_type ∈ {finalize, print, package, depart, arrive, upload, submit}`
  —— 库层 `CheckConstraint` 兜底，服务层再做前置校验。
- `planned_at` / `actual_at`：文本时间 `YYYY-MM-DD HH:MM`（与 `tenders.bid_deadline`
  全库同格式，避免方言差异）；`actual_at` **只能**由 `complete` 端点服务端写入。
- `buffer_minutes`：该节点相对**后继节点**的预留提前量（分钟，非负）。
- spec 要求的 metadata（地点/交通/住宿/CA-UKey）落为四个显式列
  `location / transport / lodging / ca_ukey`（可检索、可审计，非 JSON blob）。
- `status ∈ {pending, done, missed, cancelled}`；`tenant_id` NOT NULL。
- 索引：`(tenant_id, tender_id)`、`(tenant_id, biz_project_id)`。

### 2.2 `reminders`（站内提醒）

- `remind_at`：**绝对触发时间**（落库时由 `planned_at − lead_minutes` 折算或显式给定）；
  扫描只比较该列，口径单一、可复算。
- `channel` 仅 `in_app`（spec Non-goals：不接外部邮件/短信），库层 CheckConstraint 固化。
- `status ∈ {pending, sent, cancelled, dismissed}`；扫描只推进 `pending → sent`。
- 索引：`(tenant_id, status, remind_at)`、`(tenant_id, milestone_id)`。

### 2.3 迁移

`140001_project_milestones_reminders.py`，`down_revision = '139011'`（当前主链 head），
复用 139011 的 `_has_table` / `_has_index` 幂等模板：legacy 库若已被
`Base.metadata.create_all` 建表（`init_db` 的 stamped 分支），upgrade 跳过 DDL 不丢数据。
业务表数 **125 → 127**（`tests/test_alembic_migration.py::EXPECTED_HEAD_TABLES` 已同步；
`pg_smoke.py` 为下限断言不受影响）。

## 3. 倒排语义（核心不变量）

```
planned[submit] = bid_deadline（或显式 anchor）
planned[m_i]    = planned[m_{i+1}] − buffer_minutes[m_i]
```

默认余量（分钟）：finalize 2880 → print 480 → package 240 → depart 180 → arrive 120
→ upload 60 → submit 0（合计约 2.75 天）。可逐项 `buffer_overrides` 覆盖。

不变量：

1. **确定性**：`compute_backplan` 为纯函数（不读当前时间、无随机），同输入字节级同输出。
2. **默认不覆盖**：已存在节点时 `backplan` 不改写（`replanned=false`），防止定时任务
   或重复点击冲掉人工调整。
3. **重算保留历史**：`replan=true` 只重排 `pending/missed`；`done/cancelled` 作为
   历史证据保持原计划时间（`skipped` 计数）。
4. **缺失锚点 fail closed**：`bid_deadline` 缺失/非法 → 400，不猜测时间。

## 4. 状态机

| 迁移 | 触发 | 约束 |
| --- | --- | --- |
| `pending/missed → done` | `POST /api/milestones/{id}/complete` | `actual_at` 服务端写入；二次完成 409 |
| `pending/missed → cancelled` | `POST /api/milestones/{id}/cancel` | `done` 不可取消 |
| `pending → sent` | 扫描（后台循环 / `POST /api/reminders/scan`） | 幂等，只发一次 |
| `pending/sent → dismissed` | `POST /api/reminders/{id}/dismiss` | 已取消/已忽略不可再忽略 |
| `pending → cancelled` | `POST /api/reminders/{id}/cancel` | `sent` 不可取消（已发生） |
| `pending → missed` | `mark_overdue_milestones` | 仅 `planned_at <= now AND actual_at IS NULL`；missed 仍可事后完成 |

`PATCH /api/milestones/{id}` **显式拒绝** `status` / `actual_at` 字段（400），
杜绝绕过状态机的"直接置完成"。

## 5. 权限（RBAC 四点）

| 权限点 | 语义 |
| --- | --- |
| `milestone.read` | 查看里程碑与倒排计划（计划 vs 实际） |
| `milestone.write` | 建/改节点、完成回填、重算倒排 |
| `reminder.read` | 查看提醒与站内通知 |
| `reminder.write` | 建/取消/忽略提醒、触发扫描 |

四点均为租户作用域（非 `SYSTEM_ONLY_PERMISSIONS`），已并入
`BIZ_ADMIN_PERMISSIONS` 最小授权集，`provision_tenant_business_admin` 幂等授予。

## 6. HTTP 面

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/milestones` | milestone.write | 建节点（`created_by` 服务端派生） |
| GET | `/api/milestones?tender_id=` | milestone.read | 按招标/项目列举（计划时间升序） |
| PATCH | `/api/milestones/{id}` | milestone.write | 改计划/余量/随行信息 |
| POST | `/api/milestones/{id}/complete` | milestone.write | 回填实际完成时间 |
| POST | `/api/milestones/{id}/cancel` | milestone.write | 取消节点 |
| POST | `/api/milestones/backplan` | milestone.write | 倒排（`replan` 显式重排） |
| POST | `/api/reminders` | reminder.write | 建提醒（`remind_at` 或 `lead_minutes`） |
| GET | `/api/reminders` | reminder.read | 通知面板数据源 |
| POST | `/api/reminders/scan` | reminder.write | 手动触发本租户扫描 |
| POST | `/api/reminders/{id}/cancel` | reminder.write | 取消提醒 |
| POST | `/api/reminders/{id}/dismiss` | reminder.write | 忽略/已读 |

安全口径与 `commercial.py` / `analysis.py` 一致：`resolve_tenant_for_user`
（`X-Tenant-ID` 为选择项，请求体 `tenant_id` 亦只能是选择项）→
`resolve_principal`（Identity Bridge）→ `has_permission`；
跨租户资源一律 **404**（不泄露存在性）、权限不足 403、生命周期冲突 409、参数非法 400。
全部写操作落 `audit_logs`（create/update/complete/cancel/backplan/scan/dismiss）。

## 7. 调度

- 后台循环：`main.py::_reminder_scan_loop`，默认 60s
  （`BID_REMINDER_SCAN_INTERVAL_SECONDS` 调整，`BID_REMINDER_SCAN_DISABLED=1` 关闭）。
  首个 tick 在 interval 之后执行，避免与启动期迁移/种子写入竞争；
  单次失败仅 warning + rollback，不终止循环。
- 手动触发：`POST /api/reminders/scan`（可传 `now` 便于确定性验收）。
- 测试进程由 `tests/conftest.py` 显式关闭后台循环以保证确定性；扫描语义由
  服务层用例（幂等/租户隔离/边界）与端点用例覆盖。

## 8. 前端

- 路由 `/timeline`（侧边栏「投标作战域 → 项目时间控制台」）。
- 面板：招标选择 → 生成/重算倒排 → 节点链路表（计划/实际/偏差/余量/状态色）
  → 站内提醒面板（创建「提前 1 天 / 2 小时」、取消、忽略、立即扫描）。
- 红线：前端零时间推算（`planned_at` 全部读服务端）；不提供直接改状态入口；
  重算走 `window.confirm` 二次确认。
- TD-13：零内联样式，全部为 `styles.css` 的 `tl-*` 语义类。

## 9. 门禁证据

- 后端聚焦：`tests/test_phase38_milestones.py` — 86 passed（模型约束/迁移双向与幂等/
  零漂移/倒排确定性/RBAC/HTTP 401·403·404·409·400/扫描幂等/审计）。
- 迁移：`tests/test_alembic_migration.py` + `tests/test_rbac.py` — 30 passed（127 表零漂移）。
- 前端：`tsc --noEmit` 0 错；`vitest run` 295 passed（含 `timeline.test.ts` 15 例与
  `design-system` 守卫）；`vite build` 成功。
- 后端全量回归与 CI 逐 job 结论见收口提交说明。
