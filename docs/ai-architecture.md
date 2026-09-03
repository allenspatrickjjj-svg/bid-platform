# AI 架构文档 — 企业投标智能中枢

> 本文描述**未来目标架构**（To-Be），当前实现见 [architecture.md](./architecture.md)。
> 落地节奏见 [roadmap.md](./roadmap.md)（Phase 1–4）。
> **本文档为设计蓝图，V0.1 基线阶段不实施任何改造。**

---

## 1. AI 定位

| 项 | 内容 |
| --- | --- |
| 对外统一表述 | **企业投标智能中枢** |
| 设计目标 | 业务模块接入 AI 时**零感知模型差异**；新增模型**不改业务代码** |
| 核心原则 | 配置驱动 · 协议归一 · 可观测 · 可回退 · 可迁移 |

---

## 2. 目标架构：七层链路

```
┌─────────────────────────────────────────────────────────────┐
│  ① Business Module                                          │
│     routers/ai.py  routers/biddoc.py  （未来更多业务模块）    │
│     职责：描述「我要什么」，不关心「用哪个模型」              │
└───────────────────────────┬─────────────────────────────────┘
                            │  ai.execute("bid_doc_parse", ctx)
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ② AI Service（能力层 / 用例编排）                           │
│     backend/ai/service.py                                   │
│     · 定义业务能力：doc_parse / rewrite / strategy / ...     │
│     · 组装 Prompt、校验输出 Schema、业务级后处理              │
│     · 屏蔽下层所有模型细节，对业务暴露统一函数                │
└───────────────────────────┬─────────────────────────────────┘
                            │  gateway.complete(request)
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ③ AI Gateway（统一网关）                                    │
│     backend/ai/gateway.py                                   │
│     · 统一鉴权与配额（Quota / Rate Limit）                    │
│     · 请求/响应日志、TraceID、成本统计                        │
│     · 缓存（先本地，后 Redis）                                │
│     · 熔断与降级（Fallback → simulated 规则引擎）             │
└───────────────────────────┬─────────────────────────────────┘
                            │  router.route(request)
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ④ Model Router（路由与策略）                                │
│     backend/ai/router.py                                    │
│     · 按 能力标签/成本/延迟/健康度 选择模型                   │
│     · 策略：primary → fallback → degraded                    │
│     · 灰度分流、A/B、按租户/项目路由                          │
└───────────────────────────┬─────────────────────────────────┘
                            │  registry.get(provider_id)
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ⑤ Provider Registry（注册中心）                             │
│     backend/ai/registry.py                                  │
│     · Provider 元数据：id / 能力 / 限流 / 价格 / 健康状态     │
│     · 配置驱动（DB 或配置文件），运行时可热更新                │
│     · 支持：OpenAI / Claude / Gemini / 豆包 / 灵犀 / 中转站   │
└───────────────────────────┬─────────────────────────────────┘
                            │  adapter.complete(req)  ← 协议归一
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ⑥ Provider Adapter（协议适配层）                            │
│     backend/ai/adapters/                                    │
│     · base.py            统一接口 BaseAdapter.complete()     │
│     · openai_compat.py   OpenAI 兼容（DeepSeek/通义/智谱/Kimi│
│     · anthropic.py       Claude /messages 协议               │
│     · gemini.py          Google Gemini 原生协议              │
│     · doubao.py          豆包（火山引擎）                     │
│     · lingxi.py          灵犀                                │
│     · relay.py           第三方 AI 中转站                     │
└───────────────────────────┬─────────────────────────────────┘
                            │  HTTPS
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  ⑦ Specific Model API（具体模型服务）                        │
│     api.openai.com / api.anthropic.com / generativelanguage  │
│     api.deepseek.com / ark.cn-beijing.volces.com / ...       │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. 各层职责与设计要点

### ① Business Module（业务模块）

**现状**：`routers/ai.py` / `routers/biddoc.py` 直接 `from llm import chat_json`（3 处调用点）。

**目标**：改为调用 `ai_service`，业务代码不再出现任何模型相关字样。

```python
# 目标形态（示意，V0.1 不实施）
from ai.service import ai_service

result = await ai_service.execute(
    capability="bid_doc_parse",
    context={"text": doc_text},
)
```

### ② AI Service（能力层）

**新增目录**：`backend/ai/service.py`

| 能力 ID | 对应业务 | 来源 |
| --- | --- | --- |
| `bid_doc_parse` | 招标文件结构化解析 | 现 `biddoc.py:248` |
| `module_rewrite` | 方案模块文本改写 | 现 `ai.py:148` |
| `strategy_suggest` | 评分点策略建议 | 现 `ai.py:214` |
| `product_match` | 产品选型匹配 | 未来 |
| `risk_review` | 投标风险审查 | 未来 |

职责：Prompt 模板管理 → 输出 Schema 校验 → 业务后处理 → 统一结果对象。

### ③ AI Gateway（统一网关）

**新增文件**：`backend/ai/gateway.py`

| 能力 | Phase 2 最小实现 | 后续增强 |
| --- | --- | --- |
| 鉴权 | 复用现有 `get_current_user` | 租户 / API Key 维度 |
| 限流 | 进程内计数 | Redis 令牌桶（Phase 6+） |
| 日志 | 结构化落库 `ai_call_logs` | TraceID 链路追踪 |
| 缓存 | 进程内 LRU（key = 能力+入参哈希） | Redis（Phase 6+） |
| 熔断 | 连续失败 N 次 → 降级 | 滑动窗口 |
| 降级 | **Fallback → simulated 规则引擎** | 保留现有双通道优势 |
| 成本 | 记录 token 与费用 | 按项目/租户报表 |

### ④ Model Router（路由与策略）

**新增文件**：`backend/ai/router.py`

路由决策输入：能力标签（`supports_json` / `max_context`）、成本、延迟、健康度、租户策略。

```yaml
# 策略示意
capability: bid_doc_parse
  primary:  deepseek-chat        # 便宜、中文好
  fallback: qwen-max
  degraded: simulated            # 全部失败 → 规则引擎
```

灰度能力：按项目 / 用户 / 百分比分流，支持 A/B 对比。

### ⑤ Provider Registry（注册中心）

**新增文件**：`backend/ai/registry.py`

Provider 元数据结构：

| 字段 | 说明 |
| --- | --- |
| `id` | 唯一标识（如 `deepseek`、`claude-3-5`） |
| `display_name` | 展示名 |
| `adapter` | 使用的适配器类名 |
| `base_url` / `model` | 接入参数 |
| `api_key_ref` | **密钥引用**（不落明文，指向密钥源） |
| `capabilities` | `json_mode` / `vision` / `long_context` / `function_call` |
| `pricing` | 输入 / 输出单价（成本统计） |
| `limits` | RPM / TPM / 并发 |
| `health` | 健康度评分与最近心跳 |
| `enabled` | 启停开关 |

**关键**：新增模型 = 在 Registry 加一条配置（或复用 `openai_compat` 适配器），**业务模块零改动**。

### ⑥ Provider Adapter（协议适配层）

**新增目录**：`backend/ai/adapters/`

统一接口：

```python
class BaseAdapter(ABC):
    @abstractmethod
    def complete(self, req: UnifiedRequest) -> UnifiedResponse: ...
    @abstractmethod
    def health_check(self) -> bool: ...
```

`UnifiedRequest` / `UnifiedResponse` 是与协议无关的内部数据结构，
**彻底消除** `llm.py` 中 3 处 OpenAI 硬绑定：

| 现状硬绑定 | 位置 | 目标 |
| --- | --- | --- |
| `/chat/completions` 端点拼接 | `llm.py:115` | 各 Adapter 自行决定端点 |
| `response_format: json_object` | `llm.py:128` | 统一为 `UnifiedRequest.json_mode` 标记 |
| `choices[0].message.content` | `llm.py:141` | 各 Adapter 归一为 `UnifiedResponse.text` |

**适配器计划**：

| 适配器 | 覆盖 | 优先级 |
| --- | --- | --- |
| `openai_compat.py` | DeepSeek / 通义 / 智谱 / Kimi / 各类中转站 | P0（现有 5 预设直接迁入） |
| `anthropic.py` | Claude 全系 | P1 |
| `gemini.py` | Google Gemini | P1 |
| `doubao.py` | 豆包（火山引擎） | P1 |
| `lingxi.py` | 灵犀 | P2 |
| `relay.py` | 第三方 AI 中转站（多模型聚合） | P2 |

### ⑦ Specific Model API

外部服务，非本项目代码。由 Adapter 负责协议适配。

---

## 4. 目标目录结构

```
backend/
├── ai/                          # 【新增】AI 平台核心，与业务解耦
│   ├── __init__.py
│   ├── types.py                 # UnifiedRequest / UnifiedResponse / AIResult
│   ├── service.py               # ② AI Service：能力编排
│   ├── gateway.py               # ③ AI Gateway：鉴权/限流/日志/缓存/降级
│   ├── router.py                # ④ Model Router：路由与策略
│   ├── registry.py              # ⑤ Provider Registry
│   ├── config.py                # 配置加载（后续迁至配置中心）
│   ├── exceptions.py            # 统一异常体系
│   └── adapters/                # ⑥ Provider Adapter
│       ├── __init__.py
│       ├── base.py              # BaseAdapter 抽象基类
│       ├── openai_compat.py
│       ├── anthropic.py
│       ├── gemini.py
│       ├── doubao.py
│       ├── lingxi.py
│       └── relay.py
├── llm.py                       # 【V0.1 保留】基线适配器，Phase 1 后转为 openai_compat 的薄封装
├── routers/                     # 业务模块（逐步从 llm.py 迁移到 ai.service）
├── models.py  database.py  auth.py  docparse.py  seed.py  main.py
```

> **迁移期共存**：`ai/` 与 `llm.py` 将长期并存。业务 Router 逐个切换，
> 切换一个验证一个，未切换的继续用 `llm.py`，**不搞一次性替换**。

---

## 5. 渐进式迁移路径

```
【现在】V0.1 基线
  Business Router ──► llm.chat_json()                （3 处调用点）

【Phase 1】Provider 抽象（新建，不改旧）
  Business Router ──► llm.chat_json()                （不动，继续运行）
  llm.py         ──► ai/adapters/openai_compat.py     （llm.py 内部改为调用 Adapter）

【Phase 2】AI Gateway
  Business Router ──► llm.chat_json()                （不动）
  llm.py         ──► ai.gateway ──► adapter          （插入网关层）

【Phase 3】Model Router + Registry
  Business Router ──► llm.chat_json()                （不动）
  llm.py ──► gateway ──► router ──► registry ──► adapter

【Phase 4】AI Service 收口（业务开始切换，逐个迁移）
  Business Router ──► ai.service ──► gateway ──► router ──► registry ──► adapter
                       ▲
                       3 处调用点逐个切换：biddoc.py:248 → ai.py:148 → ai.py:214
                       每切换一个，立即回归验证

【终态】
  llm.py 降级为兼容垫片（deprecated），确认无引用后移除
```

**核心纪律**：每一阶段结束，旧功能必须仍可完整运行。

---

## 6. 设计原则

| 原则 | 说明 |
| --- | --- |
| **新增优先于修改** | 每阶段以「新增目录/文件」为主，最小化对既有代码的改动 |
| **协议归一** | 内外隔离：内部用 `UnifiedRequest/Response`，外部协议差异封死在 Adapter |
| **配置驱动** | 新增模型靠配置，不靠改代码 |
| **永远可降级** | 保留并强化现有 `engine=simulated` 双通道，任何 AI 故障不阻断业务 |
| **可观测优先** | Gateway 从第一天就记录调用日志、token、成本、耗时 |
| **密钥不落码** | API Key 只存 `llm_config.json`（已 gitignore）或环境变量，Registry 仅存引用 |
| **单端口不变** | 架构升级不改变 FastAPI 单端口 18080 托管形态 |
| **SQLite 不变** | 本阶段及 Phase 1–4 继续使用 SQLite，Phase 5 才评估 PostgreSQL |

---

## 7. 当前差距摘要

| 目标层 | 现状 | 差距等级 |
| --- | --- | --- |
| ② AI Service | 无，业务直接调 LLM | 高 |
| ③ AI Gateway | 无 | 高 |
| ④ Model Router | 无 | 高 |
| ⑤ Provider Registry | 无（仅 `llm.py` 内 5 个静态 PRESETS） | 高 |
| ⑥ Provider Adapter | 无（`llm.py` 硬绑定 OpenAI 协议） | **最高（P0）** |
| ⑦ 多模型支持 | 仅 OpenAI 兼容，Claude/Gemini/豆包/灵犀均不支持 | 高 |

详见 [roadmap.md](./roadmap.md) Phase 1–4。
