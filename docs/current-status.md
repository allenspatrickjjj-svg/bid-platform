# 当前进展补记 — 2026-09-09

V1.0-37 集中配置已完成，全量 631 passed。配置契约、验证与下一项阻塞见 [验收记录](V1.0-37-settings.md)。以下 V0.1 正文保留为历史快照，不代表当前工程进度；当前权威上下文为 PROJECT_CONTEXT.md。

---

# 当前状态快照 — V0.1 基线（UI 里程碑后）

> 快照时间：2026-09-04 14:35
> 基线版本：**V0.1**
> 路线图位置：**Phase 0（基线保护）已完成** · **UI 深空科技主题里程碑已完成**
> 最新提交：`34dd6a9 feat: 深空科技主题 UI 换肤`

---

## 1. 一句话状态

**业务功能完整可用（V0.1 基线已冻结），UI 已全面升级为深空科技主题并通过浏览器实测，AI 层缺乏抽象，基础设施待补齐。具备进入 Phase 1（AI Provider 抽象）的条件。**

---

## 2. 关键指标

| 指标 | 数值 |
| --- | --- |
| 后端 Python 代码 | 1,453 行（11 个业务文件 + 2 个临时文件） |
| 前端代码 | 2,879 行（23 个 .jsx + api.js + styles.css） |
| 前端样式 | styles.css 约 460 行（深空科技主题，全量重写） |
| 数据表 | 12 张 / 98 个字段 |
| API Router | 10 个（9 业务 + 1 认证） |
| 前端页面 | 17 个 |
| AI 调用点 | **3 处**（全部直连 `llm.py`） |
| Git 提交 | **4 次**（init → 品牌命名 → 基线 → UI 换肤） |
| Git 远程 | **无** |
| 测试覆盖 | 0%（仅临时冒烟脚本） |

---

## 3. UI 主题现状（2026-09-04 里程碑）

### 3.1 主题方案

| 项 | 内容 |
| --- | --- |
| 主题名 | **深空科技（Neon Command Deck）** |
| 类型 | 深色 · 大屏指挥风 |
| 背景 | `#070b16` 深空蓝黑 + 44px 网格微纹 + 双角光晕渐变 |
| 主色 | 霓虹青 `#2fc6f7`；品牌渐变 `#22d3ee → #3b82f6 → #8b5cf6` |
| 语义色 | 红 `#fb7185`（风险/中标金额）/ 绿 `#34d399`（成功）/ 琥珀 `#fbbf24`（预警） |
| 面板 | 半透明玻璃拟态 + 顶部 1px 渐变亮线 |
| 动效 | AI 入口呼吸脉冲、KPI hover 上浮发光、进度条流光、步骤条当前节点脉冲、登录页旋转光环、内容进场动画 |

### 3.2 实现方式（零业务改动）

| 层 | 改动 |
| --- | --- |
| `styles.css` | 全量重写（约 460 行），**类名与 CSS 变量名全部向后兼容** |
| 8 个 JSX | 仅硬编码展示色 → CSS 变量（颜色字符串层面） |
| 业务逻辑 | **零改动**（API / 状态 / 数据结构 / 组件结构均未触碰） |
| 新增变量 | `--ic-neutral/blue/green/red/amber`（图标底色）+ `--grad/--glow` |

### 3.3 验证情况

| 项 | 结果 |
| --- | --- |
| `npm run build` | ✅ 成功（JS 263.69KB / CSS 23.89KB） |
| 登录页浏览器实测 | ✅ 完美呈现（网格背景/玻璃卡片/渐变按钮/光环动效） |
| 首页总指挥台实测 | ✅ 完美呈现（发光 KPI/表格/风险雷达/渐变 AI 按钮） |
| 接口链路 | ✅ 登录 / projects / home / ai/config 均正常 |
| 涨红跌绿语义 | ✅ 保持（`.kpi.up` 红 / `.kpi.down` 绿 未改） |
| 已知小问题 | 项目列表「项目名称」列偏窄导致长名折行（**原表格列宽问题，非主题引入**） |

---

## 4. 能力矩阵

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
| **UI 主题** | ✅ **已升级** | **深空科技深色主题（2026-09-04）** |
| AI 能力 | ⚠️ 能用但耦合 | 3 处调用直连，仅 OpenAI 兼容 |
| 数据迁移 | ❌ 缺失 | 无 Alembic |
| 容器化 | ❌ 缺失 | 无 Docker |
| 自动化测试 | ❌ 缺失 | 仅 `_smoke.py` |

---

## 5. 已冻结的基线内容

### 5.1 Git 提交链

```
34dd6a9 feat: 深空科技主题 UI 换肤          ← 最新（2026-09-04）
46e59b4 chore: establish bid-platform v0.1 baseline   ← 基线（2026-09-03）
c50e9f0 feat: 统一 V1.0 产品品牌命名
b77a878 🎉 init: AI 投标作战管理平台
```

### 5.2 冻结范围（V0.1 基线）

| 类别 | 内容 |
| --- | --- |
| 数据模型 | 12 张表结构不变 |
| 业务逻辑 | `crud.py` 联动重算逻辑不变 |
| API 契约 | 所有 `/api/*` 端点行为不变 |
| 前端业务交互 | 不变（仅视觉层换肤，组件结构与逻辑未动） |
| 前端视觉 | 以深空科技主题为准；后续视觉调整须保持业务可读性 |
| AI 行为 | `engine=llm / simulated` 双通道行为不变 |

---

## 6. 待解决问题（按优先级）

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
| 12 | 项目列表「项目名称」列宽过窄 | 长项目名折行，阅读体验受影响 |

---

## 7. 下一步（Phase 1）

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

## 8. 环境速查

| 项 | 值 |
| --- | --- |
| 后端入口 | `backend/main.py` |
| 前端入口 | `frontend/src/main.jsx` |
| 服务端口 | **18080**（8123 被占用，勿改） |
| 开发端口 | 5173（Vite，`/api` 代理到 18080） |
| 数据库 | `backend/bid_platform.db`（SQLite，未入库） |
| Python | `C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/python.exe` |
| 默认账号 | `admin` / `manager` / `member`，密码 `123456` |
| 服务状态 | ⚠️ 当前未运行（需按命令手动启动） |

启动命令：

```bash
cd bid-platform/backend
C:/Users/louka/.workbuddy/binaries/python/envs/default/Scripts/uvicorn main:app --host 127.0.0.1 --port 18080
```

---

## 9. 相关文档

- [architecture.md](./architecture.md) — 当前真实架构
- [ai-architecture.md](./ai-architecture.md) — 七层目标架构
- [roadmap.md](./roadmap.md) — Phase 0–13 路线图
- [development.md](./development.md) — 开发规范与七项禁止
