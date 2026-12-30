# API BATCH 7 · REPAIR-47A-17 / 47A-18 / 47A-19：异常映射收口与兜底 4xx 降级

- 任务：
  - `REPAIR-47A-17` 异常映射收口（28 处 500 回显异常串，含 `PermissionError` 被误映射为 500）
  - `REPAIR-47A-18` 兜底 4xx 降级与回显收口（14 处 `except Exception -> 4xx + str(e)`）
  - `REPAIR-47A-19` 隔离守卫剩余红灯清零
- 完成：`2026-12-06T23:30:43` / `23:57:55` / `2026-12-07T00:01:53`（+08:00）
- HEAD：`f41e77c`（未 stage / 未 commit / 未 push；`git diff --cached` = 0）
- 生产：**零变更**。dev API `18097`（PID 183156）全程未触碰；验收在独立实例 `18113` + 独立 SQLite 上进行。

---

## 1. 结论速览

| 项 | 结果 |
|---|---|
| 新增统一映射模块 | `backend/router_errors.py`（`domain_error` / `authorization_status` / `resolved_classes`） |
| 委托统一映射的 router `_err` | **7 个**（保留原函数名、签名、调用方式） |
| 保留业务码而不整体委托的 | **1 个**（`quality_governance_api._err`，见 §3.4） |
| 500 回显异常串 | AST 普查 **29 处 → 1 处**（余 `safe_errors` 常量，合规） |
| 兜底 `except Exception -> 4xx + str(e)` | 普查 **14 处**，修 **12 处**，豁免 **2 处**（他会话 WIP，见 §4.3） |
| 新增测试 | 47A-17 **127 例** + 47A-18 **19 例**，全绿 |
| HTTP 实机验收（18113） | 47A-17 **14/14 PASS**；47A-18 A/B **决定性对照通过** |
| 前端 | 零改动（全部 `backend/*.py`）；`tsc --noEmit` / `vite build` 仍 exit=0 |

---

## 2. 根因：`PermissionError` 继承 `OSError`

```python
>>> PermissionError.__mro__
(<class 'PermissionError'>, <class 'OSError'>, <class 'Exception'>, ...)
```

它**既不是 `ValueError` 也不是 `LookupError`**。因此任何按

```python
except LookupError -> 404
except ValueError   -> 400
except Exception    -> 500
```

三段式写的异常映射器，都会把授权拒绝（无权限）漏进末端的 500；而 `api_errors` 又对 5xx 下发 `retryable: true`，于是「你没有权限」被翻译成「请稍后重试」——客户端会无限重试一个永远不会成功的请求。

同类陷阱还有**同名不同源**：

```
proposal_generation_orchestrator.PermissionDeniedError(OrchestratorError)
rbac.PermissionDeniedError(RbacError)                      # 两者互不继承
```

`_map_error` 判前者，来自 rbac 的授权异常会穿过全部分支落成 500。这是 47A-13 已记录的陷阱，47A-17 把它固化成静态守卫。

---

## 3. REPAIR-47A-17：统一映射收口

### 3.1 新增模块 `backend/router_errors.py`

| 符号 | 职责 |
|---|---|
| `domain_error(exc) -> HTTPException` | 统一「异常 → HTTP」映射：`HTTPException` 原样返回；rbac / identity 授权拒绝 → 403；域 `NotFound` → 404；`ValueError` → 400；`PermissionError` → 403；未知 → 脱敏 500（`retryable=false`） |
| `authorization_status(exc) -> int \| None` | 只回答「这是不是授权拒绝、该给什么状态码」，供必须保留自有业务码的映射器**前置插入** |
| `resolved_classes()` | 运维/测试自检：返回实际解析到的域异常类清单 |

依赖层次：`router_errors` 只依赖 `safe_errors`；域异常类在**函数体内惰性导入**，避免与路由包加载顺序互锁（实测各模块在**全新解释器**下导入，`resolved_classes()` 均为 **5/5**）。

### 3.2 七个委托函数

`workspace` / `flywheel` / `bid_knowledge_center` / `agent_optimization/api` / `proposal_generation` / `retrospective` / `platform_info` 的 `_err` / `_map_error`：

- 函数名、参数签名（1 个位置参数）、返回类型全部不变；
- 函数体内不再复制异常分类逻辑，改为 `return domain_error(exc)` / `raise domain_error(exc)`；
- `HTTPException` 原样透出：测试断言 `got is original`（7 × 400/403/404/409）。

### 3.3 三条权限分支不合并

| 异常 | 来源 | 映射 |
|---|---|---|
| `rbac.PermissionDeniedError` | RBAC 权限不足 | 403 |
| `identity_bridge.IdentityNotBoundError` | 身份未绑定 | 403 |
| 内置 `PermissionError` | 服务层直接抛 | 403（**47A-17 新增，此前落 500**） |
| 编排器 `PermissionDeniedError` | 编排器内部 | 保持 500（`not issubclass` 断言钉住，不混判） |

### 3.4 唯一不整体委托的映射器

`routers/quality_governance_api.py::_err` 必须保留两个业务码：

- `SQLAlchemyError → 503 QUALITY_REMEDIATION_STORAGE_UNAVAILABLE`
- 其余 → `500 QUALITY_GOVERNANCE_ERROR`

整体换成 `domain_error` 会把 503 降级成 500 并丢掉业务码（违反本任务第 7 条）。改为**插入授权前置分支**：

```python
    auth_status = authorization_status(exc)
    if auth_status is not None:
        return HTTPException(auth_status, str(exc))
```

并补 5 例行为断言：`PermissionError`/rbac/identity → 403 而非 500；409/404/400 语义不变；`OperationalError → 503` 且 detail 中不含 `SELECT 1` / `disk I/O` / `Traceback`；未知异常 → 500 且 `code=QUALITY_GOVERNANCE_ERROR`、`"DSN postgresql://u:p@h/db"` 不出现。

### 3.5 静态守卫（防复发）

`backend/tests/test_repair47a17_error_mapping_sweep.py`：

| 守卫 | 作用 |
|---|---|
| `test_no_500_echoes_raw_exception` | AST 扫描「500 且 detail 含异常串」，含自检 |
| `test_no_three_part_mapper_without_permission_branch` | 三段式（`LookupError`+`ValueError`+500）必须处理授权语义 |
| `test_no_new_hand_written_mapper_appears` | 手写三段式全集必须恒等于 allowlist |
| `test_allowlist_is_not_stale` | 反向：登记过但已不存在的条目要清理，避免清单变免死金牌 |
| 反向自检 | 「就地判 `PermissionError`」与「委托 `authorization_status`」两条合法修法都不得被误伤 |

> 守卫按**意图**判定（`AUTH_DELEGATES = {"authorization_status", "domain_error"}`），而不是只认 `PermissionError` 字面量——否则「改对了写法」反而报红。该守卫在真实使用中抓红 1 次，直接发现第 8 处复制。

---

## 4. REPAIR-47A-18：兜底 4xx 降级

### 4.1 普查口径

AST 筛「`except Exception` / 裸 `except`，体内抛 **4xx** 且 `detail` 回显异常串（`str(e)` / f-string）」，命中 **14 处**。这类写法的双重危害：

1. **语义降级**——把授权拒绝（403）、数据库故障、编程缺陷统统改写成 400/404，让调用方以为是自己传错了参数；
2. **信息泄露**——把内部异常原文（含 SQL、DSN、文件路径）回显给客户端。

### 4.2 修法

保留**已声明的域分支**（`ValueError → 404`、`PriceRuleError → 400`、`ResultPipelineError → 400`、`MCPError → 400`、`_TenderNotFound → 404`），只把兜底换成：

- `internal_error(exc, event=...)` → 脱敏 500 + 白名单日志（只记类名）
- `domain_error(exc)` → 业务 400/404/403，未知 500

新增 `MCPScopeError → 403`（作用域不足属授权拒绝，原为落进 `MCPError → 400`）。

修复文件：`context_intelligence/api.py`（2 处）、`routers/price_eval.py`（3 处）、`routers/agent_execution.py`、`routers/mcp.py`、`routers/external_dispatch.py`、`routers/v11.py`、`routers/knowledge_flywheel.py`、`routers/knowledge_quality.py`。

### 4.3 两处豁免（他会话 WIP）

`routers/ai.py::approve_review` / `::reject_review` —— 该文件正被其他会话未提交回改（APPLY-01C 回退中），本轮**禁止修改其工作树**。已登记进 `ALLOWED_BROAD_FALLBACK` 并写明理由，配 `test_allowlist_is_not_stale` 防止条目僵化。

### 4.4 决定性 A/B（同一隔离实例 18113，重启前后）

**修前（旧码）：**

```http
POST /api/price-eval/curve        (零权限租户 4)
HTTP/1.1 400 BAD_REQUEST
{"detail": "403: 缺少 project.read 权限", "error_code": "BAD_REQUEST", ...}
```

`except Exception` 把 `_authz` 抛出的 `HTTPException(403)` 一并吞掉，改写成 400，并把 `HTTPException.__str__`（`"403: ..."`）回显给调用方。

**修后（新码，同一实例重启）：**

```http
POST /api/price-eval/curve        (零权限租户 4)
HTTP/1.1 403 FORBIDDEN
{"detail": "缺少 project.read 权限", "error_code": "FORBIDDEN", ...}
```

**未被收紧的对照（语义应保持不变）：**

```http
POST /api/price-eval/curve        (区间非法)
HTTP/1.1 400 BAD_REQUEST
{"detail": "报价区间上界必须大于下界", ...}
```

```http
POST /api/price-eval/projects/1/export.xlsx   (零权限) → 403
GET  /api/context/projects/1                  (零权限) → 403
```

### 4.5 服务端日志（正式验收证据）

`18113` 第二代实例 stderr 原文（后台任务 `wReECU`，PID **188248**）：

```
15:48:16  Uvicorn running on http://127.0.0.1:18113  (process 188248)
15:48:16  database initialized  outcome=skipped       (BID_AUTO_MIGRATE=0)
15:48:30  POST /api/price-eval/curve                   403
15:48:30  POST /api/price-eval/curve                   400
15:48:30  POST /api/price-eval/projects/1/export.xlsx  403
15:48:30  GET  /api/context/projects/1                 403
```

该日志是**服务端侧独立凭证**：状态码序列与客户端探测完全一致（403 / 400 / 403 / 403），且证明实例以 `outcome=skipped` 启动（未对真实库做迁移），与「生产零变更」一致。

### 4.6 后台通知归属（非故障）

| 任务 | exit | 归属 | 处置 |
|---|---|---|---|
| `gmMGtn` | 0 | 首次 `&` 复离启动尝试（日志空、netstat 无记录，未真正起服务） | 已弃用，改用 `exec` + 后台托管 |
| `uzZO5F` | 3 | 第一代 18113 实例，A/B 对照后被主动 `Stop-Process` | 启停记录，非故障 |
| `wReECU` | 127 | 第二代 18113 实例（PID 188248），验收后被主动停止 | 启停记录，非故障 |

**未为消除通知而重启或清理任何实例**；两实例当前均无监听。

---

## 5. 新增测试

### `test_repair47a17_error_mapping_sweep.py`（127 例）

| 类 | 例数 | 内容 |
|---|---|---|
| 7 × 4 契约矩阵 | 28 | 每个委托函数 × {业务错误 400/404/409、授权拒绝 403} |
| 7 × 4 passthrough | 28 | `HTTPException` 原样透出（`got is original`） |
| 7 脱敏 | 7 | 未知异常 → 500，`retryable is False`，异常串不出现 |
| 7 × 2 信封 | 14 | `error_body(500)` 字段完整性 |
| 第 8 处行为 | 5 | `quality_governance_api._err` |
| 静态守卫 + 自检 | 其余 | 见 §3.5 |

### `test_repair47a18_fallback_4xx.py`（19 例）

- 静态守卫：兜底 `except` 内 4xx 回显扫描
- 3 条自检：违规样例必被抓红 / 显式域分支不误伤 / allowlist 无僵尸条目
- 真实 HTTP 契约：context 500/403/400、curve 500/400/403、xlsx 500、mcp 500/403/400
- 孤儿模块事实断言：见 §6

### 统计口径

pytest 输出在沙箱中被吞，统一走 `--junitxml` + `ElementTree` 解析真实计数；旗标与 CI 同级：

```
-W error
-W "ignore::starlette.exceptions.StarletteDeprecationWarning"
-W "ignore:The anyio.abc.BlockingPortal alias is deprecated"
-W "ignore::pytest.PytestUnraisableExceptionWarning"
```

---

## 6. 孤儿 router：只做了静态修复（诚实标注）

| 文件 | 不可导入原因 | 是否挂载 |
|---|---|---|
| `routers/knowledge_flywheel.py` | `from auth import require_permission` → `auth.py` 无此符号 | 否 |
| `routers/knowledge_quality.py` | `from security import ...` → **全仓无 `security` 模块** | 否 |

这两个模块本就不可导入、`main.py` 未挂载、全仓无导入方。其兜底修复**只能静态成立**，不会改变任何线上行为。因此测试不写「修好了」而写事实：

- `test_module_is_not_importable`（`pytest.raises(ImportError/MissingModuleError)`）
- `test_module_is_not_mounted`（一旦被挂载，本测试变红，提醒补 HTTP 覆盖）
- `test_fallback_now_sanitizes_in_source`（源码层断言 `internal_error(` 或 `domain_error(` 存在）

处置裁决（方案 A 接线 / B 删除 / C 保持）属破坏性或契约性决策 → 挂 `REPAIR-47A-20 = NEEDS_APPROVAL`，**未擅自删除**。

---

## 7. REPAIR-47A-19：隔离守卫余红清零

两类红灯性质完全不同，此前连续两轮修复波都以「他会话未跟踪文件」为由跳过：

| 文件 | 性质 | 处置 |
|---|---|---|
| `test_repair33a_pool_timeout.py` | **真问题**：模块级 `from database import engine` + 恒真断言，收集期即把引擎绑到真实库 | 删除导入与恒真断言 |
| `test_repair43_provider_chain.py` / `test_repair45_permission_matrix.py` | **假阳性**：内存库局部变量名为 `engine`，守卫按**纯文本**匹配（连注释也命中） | 按既有 `tmp_engine` 约定改名，行为零变化；注释同步改写为不含被扫描字面量 |

结果：`test_test_isolation.py` + 43 + 45 = **23 例 0 失败 0 错误 0 skip**（此前 2 红）。

---

## 8. 回归汇总（全部 CI 同级旗标）

| 范围 | 结果 |
|---|---|
| 47A-17 契约 | **127 例 0 失败** |
| 异常映射专项（42 / 33a / 47A-13/16/17） | **183 例 0 失败 0 错误 0 skip**（3m43s） |
| 权限与租户隔离（47A-45 + security_tenant×4 + f2_05 + 3 契约） | **135 例 0 失败**（7m35s） |
| 全局相关（40 套件） | **612 例 1 失败 0 错误 0 skip**（6m56s），唯一红为他会话 WIP |
| 47A-18 | **19 例 0 失败** |
| 47A-18 相关域（19 套件） | **347 例 0 失败 0 错误 0 skip**（6m51s） |
| 47A-12/13/16/17/18 合并 | **247 例 0 失败 0 错误 0 skip**（2m57s） |
| 隔离守卫 + 43 + 45 | **23 例 0 失败** |
| 前端 | `tsc --noEmit` **exit=0**；`vite build` **exit=0**（仓外 `--outDir`，2018 模块 / 16.47s） |

**唯一红灯归属（非本轮引入，未修）**：`test_phase42_audit_coverage.py::test_service_layer_audit_chain[ai.py]`

```
git show HEAD:backend/routers/ai.py | grep apply_review  →  def apply_review（存在）
grep apply_review backend/routers/ai.py                  →  （工作树已消失）
写路由集合复算：HEAD 8 个 / 工作树 7 个；git diff: -64/+6
```

结论：`backend/routers/ai.py` 被**其他会话未提交**回退 APPLY-01C。本轮未改该文件、未修他人 WIP。

---

## 9. 局限

1. `PermissionError → 403` 在 7 个 router **无 HTTP 可达路径**（服务层实际抛 `LookupError`/`ValueError`），仅单元契约覆盖；`quality_governance` 的 `authorization_status` 分支同理。
2. `proposal_generation._map_error` 的 rbac 分支仍未构造真实调用路径，属「潜在缺口」而非「已复现缺陷」。
3. `external_dispatch.process` 与 `v11.doc_autofill` 两处只有静态守卫 + 域回归，未构造注入式 HTTP 用例。
4. 未知异常路径实机不可自然触发（与 47A-16 同源），实机只验证了「确定性能到达的 4xx」。
5. 未跑全量 4320 例、未做 PG16（本轮零迁移，纯异常映射，方言无关）。
6. 孤儿 router 的兜底修复只静态成立，不改变线上行为（见 §6）。
7. 前端零改动，因此只做 `tsc` + `build` 的「未被破坏」证明，不宣称前端功能验证。

---

## 10. 三条经验

1. **`PermissionError` 继承 `OSError` 这件事，会让「看起来写全了」的三段式映射器静默漏掉全部授权拒绝。** 判断异常处理是否完整，不能只看「有没有 except 分支」，要看**类型树的实际形状**——`ValueError`/`LookupError` 两条分支覆盖不到 `OSError` 这一整支。凡按异常名做分派的代码，都该先 `print(exc.__mro__)` 确认一次。
2. **把「语义降级」和「信息泄露」分开记账，才看得出兜底 `except Exception -> 4xx` 的真实危害。** 只看语义，会认为「反正都是客户端错误」；只看泄露，会以为「脱敏掉就好了」。两者叠加才是：调用方拿到 400 以为自己参数错了（不会去申请权限），同时还能在 detail 里读到内部 SQL——既误导又漏。
3. **静态守卫必须先自检「合法修法不被误伤」，否则守卫本身会变成修复的阻力。** 47A-17 的守卫首版只认 `PermissionError` 字面量，改对写法反而报红，逼着守卫升级为认「意图」（就地判 / 委托 `authorization_status`）。守卫的价值在于让**未来的错误**变红，而不是让**当下的正确**变红。
