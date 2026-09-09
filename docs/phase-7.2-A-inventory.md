# Phase 7.2-A 只读迁移盘点

数据库：`backend/bid_platform.db`；HEAD `8e48ecd`。没有修改数据库。

| table | row count | tenant-aware | ownership source | FK derivation path | orphan count | conflict count | migration strategy |
|---|---:|---|---|---|---:|---:|---|
| projects | 6 | False | Legacy Default Tenant | none | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| score_items | 13 | False | strong FK, otherwise Legacy Default Tenant | score_items.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| products | 5 | False | strong FK, otherwise Legacy Default Tenant | products.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| product_specs | 6 | False | strong FK, otherwise Legacy Default Tenant | product_specs.product_id -> products.id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| bid_tasks | 12 | False | strong FK, otherwise Legacy Default Tenant | bid_tasks.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| inquiries | 3 | False | strong FK, otherwise Legacy Default Tenant | inquiries.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| scheme_modules | 7 | False | strong FK, otherwise Legacy Default Tenant | scheme_modules.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| cost_quotes | 1 | False | strong FK, otherwise Legacy Default Tenant | cost_quotes.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| bid_results | 2 | False | strong FK, otherwise Legacy Default Tenant | bid_results.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| bid_documents | 0 | False | strong FK, otherwise Legacy Default Tenant | bid_documents.project_id -> projects.id | 0 | 0 | expand nullable; deterministic backfill; verify; enforce |
| users | 3 | False | identity preserved; membership -> Legacy Default Tenant | none | 0 | 0 | add identity membership |
| session_tokens | 0 | False | session -> users; no duplicated tenant ownership | session_tokens.user_id -> users.id | 0 | 0 | preserve session/identity contract |

旧业务表 10 张、55 行，账号 3 个。现存 2 个租户，TenantUser/Membership/ResourceOwnership 均为空。全库 FK 检查及已显式租户化表的 FK 归属比对：0 孤儿、0 冲突。既有 tenants 不代表旧 User 的归属，禁止按 ID 或名称关联。

稳定默认租户 code：`legacy-default-v1`，仅普通租户。旧账号成员关系单独引用 users.id，不复制身份。system platform_admin 不生成租户管理员权限。
