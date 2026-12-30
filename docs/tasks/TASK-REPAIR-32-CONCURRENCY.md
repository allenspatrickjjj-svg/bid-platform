# TASK-REPAIR-32 — PostgreSQL 并发建项与一致性压测

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（含 P1 缺陷修复）** |
| 时间 | 2026-12-05 21:01–22:10 |
| 环境 | 独立库 `bid_conc_test`（同一 PG 实例，独立进程 18096），**未触碰 `bid` 开发库** |

## 1. 发现并修复的缺陷（P1）

**现象**：同租户同编号 8 并发 → **1 个 200 + 7 个 500**（而非 409）。
数据库唯一索引挡住了重复数据（最终 1 行），但**契约没兑现**：调用方拿到 500，
无法区分"编号冲突"和"服务故障"。

**根因**：`enterprise.create_biz_project()` 直接 `db.commit()`，没有捕获
`IntegrityError`；并发下唯一索引抛 `UniqueViolation` 冒泡成 500。

**修复**：

```python
try:
    db.commit()
except IntegrityError:
    db.rollback()
    raise DuplicateProjectCode(f"项目编号已存在：{code}")
```

路由 `_err` 增加映射：`DuplicateProjectCode → 409` + `X-Error-Code: DUPLICATE_PROJECT_CODE`。

## 2. 压测结果（8 并发 × 3 轮，真实 HTTP）

| 轮 | 状态分布 | 库内行数 |
|---|---|---|
| A0 | `{200: 1, 409: 7}` | 1 |
| A1 | `{200: 1, 409: 7}` | 1 |
| A2 | `{200: 1, 409: 7}` | 1 |

其余断言 **12/12 PASS**：

| 断言 | 结果 |
|---|---|
| B 不同编号并发 8 条全部成功且落库 | PASS（8/8，8 行） |
| C 跨租户同编号各自成立（(tenant,code) 契约） | PASS（t1=1，t2=1） |
| D NULL/空编号按契约处理 | 200（允许空编号，见遗留） |
| E 唯一索引 `uq_biz_projects_tenant_code` 存在 | PASS |
| E2 库内无重复 (tenant, code) | 0 组重复 |
| F 无孤立项目（tenant 外键完整） | 0 |

## 3. 回归

**59 passed**（12 文件：并发契约、M1B 409 契约与编号守卫、M1C、REPAIR-14/16/17/21/24/24A/28、选型），exit=0。

## 4. 隔离与清理

- 独立库 `bid_conc_test`，Alembic 升到 144031 后使用
- 未重启 PG 容器、未终止开发库连接、未改业务数据
- 测试库在验证后 **DROP**，剩余仅 `bid` 与 `bid_mig_test`

## 5. 遗留

- 空编号目前允许（唯一索引对 '' 生效，第二条空编号会 409）；是否改为自动生成编号需产品定
- 跨租户用例依赖受控 seed（租户 2 的身份桥），生产不需要
