# REPAIR-38 — AI 任务项目筛选入口（缺口复核发现）

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 来源 | 全平台缺口复核："后端有能力但 UI 没有入口" |

## 缺口
REPAIR-28 已给 `GET /api/tenants/{t}/jobs` 加了 `project_id` 服务端过滤，
但 `AITaskCenter` 仍调用无参版本，用户无法按项目查看任务。

## 修复
- `api.js::listJobs(tenantId, status, projectId)` 支持第三参数；
- `AITaskCenter` 增加「全部项目」下拉，通过 `api.getProjects()` 填充；
- 选择变化触发 `listJobs` 重新请求（`useEffect` 依赖加入 `projectId`）。

## 验收
Chromium：`opts=12 all=11 project20=2 project12=5 err=0` → PASS。
服务端过滤仍为唯一隔离手段，前端只传筛选参数。tsc 0 错误，build 成功。
