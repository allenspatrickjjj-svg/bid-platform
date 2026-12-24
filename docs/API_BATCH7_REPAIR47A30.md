# REPAIR-47A-30A 审批材料 — `projects.py` 开标结果两处审计事务缺陷

- 状态：**DESIGN_COMPLETE / NEEDS_APPROVAL**
- 阶段：DESIGN_ONLY / READ_ONLY（**未修改任何源文件、测试文件、数据库、迁移**）
- 日期：2026-12-08
- 基线：HEAD `f41e77c`（master）· staged 0 · dirty 350（tracked 110）
- 目标：`backend/routers/projects.py::create_opening_record` / `delete_opening_record`
- 前序：`REPAIR-47A-29`（全仓审计普查时由 R5 抓出，登记为 `REPAIR-47A-30 = NEEDS_APPROVAL`）

---

## 0. 结论速览

| # | 结论 | 证据强度 |
|---|---|---|
| 1 | 两处确为「业务 `db.commit()` → `audit_write()`（默认 `commit=True`）」，两次提交 | **已验证**（逐行读码 + R5 命中） |
| 2 | `audit_write` 支持 `commit=False`（转发 `record_audit`，内部 `db.flush()`），无独立 Session | **已验证**（读助手源码） |
| 3 | 两函数**均无 try/except** → 审计失败直接抛 500，业务不回滚 | **已验证** |
| 4 | **连带发现（比事务顺序更严重）**：`audit_logs.project_id` 外键指向 `biz_projects.id`，本路由传的是 **legacy `projects.id`** → 在开启外键的库上审计写入会 FK 违例 | **已验证（DDL + id 集合）**，PG 侧未实跑（本阶段禁写库） |
| 5 | 本地库实测：legacy `projects` ids = {1..6}，canonical `biz_projects` ids = {1,2} → **4/6 的 legacy id 在 canonical 无父行** | **已验证**（只读 `mode=ro` 查询） |
| 6 | 该功能在本地**从未被真实执行**：`bid_opening_records` = 0 行、`audit_logs` 中 `entity_type='bid_opening_record'` = 0 行 | **已验证** |
| 7 | 应用连接**强制外键**（`database.py:55-61` 对 SQLite 也设 `PRAGMA foreign_keys=ON`），SQLite 不能当作「外键不生效」的挡箭牌 | **已验证** |
| 8 | 最小修复（仅调整事务顺序）**可独立实施**：端点现状本已 500，修复只把「500 + 孤儿行」变成「500 + 零写入」 | **推论（基于 1/3/4/5/7）** |

**必须由授权方裁决的一项**：`audit_logs.project_id` 应写什么（见 §7 方案 B）。**不裁决也能实施方案 A**，但 `create` 在 id 不一致的项目上仍会 500（今天也一样，只是今天还会留下孤儿行）。

---

## 1. 基线真实记录（2026-12-08 09:2x 实测）

| 项 | 值 |
|---|---|
| HEAD | `f41e77c`（`ops(prod): keep overlay at deployed 1.6.3 until 1.6.4 image builds`） |
| 分支 | `master` |
| staged | **0** |
| dirty 总数 | **350**（其中 tracked 110、untracked 240） |
| `projects.py` numstat | **164 / 13**（与 12-07 记录一致，未漂移） |
| `projects.py` mtime | **2026-12-05 20:00:27**（三天前，非本任务产生） |
| `projects.py` size | 28872 bytes / 634 行 |

**WIP hunk 精确范围**（`git diff -U0` 换算，工作树坐标）：

| # | HEAD 范围 | 工作树范围 |
|---|---|---|
| 1 | 120-119（纯插入） | 121-129 |
| 2 | 122-134 | 131-176 |
| 3 | 166-165（纯插入） | 209-314 |
| 4 | 178-177（纯插入） | 327-329 |

→ WIP 触及的最大行号为 **329**；两个目标函数在 **513 / 553**，**间隔 183 行，零重叠**。
WIP 新增内容只包含一个嵌套助手 `def _sig(key, label, value, source, note="")` 与 `project_dashboard` 内部逻辑；
164 行新增中**没有任何一行**包含 `audit` / `commit` / `opening` 关键字（grep 实测 0 命中）→ 语义上也不重叠。

**行号双口径（必须区分，否则会改错位置）**：

| 口径 | `create_opening_record` | `delete_opening_record` |
|---|---|---|
| 工作树（守卫/普查实际运行） | def **513**，commit **539**，audit **543** | def **553**，commit **577**，audit **579** |
| `HEAD:backend/routers/projects.py` | def **362**，commit **388**，audit **392** | def **402**，commit **426**，audit **428** |

> 订正：12-07 登记时写「create commit 540」，实测为 **539**（`db.refresh` 在 540）。偏差 1 行，已在此更正。

---

## 2. 逐行证据

### 2.1 `create_opening_record`（工作树 512-549）

| 行 | 代码 | 作用 |
|---|---|---|
| 512 | `@router.post("/{project_id}/opening-records")` | 路由注册 |
| 516-518 | `db=Depends(get_db)` / `tenant_id=Depends(require_legacy_tenant)` / `user=Depends(require_password_current)` | 依赖注入 |
| 524-526 | `name` 空校验 → `HTTPException(400)` | 唯一前置失败分支 |
| 528-537 | `row = BidOpeningRecord(...)` | 构造业务行（**未 flush**） |
| 538 | `db.add(row)` | 加入会话，未落库 |
| **539** | **`db.commit()`** | **① 业务提交完成** |
| 540 | `db.refresh(row)` | 读回 `recorded_at` 等 Python 默认值 |
| 542 | `from audit_ops import audit_write, principal_of` | 延迟导入 |
| **543-547** | **`audit_write(db, tenant_id, ..., project_id=project_id, detail=...)`** | **② 审计写入，`commit` 未传 → 默认 `True` → 再提交一次** |
| 548 | `rows = _opening_rows(db, tenant_id, project_id, payload.tender_id)` | 只读查询 |
| 549 | `return {"record": serialize(row), "stats": _opening_stats(rows)}` | 返回 |

**无 try/except**（513-549 全文无 `try`）→ 审计抛错时直接冒泡为 500。
**无外部副作用**（无 HTTP 调用、无文件 IO、无任务派发、无计费）。

### 2.2 `delete_opening_record`（工作树 552-583）

| 行 | 代码 | 作用 |
|---|---|---|
| 568 | `_require_project_permission(db, user, tenant_id, "bid.result")` | 权限门禁（**内部无 commit**，已核） |
| 570-573 | `db.query(BidOpeningRecord).filter(id/tenant_id/project_id).first()` | 租户 + 项目双重隔离 |
| 574-575 | 未命中 → `HTTPException(404)` | 隔离语义 |
| 576 | `db.delete(row)` | 标记删除，未落库 |
| **577** | **`db.commit()`** | **① 删除提交完成** |
| 578 | `from audit_ops import audit_write, principal_of` | 延迟导入 |
| **579-582** | **`audit_write(..., entity_id=record_id, project_id=project_id)`** | **② 审计写入，默认 `True` → 再提交一次** |
| 583 | `return {"success": True, "record_id": record_id}` | 返回 |

**无 try/except**；**无外部副作用**。
`entity_id` 用路径参数 `record_id`，**不依赖 flush 取 id**。

### 2.3 守卫命中（`backend/tests/audit_guard.py` 实跑）

```
create_opening_record:543  kind=audit_entry_self_commits  detail=audit_write() 未传 commit=False
delete_opening_record:579  kind=audit_entry_self_commits  detail=audit_write() 未传 commit=False
R1 in this file: []          # R1 结构性看不到（入口名不含 audit_write）
```

---

## 3. 事务语义核查（读助手源码，不看调用位置）

### 3.1 调用链

```
audit_write(db, tenant_id, ..., commit: bool = True)          # audit_ops.py:32-55
  └─ 直接 return record_audit(db, tenant_id, ..., commit=commit)   # 转发，无自己的 Session
       └─ record_audit(db, tenant_id, ..., commit: bool = True)    # observability.py:185-201
            get_tenant(db, tenant_id)        # 前置校验，租户不存在即抛
            log = AuditLog(...)
            db.add(log)
            if commit:  db.commit(); db.refresh(log)     # ← 提交整个 Session
            else:       db.flush()                       # ← 只 flush，交调用方提交
```

### 3.2 结论（逐项回答指令 §三）

| 问题 | 结论 |
|---|---|
| 业务数据在哪一步 flush | 现状：**没有显式 flush**；`db.add` 后由 `db.commit()` 一并 flush+提交 |
| 业务数据在哪一步 commit | create **539** / delete **577** |
| `audit_write` 完整实现 | `audit_ops.py:32-55`，延迟导入 `observability.record_audit`，仅转发参数 |
| 是否默认 `commit=True` | **是**（`audit_write` 与 `record_audit` 两层都是 `commit: bool = True`） |
| 是否支持 `commit=False` | **是**，且 `commit=False` 时内部执行 `db.flush()`（不是空操作） |
| 审计失败时业务是否已提交 | **是**。create 的业务行已落库；delete 的删除已生效 |
| 是否存在外部副作用 | **无**（两函数均无 HTTP/IO/任务/计费） |
| 异常处理是否伪装成功 | **不会伪装成功**，但也**不会回滚**：审计异常冒泡 → 500，业务已提交 |
| 是否创建独立 Session / 事务 | **否**。全程使用入参 `db`，与业务同一 Session |

### 3.3 会话生命周期（决定失败语义的关键）

`database.py:67-72`：
```python
def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()
```
**无显式 rollback**，但 `close()` 会丢弃未提交事务（隐式回滚）。这决定了：一旦把提交推迟到最后，
「审计失败 → 业务不落库」在本项目里**天然成立**，无需额外写 rollback 代码。

`SessionLocal = sessionmaker(autocommit=False, autoflush=False, ...)` → **autoflush 关闭**，
所以 `db.flush()` 必须显式调用（`create` 取 id 时尤其如此）。

---

## 4. 连带发现：`audit_logs.project_id` 的跨平面外键不匹配

> 这一条与「事务顺序」独立，但会决定修复后端点是否真的可用，必须在审批时一并裁决。

### 4.1 事实

| 表 | 列 | 外键靶 | 证据 |
|---|---|---|---|
| `bid_opening_records` | `project_id` | **`projects.id`**（legacy） | 模型 `models.py:2755` + 实际 DDL |
| `audit_logs` | `project_id` | **`biz_projects.id`**（canonical） | 模型 `models.py:1478` + 基线迁移 `c7b88dfaf62e:377` + 实际 DDL |

本路由的 `project_id` 来自路径参数 `/api/projects/{project_id}/...`，即 **legacy 项目 id**，
而它被原样传给 `audit_write(project_id=project_id)` → 写进一个指向 `biz_projects` 的列。

### 4.2 只读实测（`sqlite3` 以 `mode=ro` 打开开发库，任何写操作会直接报错）

```
projects:          rows = 6   ids = [1,2,3,4,5,6]
biz_projects:      rows = 2   ids = [1,2]
legacy NOT in canon: [3,4,5,6]      ← 4/6 无 canonical 父行
bid_opening_records: 0 行
audit_logs where entity_type='bid_opening_record': 0 行
```

### 4.3 外键是否真的生效

`database.py:55-61` 对 SQLite 也注册了 `PRAGMA foreign_keys=ON`（注释原文：
"Enforce SQLite FKs on application connections, not only in PostgreSQL"）。
→ **SQLite 与 PostgreSQL 都强制外键**，不存在「SQLite 侥幸通过」的余地。

### 4.4 推论（明确标注强度）

对 `project_id ∈ {3,4,5,6}` 的项目，**在现状下**：
1. `db.commit()` 成功 → 业务行已落库；
2. `audit_write` 的 INSERT 违反 `audit_logs.project_id → biz_projects.id` → `IntegrityError`；
3. 端点返回 **500**，业务行**留在库里且无审计**；
4. 客户端重试 → 再落一行，再 500 → **重复开标记录**。

**这解释了为什么 R5 不是「理论风险」**：该路径在这些项目上本就不通，只是没人用过（0 行数据）。
**未做**：未连接 PostgreSQL 实跑（本阶段禁止写库、禁止 Docker 操作）。上述 1-4 是
「声明 DDL + id 集合差 + 外键强制」的**推论**，实施阶段必须在隔离 PG 实例上用真实事务复核。

> 与迁移 `144005`（D-15）记载的是同一类问题：那里是 `context_cache.project_id` 指向 legacy
> 导致 canonical 租户写路径「因 FK 不可达而恒失败」。此处是 `audit_logs.project_id` 指向 canonical
> 而调用方给 legacy —— 方向相反，失效机理相同。

### 4.5 影响面收敛（不是系统性问题）

AST 统计：全仓只有 **12** 个审计调用传 `project_id` —— `v11.py` 9 处、`projects.py` 2 处、
`audit_ops.py` 1 处（助手转发）。**绝大多数审计调用不传 `project_id`**，因此该缺陷局限于这两处
（`v11.py` 9 处同风险，但属 D5/E 类，不在本任务范围）。

---

## 5. 调用链与影响面

| 项 | 结论 | 证据 |
|---|---|---|
| 生产调用路径 | `POST /api/projects/{project_id}/opening-records`、`DELETE /api/projects/{project_id}/opening-records/{record_id}` | `router = APIRouter(prefix="/api/projects")`；`main.py:344` PROTECTED、`main.py:423` LEGACY_ROUTERS |
| 服务层调用方 | **无**。全仓 `grep create_opening_record\|delete_opening_record`（排除自身）0 命中 | 已验证 |
| 其他写入点 | **唯一**。`BidOpeningRecord(` 仅在 `projects.py:528` 出现 | 已验证 |
| 是否依赖当前提交顺序 | **否**。`_opening_rows` 是同一 Session 的只读查询，且位于提交之后；响应体只用 `row`（已 refresh）与 `record_id` | 已验证 |
| 前端消费方 | `frontend/src/api.js:427/429`（create/delete），只读状态码与 body | 已验证 |
| 现有测试 | `test_f2_08_opening_record_delete_authorization.py`（8 处引用，7 个用例）、`test_opening_records_analysis.py`（4 处引用，7 个用例） | 已验证 |
| 测试覆盖缺口 | **无任何用例断言审计行**（两文件均无 `audit` 断言，也无 `audit_write` monkeypatch）→ 本次缺陷零覆盖 | 已验证 |
| 是否影响其他项目接口 | **否**。改动仅限两函数内部提交时机，响应结构不变 | 已验证 |

---

## 6. 现状失败场景汇总

| 场景 | 现状行为 | 后果 |
|---|---|---|
| 正常（审计成功） | 业务 commit → 审计 commit，两次事务 | 数据正确，但审计与业务不原子 |
| 审计失败（create） | 500，业务行已提交，审计缺失 | **孤儿行 + 重试重复** |
| 审计失败（delete） | 500，删除已生效，审计缺失 | **不可逆的无痕删除**（比 create 更严重） |
| 提交失败（第二次，即审计 commit） | 业务已提交，审计未提交 | 同上 |
| FK 违例（project_id ∉ biz_projects） | 500，业务行已提交 | **确定性触发**，非罕见故障 |

---

## 7. 最小修复方案（diff 草案，**未应用**）

### 7.1 方案 A — 事务顺序（本任务授权范围，建议先批）

原则与 `REPAIR-47A-29` 一致：**审计与业务同一次提交**；但按本模块真实语义落地 ——
本模块助手是 `audit_write`（不是 `record_audit`），`commit=False` 时内部 `flush()`。

**A-1 `create_opening_record`（工作树 538-540、542-547 → 重排）**

```diff
     db.add(row)
-    db.commit()
-    db.refresh(row)
+    db.flush()                      # 取数据库生成的 id；不结束事务（不提前提交）
     # Phase 42：开标结果属业务写（竞争分析数据源）→ 审计留痕
     from audit_ops import audit_write, principal_of
     audit_write(db, tenant_id, entity_type="bid_opening_record",
                 action="create", entity_id=row.id,
                 principal=principal_of(db, tenant_id, user),
                 project_id=project_id,
-                detail=f"competitor={row.competitor_name} self={row.is_self}")
+                detail=f"competitor={row.competitor_name} self={row.is_self}",
+                commit=False)
+    db.commit()                     # 业务 + 审计：同一次提交
+    db.refresh(row)
     rows = _opening_rows(db, tenant_id, project_id, payload.tender_id)
     return {"record": serialize(row), "stats": _opening_stats(rows)}
```

**A-2 `delete_opening_record`（工作树 576-583）**

```diff
     db.delete(row)
-    db.commit()
     from audit_ops import audit_write, principal_of
     audit_write(db, tenant_id, entity_type="bid_opening_record",
                 action="delete", entity_id=record_id,
                 principal=principal_of(db, tenant_id, user),
-                project_id=project_id)
+                project_id=project_id,
+                commit=False)
+    db.commit()                     # 删除 + 审计：同一次提交
     return {"success": True, "record_id": record_id}
```

**逐项回答指令 §四**

| 问题 | create | delete |
|---|---|---|
| 当前事务顺序 | add → **commit** → refresh → audit（自提交） | delete → **commit** → audit（自提交） |
| 当前失败场景 | 审计失败 → 500 + 孤儿行；重试重复 | 审计失败 → 500 + 删除无痕，**不可恢复** |
| 建议事务顺序 | add → **flush** → audit(`commit=False`) → **commit** → refresh | delete → audit(`commit=False`) → **commit** |
| 是否需要 `flush()` 取 ID | **需要**（`entity_id=row.id` 依赖自增主键；不得为取 id 提前提交） | **不需要**（`entity_id=record_id` 来自路径参数） |
| 是否需要 `audit_write(commit=False)` | **需要** | **需要** |
| 异常回滚行为 | 审计抛错 → `get_db` 的 `close()` 丢弃未提交事务 → 业务与审计都不落库 | 同左 → 删除被撤销 |
| 兼容性风险 | 响应体不变；happy path 由 2 次提交变 1 次；`_opening_rows` 仍在提交后执行 | 同左；`db.delete` 的 DELETE 语句由 `record_audit` 内 `flush()` 触发，仍在同一事务 |

**为什么 A 可以独立实施（不依赖 B）**：现状在 FK 不匹配的项目上**已经是 500**。
A 不改变状态码，只把「500 + 孤儿行」变成「500 + 零写入」——严格更优，不引入新失败模式。

### 7.2 方案 B — `audit_logs.project_id` 语义（**需单独裁决**）

三个选项，均**不在本阶段实施**：

| 选项 | 做法 | 优点 | 代价 |
|---|---|---|---|
| **B1**（最小） | 审计不传 `project_id`（传 `None`），把项目 id 写进 `detail` | 零映射依赖、立即消除 FK 违例、`entity_type`+`entity_id` 仍可定位 | 失去 `audit_logs.project_id` 上的结构化归属（按项目筛审计会漏这两类） |
| **B2**（最正确） | 用 `canonical_bridge.resolve_canonical(db, tenant_id, legacy_type, project_id)` 取 canonical id，未映射则 `None` | 保留归属且不违外键；复用既有桥表（不猜 id） | 需先核实 `legacy_type`/`canonical_type` 的**实际取值**（不得猜），且多一次查询 |
| **B3**（不建议） | 把 `audit_logs.project_id` 外键改指 `projects.id` | 与 legacy 路由自洽 | **改 schema + 迁移**，且会破坏 canonical 侧既有写入，本阶段明令禁止 |

**建议**：A 与 B 分开批。A 单独批可立即消除「孤儿行/无痕删除」；B 需先做一次只读核验
（桥表中 project 的 `legacy_type`/`canonical_type` 实际值、以及生产库两平面的 id 交集），
再决定 B1 还是 B2。

---

## 8. 测试计划（实施阶段执行，本阶段不写测试文件）

### 8.1 新增用例（`backend/tests/test_repair47a30_opening_record_audit_atomicity.py`）

| # | 用例 | 断言（**独立连接读库**，不看状态码单独下结论） |
|---|---|---|
| 1 | create 正常 | 200；业务 1 行；审计 1 行；`audit.entity_id == row.id`；`action='create'` |
| 2 | create 审计失败注入 | 500；业务 **0** 行；审计 **0** 行（现状为 1 行） |
| 3 | create 提交失败注入 | 500；业务 0 行；审计 0 行 |
| 4 | create 重试（审计先失败后成功） | 最终业务 **1** 行、审计 **1** 行（不产生重复） |
| 5 | create 的 FK 场景（legacy id 无 canonical 父） | 按 B 的裁决断言：B1/B2 → 200 且审计 `project_id IS NULL`；仅 A → 500 且业务 0 行 |
| 6 | delete 正常 | 200；业务行消失；审计 1 行（`action='delete'`, `entity_id=record_id`） |
| 7 | delete 审计失败注入 | 500；**业务行仍存在**；审计 0 行（现状为行已删除） |
| 8 | delete 提交失败注入 | 500；业务行仍存在 |
| 9 | delete 重试（审计先失败后成功） | 最终行消失、审计 1 行 |
| 10 | 守卫：`projects.py` 的 R5 == 0 且 R1 == 0 | 直接对文件跑 `audit_guard` |
| 11 | 守卫负向控制 | 把 `db.commit()` 移回审计前 → R5 仍命中（证明规则在岗，非靠删除规则变绿） |
| 12 | 权限语义不退化 | 复用 `test_f2_08` 的 7 例（403/404 分支） |

### 8.2 双后端

| 后端 | 要求 |
|---|---|
| SQLite | 临时文件库；**必须开 `PRAGMA foreign_keys=ON`**（与 `database.py:55-61` 一致），否则用例 5 会假通过 |
| PostgreSQL | 16.x 一次性库（如 `r47a30`），模块级重建 schema + 函数级 `TRUNCATE ... RESTART IDENTITY CASCADE`；**独立 psycopg2 连接**核对最终行数与 `entity_id` |
| 旗标 | `-W error` + CI 同级 ignore 项；`--basetemp=D:/<name>` 绝对路径 |
| 计数口径 | 以 JUnit XML 为准；退出码若被 safe-delete 守卫污染（`count>50`）需显式标注，不得据此判失败 |

### 8.3 回归

`test_f2_08_opening_record_delete_authorization.py`(7) + `test_opening_records_analysis.py`(7) +
`test_repair47a28_audit_guard_scope.py`(28) + `test_repair47a29_knowledge_trace_atomicity.py`(31) +
`test_repair47a23_audit_transaction.py`(19) + `test_phase42_audit_coverage`（已知 1 红：`ai.py::apply_review`，
**不得修改 `ai.py` 消除**）+ 测试隔离守卫。

---

## 9. 回滚预案

| 项 | 内容 |
|---|---|
| 变更面 | 单文件 `backend/routers/projects.py`，2 个函数，约 20 行 |
| 回滚方式 | **反向补丁**，只回退 §7.1 的 A-1/A-2 两段；回滚后 `git diff --numstat` 必须回到 **164/13** |
| **禁止** | `git checkout -- backend/routers/projects.py`（会丢弃他会话 164 行 WIP）、`git reset`、`git clean`、`git stash` |
| 数据库 | 无迁移、无 schema 变更 → 无需 DB 回滚；测试只写隔离库，回滚后丢弃一次性库即可 |
| 验证 | 回滚后重跑 §8.3 回归；R5 应重新命中 2 处（证明回到缺陷态），业务行为恢复 |

---

## 10. 风险等级与实施建议

| 方案 | 风险 | 理由 | 建议 |
|---|---|---|---|
| **A（事务顺序）** | **中** | 只改失败路径语义；happy path 输出不变；无外部副作用可回滚 | **建议批准**，先做、单独做 |
| **B1（审计不传 project_id）** | 中 | 消除 FK 违例，但降低审计结构化归属 | 与 A 同批或紧随 |
| **B2（桥表解析 canonical id）** | 中高 | 需核实类型取值与映射覆盖率；映射缺失时退化为 None | 需先只读核验再批 |
| **B3（改外键）** | **高** | schema/迁移变更，影响 canonical 侧既有写入 | **不建议** |

**实施顺序建议**：① 批准 A → 实施 + 双后端验收；② 只读核验桥表与两平面 id 交集 →
③ 裁决 B1/B2 → 实施；④ 全量回归 + 文档/引擎归档。

**若只批 A**：必须在文档中写明「`create` 在 legacy/canonical id 不一致的项目上仍返回 500，
只是不再留下孤儿行」，避免被读成「功能已修好」。

---

## 11. 门禁核对（指令 §七 / §八）

| 要求 | 状态 |
|---|---|
| 不修改任何源文件 | ✅ 未改（`git diff --numstat backend/routers/projects.py` 仍 164/13，mtime 仍 2026-12-05） |
| 不修改任何测试文件 | ✅ 未改 |
| 不运行写入开发库/生产库的操作 | ✅ 仅 `sqlite3` `mode=ro` 只读查询 |
| 不启动/停止 Docker | ✅ 未执行任何 docker 命令 |
| 不修改数据库及迁移 | ✅ 未改 |
| 不改变其他会话 WIP | ✅ 未触碰（无 checkout/reset/stash） |
| 不改变 ADR 审批状态 | ✅ 未改（D1–D5 状态原样） |
| 不擅自把 NEEDS_APPROVAL 改成 APPROVED | ✅ `REPAIR-47A-30` 仍 **NEEDS_APPROVAL** |
| stage / commit / push | ✅ 均未执行（staged 0） |

**完成条件**：基线真实记录 ✅ / WIP 归属与边界 ✅ / 两函数事务顺序 ✅ / `audit_write` 提交语义 ✅ /
生产调用链 ✅ / 最小修复方案 ✅ / 测试与回滚预案 ✅ / 零代码零数据库变更 ✅

**最终状态：`DESIGN_COMPLETE / NEEDS_APPROVAL`** —— 等待明确授权后进入实施阶段。

---

## 12. 三条经验

1. **「审计写失败」不一定是罕见故障，可能由外键必然触发。** 这次把「审计事务顺序」查到
   `audit_logs.project_id` 的外键靶上，才发现同一个 `project_id` 在两个平面里指不同的父表——
   只读比对两张表的 id 集合（6 个 legacy vs 2 个 canonical）就足以把「理论风险」变成「确定性失败」。
   先查 schema 与外键，再谈事务顺序。
2. **「本地没报错」不等于「路径可用」，可能只是没人走过。** `bid_opening_records` 0 行、
   对应审计 0 行，说明该端点在本机从未被真实调用；此时任何「测试全绿」都不构成覆盖证据。
   判断覆盖要查数据与断言，不要查测试文件是否存在。
3. **修复的价值不总是「让它能用」，有时是「让它诚实失败」。** 只做事务顺序，端点在 id 不一致的
   项目上仍然 500，但不再留下孤儿行与重复记录——这是严格更优且可独立交付的一步；
   把「能用」与「失败要诚实」拆成两个决策，比捆在一起更容易获批、也更容易回滚。

---

# 第二部分：REPAIR-47A-30B 实施与验收（2026-12-08）

> 本文件前半部分（§0–§12）是 **30A 审批材料**，状态 `DESIGN_COMPLETE / NEEDS_APPROVAL`，
> 内容**未改动**。以下为获批后的实施记录，覆盖 §7 的方案 A 与方案 B（选项 B1「精确映射优先 +
> 无映射时 legacy ID 写入 detail」），三选项中的 B2/B3 未采用。

## 13. 实施记录

### 13.1 改动面（唯一文件）

| 项 | 修复前 | 修复后 |
|---|---|---|
| 修改文件 | — | **仅** `backend/routers/projects.py` |
| `git diff --numstat` | 164 / 13（100% 为他会话 `project_dashboard` WIP，本任务改动 **0**） | **251 / 19**（本任务 +87 行新增、6 行改写） |
| 新增符号 | — | `AuditProjectMappingError`（L512）、`_audit_project_ref`（L519–565，47 行） |
| 守卫 R5 | `create:543`、`delete:579`（2 处） | **0** |
| `models.py` / 迁移 / `audit_logs` 外键 | — | **均未改**（用户明令边界） |

### 13.2 助手 `_audit_project_ref` 的判定顺序（全部 fail closed）

| 步骤 | 判定 | 结果 |
|---|---|---|
| 1 | 只查 `canonical_entity_links`（`legacy_type="project"`，过滤 `canonical_type=="biz_project"`，`list_links` 默认只取 `voided_at IS NULL`） | —— |
| 2 | 无有效桥接 | 返回 `(None, "legacy_project_id=N")` → **安全降级**，不猜映射 |
| 3 | 多条有效同类链 | `AuditProjectMappingError`（歧义） |
| 4 | `canonical_id` 非正整数 | `AuditProjectMappingError`（取值非法） |
| 5 | 目标 `biz_projects` 行不存在 | `AuditProjectMappingError`（目标缺失） |
| 6 | 目标行 `tenant_id != 当前租户` | `AuditProjectMappingError`（**跨租户**） |

**没有第 7 步「按 id 相等推一份出来」**：这正是本轮要根除的推断方式。桥表实测 0 行时，
本地全部 6 个项目都走第 2 步降级。

### 13.3 两函数终态语句顺序

| 函数 | 顺序 |
|---|---|
| `create_opening_record`（def **569**） | 名称校验 → **L586 解析归属** → L588 `add` → **L606 `flush()`**（取 db 生成 id）→ **L609–617 `audit_write(..., commit=False)`** → **L618 唯一一次 `db.commit()`** |
| `delete_opening_record`（def **625**） | L640 权限门禁 → L646 **404 判定（语义优先，保持原样）** → **L650 解析归属** → L652 `delete` → **L657–662 `audit_write(..., commit=False)`**（内部 `flush` 顺带发出 DELETE）→ **L663 唯一一次 `db.commit()`** |

两处都是**解析先于任何写入**：解析失败时连 `flush` 都不会发生，请求直接 500、库中零残留。

### 13.4 为什么必须显式 `commit=False`

`audit_write` 的 `commit` 默认是 `True`（`audit_ops.py:42` → `observability.py:189/196-198`）。
若沿用默认值，即使把调用挪到 `db.commit()` 之前，助手仍会自己提交一次 ——
提交边界回到审计那一行，"业务已提交、审计再提交"的两个事务形态原样保留，**等于没修**。
处内注释已写明这一条，防止后续被"简化"回去。

### 13.5 他会话 WIP 边界核对（未覆盖）

| WIP hunk（旧行范围） | 30A 记录 | 30B 实测 | 结论 |
|---|---|---|---|
| 119–129 | `@@ -120,0 +121,9` | `@@ -119,18 +119,60`（`-U2` 合并显示） | 未变 |
| 131–176 | `@@ -122,13 +131,46` | 同上 | 未变 |
| 209–314 | `@@ -166,0 +209,106` | `@@ -165,4 +207,110` | 未变 |
| 327–329 | `@@ -178,0 +327,3` | `@@ -177,4 +325,7` | 未变 |

本任务新增 hunk 自 `@@ -359,4 +510,60` 起，与上述 WIP（新行 121–329）**零重叠**。
全程未 `checkout` / `reset` / `stash`，未暂存、未提交、未推送。

## 14. 测试与真实数据库证据

### 14.1 用例清单（`tests/test_repair47a30_opening_record_audit_atomicity.py`，19 例）

| 组 | 用例 | 断言要点 |
|---|---|---|
| 正常 + 降级 | `test_create_without_mapping_degrades_safely` | 200；记录 1 / 审计 1；`project_id IS NULL`；`detail` 首位 `legacy_project_id=N` |
| | `test_delete_without_mapping_degrades_safely` | 200；记录消失；审计 `action=delete`、`project_id IS NULL` |
| 合法映射 | `test_create_uses_explicit_mapping_not_id_equality` | `project_id == 本租户 canonical`；**≠ legacy id**；**≠ 他租户同号 id** |
| | `test_delete_uses_explicit_mapping` | 同上，删除路径 |
| 桥自校验 | `test_bridge_itself_refuses_cross_tenant_and_duplicate` | `LinkTenancyError` / `LinkConflictError`（歧义在正常数据下不可达的证据） |
| 脏数据 | `test_cross_tenant_mapping_is_rejected` | 500；业务 0 行；审计 0 行 |
| | `test_missing_canonical_target_is_rejected` | 同上（目标 99999 不存在） |
| | `test_ambiguous_mapping_is_rejected` | 助手直调抛 `AuditProjectMappingError` + 200→500、零写入（注入两条链） |
| | `test_mapping_helper_returns_none_without_links` | 助手降级契约 `(None, "legacy_project_id=N")` |
| 原子性 | `test_audit_write_failure_rolls_back_business_on_create` | 审计抛错 → 500；业务 0 行（修复前会留 1 行） |
| | `test_audit_write_failure_keeps_record_on_delete` | 审计抛错 → 500；记录仍在；无删除审计 |
| | `test_failure_after_audit_is_flushed_persists_nothing` | 审计**已 flush 后**失败 → 业务 0 / 审计 0（"只有一次提交"的最强证据） |
| | `test_business_insert_failure_writes_no_audit` | 真实 FK 违例（`tender_id=999999`）→ 500；审计 0；并附**归因自证**（同一行手插必抛 `IntegrityError`） |
| 负向控制 | `test_legacy_passthrough_would_be_caught` | 把助手换回"legacy id 原样透传"→ 审计 `project_id` 正好等于**他租户同号**行，证明上述断言非恒真 |
| 原语义 | `test_blank_competitor_name_still_400` | 400；零写入 |
| | `test_delete_missing_record_still_404` | 404；无审计 |
| | `test_delete_cross_tenant_record_still_404` | 404；他租户记录仍在；无审计 |
| | `test_repeated_create_adds_second_record_and_audit` | 无幂等键：两记录两审计，`entity_id` 一一对应 |
| | `test_repeated_delete_second_time_404` | 首次 200 / 再次 404；删除审计恰好 1 条 |

夹具与生产**同构**的两处刻意为真（否则断言会假绿）：

1. `get_db` 覆盖写成**生成器**（每请求一个 Session，`finally: close()`），不是既有测试常用的
   `lambda: shared_db` —— 后者会把失败请求里已 flush 未提交的行留在共享 Session 中，
   一旦后续 `commit()` 就被写入，"回滚"断言失效；
2. SQLite 侧显式 `PRAGMA foreign_keys=ON`（与 `database.py:55-61` 同口径），
   否则跨平面写错 canonical id 在 SQLite 上根本不报错，测不出本缺陷。

### 14.2 双后端计数（JUnit XML 为准）

| 后端 | 结果 | 用时 | 退出码 |
|---|---|---|---|
| SQLite（文件 + `StaticPool`，每例 `tmp_path`） | **tests=19 failures=0 errors=0 skipped=0** | 341.582s | **0** |
| PostgreSQL **16.15**（`m1a2-pg`，独占 55445，一次性库 `r47a30`） | **tests=19 failures=0 errors=0 skipped=0** | 432.668s | **0** |

PG 隔离方式与 47A-29 一致：模块级 `DROP SCHEMA public CASCADE` + `CREATE SCHEMA public` + `create_all` 一次，
函数级 `TRUNCATE ... RESTART IDENTITY CASCADE` 清空全部表并归零 sequence。未触碰 `bid` / `r47a23` / `r47a29`，
未使用 local-prod 的 postgres 实例。

### 14.3 端到端独立连接读数（SQLite 与 PG 各一遍，读数完全一致）

仓库外一次性脚本（`D:/r47a30_verify.py`，不入库），四个场景，**所有读数走独立连接**：

| 场景 | HTTP | 独立连接实测 |
|---|---|---|
| S1 create，无桥接 | 200 | `bid_opening_records` 1 行（`project_id(legacy)=1`）；`audit_logs` 1 行（`project_id(canonical)=None`，`detail` 首位 `legacy_project_id=1`） |
| S2 create，跨租户脏桥 | **500**（`error_code=AuditProjectMappingError`） | 记录 1==1、审计 1==1 → **零残留** |
| S3 create，合法桥 | 200 | `audit_logs.project_id=2`（本租户 canonical）≠ legacy 1 ≠ 他租户同号 1 |
| S4 delete | 200 | 新增审计 `action=delete`、`entity_id=2`；`bid_opening_records` 中该行消失 |

终态外键归属核对（join 全表）：**孤儿引用 0、跨租户引用 0**。
两后端 `legacy projects.id=1 (tenant 2)`、`biz_projects` 同号 1 属 tenant 3、本租户 canonical 为 2 ——
即 S1 若沿用旧写法，审计会正好挂到 **tenant 3 的项目**上。

## 15. 守卫与回归

### 15.1 守卫对账

| 规则 | 修复前 | 修复后 |
|---|---|---|
| R1 `post_commit_audit_sites` | 0（结构性看不到 `audit_write` 形态） | **0** |
| **R5 `self_committing_audit_entries`** | **2**（`create:543` / `delete:579`） | **0** |
| R2 `silent_audit_swallow` | 0 | **0** |
| R3 `internal_commit_before_audit` | 0 | **0** |
| `scan_file` 合计 | 2 | **0** |

`routers/` 全目录扫描 112 处为**既有台账内站点**（与 47A-29 §十一 普查分类逐条对应），本轮未新增。
`git diff --check` 退出码 **0**。

### 15.2 回归批次（SQLite，同一 CI 旗标）

**tests=104 failures=0 errors=0 skipped=0，退出码 0，394.990s**

| 文件 | 用例 | 与本任务的关系 |
|---|---|---|
| `test_repair47a28_audit_guard_scope.py` | 28 | 守卫自身自检 + 与 47A-23 交叉验证 + 注册表质量 + 覆盖度 |
| `test_repair47a29_knowledge_trace_atomicity.py` | 31 | 上一轮 D1 落地未回归 |
| `test_bid_opening_records.py` | 4 | 开标结果基础 CRUD |
| `test_f2_08_opening_record_delete_authorization.py` | 8 | 删除授权（`bid.result` 三档语义）与 403/404 语义 |
| `test_opening_records_analysis.py` | 7 | 竞争分析聚合与租户隔离 |
| `test_dashboard_mapping_02.py` | 5 | `project_dashboard`（**他会话 WIP 所在区域**） |
| `test_project_mapping_03.py` | 8 | 项目映射 |
| `test_project_parse_from_document.py` | 4 | 同文件不同端点 |
| `test_test_isolation.py` | 9 | 新测试文件的引擎隔离合规（`tmp_engine` 命名等） |

### 15.3 审计基础设施回归（含一处**已知**红灯，非本轮引入）

**tests=75 failures=1 errors=0 skipped=0，25.360s**

唯一失败：`test_phase42_audit_coverage.py::test_service_layer_audit_chain[ai.py]`
→ `AssertionError: ai.py::apply_review 路由已不存在`。

取证（三条独立读数，全部指向"他会话未提交回退"，与本任务无关）：

| 证据 | 读数 |
|---|---|
| 工作树 `grep -c "def apply_review" backend/routers/ai.py` | **0** |
| `git show HEAD:backend/routers/ai.py \| grep -c "def apply_review"` | **1** |
| `git diff --numstat backend/routers/ai.py` | **6 / 64**（与 47A-29 时记录完全一致，未变） |

本轮**未改 `ai.py`、未改该测试、未加任何豁免**。

## 16. 边界、遗留与风险

| 项 | 状态 | 说明 |
|---|---|---|
| `audit_logs.project_id` 外键 → `biz_projects.id` | **未改**（用户明令） | 跨平面问题由路由层桥接解决，不动 schema、不建迁移 |
| 语义变化 | **有，且刻意** | 存在「跨租户 / 目标缺失 / 歧义」桥接的项目，该端点由"200 + 审计错挂／外键 500"变为**确定性 500 + 零写入**。这是 fail closed，不是回归 |
| 降级路径的可聚合性 | **有损** | `project_id IS NULL` 时按项目聚合审计会漏，归属信息只在 `detail` 首位。这是"不猜映射"的代价 |
| 500 的错误契约 | **未细化** | `AuditProjectMappingError` 未被转成带业务码的响应体；仅 `api_errors` 日志记录 `error_code=AuditProjectMappingError`。若前端需要可读提示，需另行授权加映射 |
| 重试语义 | **未改变** | 无幂等键：重复 POST 仍产生第二条记录（有测试固定该行为）；失败请求因零写入，重试安全 |
| 并发 | **未验证** | PG 行锁 / 并发删除同一记录未测；本结论仅覆盖单请求事务边界 |
| 全量 `pytest` | **未跑** | 全量约 50 分钟且含已知红；按 47A-29 惯例只跑受影响集合 + 双后端专项。**不以"局部全绿"宣称全量通过** |
| 前端 | **未动** | 前端是否展示该 500 未核 |
| `REPAIR-47A-24/25/26` | **维持 NEEDS_APPROVAL** | D3/D4/D5 未触碰 |
| R1 余量 | **33 → 33** | 本轮修的是 R5 形态（`audit_write`），不是 R1；计数口径不混 |

## 17. 三条经验

1. **跨平面外键的坑，不会在"两个 id 相等"时暴露，恰恰在相等时最危险。** 本轮本地库
   `projects.id=1`（tenant 3）与 `biz_projects.id=1`（tenant 1）同时存在，旧代码写 `project_id=1`
   既不会外键报错、也不会被任何"约束自检"发现——它安静地把审计挂到了**别的租户**。只有当 id
   对不上（3~6）时才炸成外键违例。**"能写进去"从来不是归属正确的证据**，必须回桥表查。
2. **测试夹具的会话生命周期与生产不一致，会让回滚断言整体假绿。** 既有写法
   `dependency_overrides[get_db] = lambda: shared_db` 不执行 `close()`，失败请求里已 flush 的行
   留在 Session 中，任何后续 `commit()` 就把它写进库。改成生产同构的生成器（`finally: close()`）
   后，"审计失败 → 业务 0 行"才是真的。**验证回滚，先验证你的夹具会回滚。**
3. **"无映射就降级"比"想办法建立映射"更难写对。** 降级看着简单（`None` + 写 detail），但它把
   风险从"写错"转成"查不到"，所以必须同时把 detail 放在 500 字截断的**首位**、并给跨租户与
   目标缺失留失败关闭分支。**降级路径的信息保真度，等于这次修复的实际价值。**
