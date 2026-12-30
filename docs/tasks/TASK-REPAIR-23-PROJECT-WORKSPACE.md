# TASK-REPAIR-23 — 项目工作台 NotWired 分区清理

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-05 14:52–15:10 |
| 基线 | HEAD `f41e77c` |

## 1. 盘点结果

ProjectWorkspace 共 13 个分区，只有 2 个是 `NotWired` 占位：

| 分区 | 原状 | 占位里写的端点 | 端点真实性 | 处置 |
|---|---|---|---|---|
| 模板与知识 | NotWired | `GET /api/templates`、`POST /api/templates/match` | 前者存在、**后者不存在** | 接通真接口 |
| AI 生成 | NotWired | `POST /api/ai-authoring/requests` | **不存在**（真实为 /preview、/run、/cancel） | 接通真接口 + 说明授权闸门 |

其余 11 个分区（招标资料/投标方案/质量检查/报价管理/评分/技术分析/覆盖度/索赔/AI 评审/成果/Audit）
均已接真实接口。

## 2. 实施

- 新增 `TemplatesPanel`：`GET /api/templates/kinds` + `GET /api/templates`，分类下拉可筛
- 新增 `AiPanel`：`GET /api/ai-providers` 真实展示 Provider 状态与掩码密钥，
  并说明"AI 外发需逐次授权（preview → payload 哈希 → 模型钉死 → 15 分钟过期），此处不提供一键生成"
- 删除已无引用的 `NotWired` 组件（避免留下"占位范式"）

## 3. 诚实标注的数据缺口

模板库是**租户级资产**，系统无 `project↔template` 关联表，因此页面只展示"租户可用模板"，
不能回答"本项目用过哪些模板"——该限制直接写在面板里，不伪造项目维度。

## 4. 验收（Chromium 6/6）

| # | 断言 | 结果 |
|---|---|---|
| 01 | 模板分区读取真实接口 | 无"未接入"字样 |
| 02 | 分类来自 /api/templates/kinds | kinds=10 |
| 03 | AI 分区读取 Provider | PASS |
| 04 | 说明逐次授权闸门 | PASS |
| 05 | 无 JS 异常 | PASS |
| 06 | 无 5xx | PASS |

## 5. 遗留

- `project↔template` 关联模型缺失（若需要"本项目模板使用记录"须建模）
