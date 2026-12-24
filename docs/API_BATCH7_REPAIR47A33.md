# REPAIR-47A-33 — crud / proposal_generation 审计事务原子化（C 类 10 处）

> 状态：**COMPLETED**（2026-12-24，commit `dfef48a` + 测试修复 `ad13a90`）
> 来源：`REPAIR-47A-31` F-3/F-4（业务先 commit、审计后 commit 的原子性缺陷）。

## 1. 修复内容

| 文件 | 改动 |
|---|---|
| `backend/routers/crud.py` | `_audit_write` 增加 `commit` 参数；`create_entity` / `update_entity` / `delete_entity` / `upsert_cost` / `upsert_result` / `import_products` / `apply_analysis` / `batch_add_tasks` 统一改为 `flush()`（必要时 `expire` 重载关系）→ `_audit_write(..., commit=False)` → 单次 `db.commit()`；`import_products` / `batch_add_tasks` 补上缺失的 `session_tenant=Depends(require_legacy_tenant)` 与项目租户过滤（审计行原引用未定义变量，端点会 500） |
| `backend/routers/proposal_generation.py` | `_audit_route` 增加 `commit` 参数；`generate_outlines` / `save_outline` 改为 `_audit_route(..., commit=False)` → 单次 `db.commit()`（仅提交此 3 处 hunk） |
| `backend/tests/test_repair47a33_audit_atomicity.py` | 新增 9 例：crud create/update/delete、import、batch tasks、upsert result、biddoc apply、outline generate/save 的成功提交 + 审计注入失败回滚 |

## 2. 验证

- 新测试（CI 同款 `-W error` + 三条 ignore）：**9 passed**（`new_test2.log` 合并 `test_test_isolation.py` 共 18 passed）。
- 既有受影响套件：`test_phase32_canonical.py` / `test_phase33_cutover.py` / `test_phase40_governance.py` /
  `test_proposal_generation_api.py` / `test_outline_llm_regression.py` 共 **72 passed**。
- 真实 CI：提交 `ad13a90`（FAST gate，run `51486554261`）**success**：Full regression 4089 passed / 1 skipped（778.86s）；
  Strict `-W error` 4089 passed / 1 skipped（798.07s）；docs-gate success。

## 3. 诚实边界

- `apply_analysis` 的 canonical 分支内部服务（`scoring_service.create_score_card/add_score_item`、
  `analysis_service.create_draft_version`）仍各自 `commit()`，本次未改服务层签名；路由层自身已改为
  「业务写 + 审计」单事务（legacy 路径完整原子）。canonical 分支多段事务属服务层后续范围。
- 未在真实 PostgreSQL 上另测并发/行锁语义；以 CI SQLite 全量回归为门禁。
