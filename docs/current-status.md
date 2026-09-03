# 当前状态快照 — V0.1 基线

> 快照时间：2026-09-03
> 基线版本：**V0.1**
> 路线图位置：**Phase 0（基线保护）已完成**

---

## 1. 一句话状态

**业务功能完整可用，AI 层缺乏抽象，基础设施待补齐。基线已冻结，具备渐进式升级条件。**

---

## 2. 关键指标

| 指标 | 数值 |
| --- | --- |
| 后端 Python 代码 | 1,453 行（11 个业务文件 + 2 个临时文件） |
| 前端代码 | 2,597 行（23 个 .jsx + api.js + styles.css） |
| 数据表 | 12 张 / 98 个字段 |
| API Router | 10 个（9 业务 + 1 认证） |
| 前端页面 | 17 个 |
| AI 调用点 | **3 处**（全部直连 `llm.py`） |
| Git 提交 | 3 次（init → 品牌命名 → **基线**） |
| Git 远程 | **无** |
| 测试覆盖 | 0%（仅临时冒烟脚本） |

---

## 3. 能力矩阵

| 能力域 | 状态 | 说明 |
| --- | --- | --- |
| 项目管理 | ✅ 可用 | Project + 派生字段联动 |
| 评分点管理 | ✅ 可用 | 联动 `estimated_score` |
| 产品选型 | ✅ 可用 | CSV 导入导出 + 成本联动 |
| 询价管理 | ✅ 可用 | Inquiry 模块 |
| 任务管理 | ✅ 可用 | 联动 `completion` |
| 方案中心 | ✅ 可用 | SchemeModule + AI 改写 |
| 成本报价 | ✅ 可用 | 自动算毛利 / 毛利率 |
| 中标结果 | ✅ 可用 | 同步项目状态 |
| 招标解析 | ✅ 可用 | PDF/DOCX + AI 结构化 |
| 全局检索 | ✅ 可用 | 跨项目搜索 |
| 统计分析 | ✅ 可用 | Stats 聚合 |
| 知识库 | ✅ 可用 | 产品库 |
| 用户权限 | ✅ 可用 | 三级角色 + 会话持久化 |
| AI 能力 | ⚠️ 能用但耦合 | 3 处调用直连，仅 OpenAI 兼容 |
| 数据迁移 | ❌ 缺失 | 无 Alembic |
| 容器化 | ❌ 缺失 | 无 Docker |
| 自动化测试 | ❌ 缺失 | 仅 `_smoke.py` |

---

## 4. 已冻结的基线内容

### 4.1 Git 基线提交

```
chore: establish bid-platform v0.1 baseline
```

包含：全部业务源码 + `.gitignore` + `/docs/` 五份文档。

### 4.2 冻结范围

| 类别 | 内容 |
| --- | --- |
| 数据模型 | 12 张表结构不变 |
| 业务逻辑 | `crud.py` 联动重算逻辑不变 |
| API 契约 | 所有 `/api/*` 端点行为不变 |
| 前端 UI | 视觉与交互不变 |
| AI 行为 | `engine=llm / simulated` 双通道行为不变 |

---

## 5. 待解决问题（按优先级）

### P0 — 阻断性

| # | 问题 | 位置 | 影响 |
| --- | --- | --- | --- |
| 1 | OpenAI 协议硬绑定（3 处） | `llm.py:115/128/141` | 无法接入 Claude / Gemini / 豆包 / 灵犀 |
| 2 | CORS `*` + `allow_credentials=True` | `main.py` | 跨域安全漏洞 |
| 3 | 默认弱口令 `123456` 自动写入 | `seed.py:174` | 未授权访问风险 |

### P1 — 重要

| # | 问题 | 影响 |
| --- | --- | --- |
| 4 | 无 DB 迁移工具 | 结构变更靠手工 ALTER，不可回溯 |
| 5 | 无容器化 | 环境不可复现 |
| 6 | 依赖未锁版本 | 构建不确定 |
| 7 | 无远程仓库 | 代码仅存本地，无异地备份 |

### P2 — 优化

| # | 问题 | 影响 |
| --- | --- | --- |
| 8 | 无测试框架 | 重构无安全网 |
| 9 | 无结构化日志 / 监控 | 线上问题难定位 |
| 10 | 临时文件已入库 | `_smoke.py` / `_fake_llm_server.py` |
| 11 | 无配置中心（`.env`） | 配置散落代码 |

---

## 6. 下一步（Phase 1）

### 推荐任务：AI Provider 抽象

**为什么是它**：
- 风险最低 —— 纯新增代码，业务 Router 零改动
- 收益最高 —— 解除 P0-1 硬绑定，是 Gateway / Router 的地基
- 验证简单 —— 3 处调用点行为对比即可

**预计改动**：

| 类型 | 文件 |
| --- | --- |
| 新增 | `backend/ai/__init__.py` |
| 新增 | `backend/ai/types.py`（`UnifiedRequest` / `UnifiedResponse`） |
| 新增 | `backend/ai/exceptions.py` |
| 新增 | `backend/ai/adapters/__init__.py` |
| 新增 | `backend/ai/adapters/base.py` |
| 新增 | `backend/ai/adapters/openai_compat.py` |
| 修改 | `backend/llm.py`（**仅内部实现，对外签名不变**） |
| **不触碰** | `routers/*`、`models.py`、`database.py`、前端全部文件 |

**验收标准**：
1. `llm.chat_json()` 的 3 处调用方行为与改造前完全一致
2. `llm.py:115/128/141` 三处硬绑定移入 `openai_compat.py`
3. 新增适配器不影响 `engine=simulated` 回退通道

---

## 7. 环境速查

| 项 | 值 |
| --- | --- |
| 后端入口 | `backend/main.py` |
| 前端入口 | `frontend/src/main.jsx` |
| 服务端口 | **18080**（8123 被占用，勿改） |
| 开发端口 | 5173（Vite，`/api` 代理到 18080） |
| 数据库 | `backend/bid_platform.db`（SQLite，未入库） |
| Python | `C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe` |
| 默认账号 | `admin` / `manager` / `member`，密码 `123456` |

---

## 8. 相关文档

- [architecture.md](./architecture.md) — 当前真实架构
- [ai-architecture.md](./ai-architecture.md) — 七层目标架构
- [roadmap.md](./roadmap.md) — Phase 0–13 路线图
- [development.md](./development.md) — 开发规范与七项禁止
