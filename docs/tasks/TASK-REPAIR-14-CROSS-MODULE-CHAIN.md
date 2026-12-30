# TASK-REPAIR-14 — 跨模块真实业务闭环

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-05 08:39–09:30 |
| 基线 | HEAD `f41e77c`，dirty 229，staged 0 |
| 环境 | 隔离开发库 `m1a2-pg/bid` @144028；生产未触碰 |

## 一、链路（全部真实执行，非脚本造假）

| 步骤 | 操作 | 结果 |
|---|---|---|
| 01 项目+招标 | `POST /api/import/sessions` → 上传 `doc.txt` → `parse` → `PATCH` 编号 → `commit` | **project 20 / tender 10**，编号 `R14-E2E-084139` |
| 02 技术分析 | `POST /api/tenders/10/analysis/versions`（2 条真实条目，TECHNICAL + BUSINESS） | **version 8 / PENDING_REVIEW / items=2** |
| 03 报价 | `POST /api/pricing/tenders/10/quote-versions` + `calculate` | **version 3 / item 4 / 服务端算价成功** |
| 04 交付 | `POST /api/delivery/packages(project=20)` → items → freeze → export.zip | **package 3 / FROZEN / ZIP 34,838 B，含 `01_basic.docx` + `manifest.json`** |

> 项目不是手工插库，而是走**招标资料导入 → 七段核验 → 确认建项**的真实入口，
> 因此整条链从"导入"开始就是真实业务动作。

## 二、数据库一致性断言（逐条 SQL）

```
project→tender        [(20,'R14-E2E-084139',1, 10, 20, 1)]
analysis versions     [(6,'DRAFT',0), (8,'PENDING_REVIEW',2)]
quote versions        [(3, tenant 1, items 1)]
delivery              (3, tenant 1, project 20, FROZEN, digest 非空)

tenant 一致(project=tender) = True
分析→招标→项目 链路          = True
报价→招标→项目 链路          = True
交付→项目                    = True
孤立成果项 = 0 / 孤立分析条目 = 0 / 孤立报价分项 = 0
```

## 三、浏览器验收（Chromium 11/11）

| # | 断言 | 结果 |
|---|---|---|
| 01 | 项目工作台加载目标项目 | PASS |
| 02 | 招标中心显示 R14 招标 | PASS |
| 03 | 技术分析页可达 | PASS |
| 04 | 报价中心显示该项目版本 | versions=1 |
| 05 | 交付页显示 R14 成果包 | PASS |
| 06 | 状态为已冻结 | PASS |
| 07 | 浏览器导出 ZIP | 34,838 B，magic `PK` |
| 08 | 切到项目 13 不显示 R14 成果包 | PASS |
| 09 | 项目 13 报价不含 R14 分项 | PASS |
| 10 | 无未捕获 JS 异常 | PASS |
| 11 | 无非预期 5xx | PASS |

脚本：`.tmp/repair14/verify-chain.js`

## 四、发现并修复的缺陷

**冻结包重复导出字节不一致**（违反"冻结即不可变"）：

- 现象：同一冻结包两次导出 SHA256 不同（`b'\xc5' != b'\xc6'`）
- 根因：① manifest 里 `exported_at` 每次取当前时间；② zip 条目写入未固定时间戳
- 修复（`routers/delivery.py`）：
  - 已导出过的冻结包复用 `row.exported_at`，manifest 不再随时间变化
  - zip 条目用 `ZipInfo(name, date_time=_ZIP_EPOCH)` 写入
- 验证：连续两次导出 `sha256` 完全一致（`aefeddf9…`），大小同为 34,838 B

## 五、自动化测试

新增 `backend/tests/test_repair14_cross_module_chain.py`：**6 passed**

| 用例 | 断言 |
|---|---|
| 正向链路 | 项目→招标→分析→报价→交付全通，且同租户同项目 |
| 空包冻结 | 409 + "没有任何内容" |
| 跨租户 | 未加入租户 → 403/404 |
| 无权限 | 缺 `analysis.edit` → 403 |
| 重复编号 | 迁移定义唯一索引 + 应用层 `DUPLICATE_PROJECT_CODE` 分支存在 |
| 重复导出 | 冻结后两次导出字节完全一致 |

> 说明：SQLite `create_all` 不建迁移里新增的索引，故唯一性行为由迁移断言 + M1B 套件覆盖，未在 SQLite 里伪造并发。

**回归**：`test_repair05_selection_list` + `test_m1c_release_guard` + `test_m1b_project_code_guard` + `test_m1b_api_409_contract` → **22 passed / 65s**

## 六、数据隔离

切到项目 13 后：交付页无 R14 成果包、报价页无 R14 分项；数据库断言无跨租户/跨项目串用。

## 七、遗留

- 分析版本停在 `PENDING_REVIEW`（确认需先逐条评审，UI 未提供条目评审入口）→ 记为后续任务
- 报价版本未绑定分析版本（`bind-analysis` 未调用），链路目前靠 tender 聚合
