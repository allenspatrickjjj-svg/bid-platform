# ADR Phase 47A-37 — 迁移幂等性：存在性探测 + 结构核验

- 状态：已采纳（**COMPLETED**：SQLite 10/10、PG16 13/13、回归 53/53 全部实测通过）
- 日期：2026-12-11
- 关联：`REPAIR-47A-37`、迁移 `144029`、报告 `docs/API_BATCH7_REPAIR47A37.md`

## 1. 背景

`database.init_db()` 对「无 `alembic_version` 但有业务表」的旧库走 legacy 分支：`ensure_columns` → `stamp("3f1c0b7a9d24")` → `upgrade("head")`。这类库的业务表来自 `Base.metadata.create_all()`，其中 `models.py` 已注册的表会先于迁移存在。

`144029` 的 `upgrade()` 直接 `op.create_table("retrospectives", ...)`，于是执行到该步必然抛 `table retrospectives already exists`，整条升级中断，旧库卡在 `144028`。

## 2. 决策

### D1 — upgrade 用「存在性探测 + 结构核验」，而非 `create_table(checkfirst=True)`

`checkfirst=True` 只能回答「表在不在」，不能回答「表对不对」。表存在但缺列时静默跳过，会把问题推迟到运行期（`no such column`）。

因此：表不存在 → 建；表存在 → **核验必要列**，齐全则跳过，缺列则 `RuntimeError` 明确失败。

### D2 — 索引单独探测，并核验列顺序

表可能被外部建出而索引缺失（或索引列不同）。索引不存在 → 建；存在且列一致 → 跳过；存在但列不匹配 → `RuntimeError`。

### D3 — 结构不兼容一律「明确失败」，不自动修复

迁移不做 `ALTER TABLE ADD COLUMN`：既有表缺列意味着该表的来源（`create_all` 版本、手写 DDL、更早的迁移）与当前 `models` 语义不一致，自动补列可能与既有数据/约束冲突。失败并提示人工核对，比"看起来升级成功"安全。

### D4 — downgrade 保持「删表」语义，只增加存在性判断

`144029` 的 downgrade 本义就是删除两张新表（含数据）。本次**不改变语义、不扩大删除范围**，只把「对象不存在时也去删」改为「存在才删」，使重复降级与空库降级不报错。数据风险在 docstring 中显式声明。

### D5 — 不新建迁移、不改 `revision`/`down_revision`

原地修复 `144029`，不追加 `144035` 之类的补丁迁移：问题出在该迁移自身的执行逻辑，新增迁移无法拯救已经中断的升级（中断发生在 `144029` 内部，后续版本根本不会被执行到）。

### D6 — 列/约束/索引定义逐字保留

建表语句中的列类型、`server_default`、`UniqueConstraint`/`CheckConstraint` 名称与表达式全部原样保留，只调整外层控制流。评审时以「去缩进后的行集合比对」证明：列定义移除 0 处、约束定义移除 0 处。

### D7 — 探测依赖 `sa.inspect(bind)`，随连接 `search_path` 生效

PostgreSQL 下 inspector 读取的是当前 schema，因此同一份代码在专用验证 schema 与 `public` 下都能正确判断，不会跨 schema 误判。

## 3. 后果

正面：

1. 旧库 legacy 路径可完成升级，不再中断在 `144029`；
2. 重复执行 upgrade 安全（连续 3 次实测稳定）；
3. 缺索引可自动补建，索引错误列会明确报错而非静默；
4. downgrade 可重复执行，且不扩大数据删除范围；
5. 迁移链结构、表结构、ORM 映射零变化。

负面 / 代价：

1. 每次 upgrade 多一次 inspector 往返（可忽略）；
2. 「缺列 → 报错」会让某些历史脏库升级失败，需要人工介入——这是**故意的**，用失败换取不静默错配；
3. 同一缺陷模式仍存在于 `144030`/`144031`（已登记 `47A-38`/`47A-39`），本轮未扩散修改，避免超出授权范围；
4. PG 侧行为已于 2026-12-11 22:47 在 `m1a2-pg`（PostgreSQL 16.15，独立 schema `r47a37f_*`）实测 13/13 通过，`ADD CONSTRAINT` / 索引反射 / `search_path` 隔离均无方言异常；仍未知的只剩 `144030` 的唯一约束探测（并入 `47A-38`）。

## 4. 被否决的替代方案

| 方案 | 否决理由 |
|---|---|
| `op.create_table(..., checkfirst=True)` | 只判存在不判结构，缺列仍静默通过 |
| 表存在则 `DROP TABLE` 重建 | 直接丢数据，违约 |
| 新增 `144035` 修补迁移 | 升级在 `144029` 内已中断，后续迁移不会执行 |
| 在 `init_db` 里跳过 `144029` | 掩盖问题，且让迁移链出现"被跳过的一段" |
| 只在测试里 `pytest.skip` | 假成功，明令禁止 |
| 顺带把 `144030`/`144031` 一起改 | 超出授权，且应独立取证与评审 |

## 5. 复核方式

1. `D:/tmp_r47a37_legacy_probe.py`：A（原始副本）必须 FAIL `already exists`、B（仓库）必须 PASS `144034`；
2. `D:/tmp_r47a37_initdb_probe.py`：复刻 `test_legacy_db_stamped_without_data_loss` 5 条断言，A 1/1 FAIL、B 7/7 PASS；
3. `D:/tmp_r47a37_sqlite_accept.py`：10 项（含缺索引补建、缺列明确失败、索引列不匹配明确失败）；
4. `pytest tests/test_alembic_migration.py tests/test_repair47a35_checkpoint_persistence.py`：53 tests / 0 failures / 0 errors / 0 skipped / exit 0（`-W error` 严格模式下复跑同样 53/0/0/0）；
5. `D:/tmp_r47a37f_pg_final.py`：PG16 13 项（含缺索引补建、缺列明确失败、索引列不匹配明确失败、数据完整性、结构终态、schema 清理、public 快照零变化）；
6. 去缩进行集合比对：列/约束定义移除数必须为 0。
