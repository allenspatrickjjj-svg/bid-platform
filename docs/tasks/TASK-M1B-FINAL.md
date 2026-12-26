# TASK-M1B-FINAL — 智能建项保护

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-03 |
| 关联迁移 | `144027`（项目编号唯一索引 + 导入字段 7 个追溯列） |

## 交付
- 项目编号规范化（空白 → NULL）、应用层查重、数据库唯一索引 `uq_biz_projects_tenant_code` 并发兜底
- `flush()` 阶段捕获 `IntegrityError`，仅转换目标约束，其余原样抛出
- API 409 结构化契约：`DUPLICATE_PROJECT_CODE` + 已有项目 id/name + session_id
- 前端冲突面板：查看已有项目 / 返回修改编号

## 验收证据
- 后端 25 项通过（导入 7 + 项目上下文 11 + 编号守卫 6 + 409 契约 1）
- 浏览器 A/B 19/19：同码 409 → 改码成功 → 项目 13→14
- PG 并发实测：两线程同码插入，恰好 1 成功 + 1 `UniqueViolation(uq_biz_projects_tenant_code)`

## 遗留
- 生产无该唯一索引（`144025`），并发保护仅开发/隔离环境生效

---

## 入库说明（2026-12-26）

- 后端：`backend/import_intel_service.py`（项目编号空白→NULL、`DuplicateProjectCode` 预查/唯一索引兜底；
  同批带入 MODULE_01A/01C 导入字段级原文出处与结构化块所需逻辑）、`backend/routers/import_intel.py`
  （`GET /api/import/sessions` 列表、`commit_api` 冲突 → 409 结构化 detail `DUPLICATE_PROJECT_CODE`）、
  `backend/docparse.py`（docx/xlsx/pdf 结构化 blocks）。
- 前端：`frontend/src/pages/ImportWorkspace.tsx`（409 冲突面板 查看已有项目/改编号、会话错误可重试、
  七段核验/原文出处展示；依赖 `api.js` rawJson 的 status/payload 已在 `5d66a29` 入库）。
- 测试：`test_m1b_project_code_guard.py`、`test_m1b_api_409_contract.py`、`test_m1c_onboarding.py`。
- 浏览器 A/B 19 项已在 `964dff8` 以隔离 E2E 补入（`frontend/tests-e2e/project-workspace-ab.spec.ts`）；
  导入建项/409 面板的浏览器 19 项（原 `.tmp/m1c-browser/e2e.js`）待按需移植。
