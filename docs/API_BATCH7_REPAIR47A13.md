# API BATCH 7 · REPAIR-47A-13：错误码映射普查

- 任务：`错误码映射普查：确定性错误不得标 retryable:true`
- 领取：2026-12-06T21:09:35+08:00
- HEAD：`f41e77c`（未 stage / 未 commit / 未 push）

---

## 1. 结论速览

| 项 | 结果 |
|---|---|
| 仓库内「异常 → HTTP」映射函数 | **5 个**（含 2 个全局兜底） |
| 真实映射函数（有 isinstance 分派） | **3 个**：workspace / flywheel / proposal_generation |
| 存在「确定性错误落 500」缺口的 | **2 个百分点**（flywheel 已于 47A-12 修；proposal_generation 本轮修） |
| 新增契约测试 | `test_repair47a13_error_mapping_census.py` **17 例**，全通过 |
| 回归 | 7 个套件 **126 例 0 失败 0 错误 0 skip**（198s） |
| 全局 `RETRYABLE` 策略 | **未改**（属契约决策，见 §5） |

---

## 2. 普查方法

用 AST 遍历 `backend/routers/*.py` 与 `backend/*.py`，筛出「返回 `HTTPException`
且含 `status_code=500` 分支」的函数，再提取其 `isinstance(x, T)` 判定的类型集合：

```
mappers=5
routers/flywheel.py:50:_err                 codes=400,403,404,409,500
routers/proposal_generation.py:102:_map_error codes=400,403,404,409,500,502
routers/retrospective.py:59:_err            codes=400,404,409,500
api_errors.py:93:unhandled_exception_handler codes=500
safe_errors.py:20:internal_error            codes=500
```

> 首版脚本用 `except` 子句提取类型，得到 `handled=[]` 全空——因为这批函数用
> `if isinstance(...): return` 分派而非 try/except。工具本身先自检过一次，
> 才拿到真实矩阵（与 47A-11 探针 `HITS.add(list)` 的教训同型）。

---

## 3. 巡检结果矩阵

| 映射函数 | PermissionDeniedError | IdentityNotBoundError | 域 NotFound | 域 Lifecycle | 判定 |
|---|---|---|---|---|---|
| `routers/workspace.py:_err` | 403 ✅ | 403 ✅ | 404 ✅ | 400 ✅ | **正确（参考实现）** |
| `routers/flywheel.py:_err` | **500** → 403 ✅ | **500** → 403 ✅ | 404 ✅ | — | **47A-12 已修** |
| `routers/proposal_generation.py:_map_error` | 仅认编排器版 → **rbac 版 500** | **500** | 404 ✅ | 409 ✅ | **本轮修** |
| `routers/retrospective.py:_err` | N/A（不调 assert_permission） | N/A | 404 ✅ | 409 ✅ | 无需改 |
| `api_errors` / `safe_errors` | 全局兜底，不参与分派 | — | — | — | 见 §5 |

---

## 4. 本轮修复：proposal_generation 的「同名不同源」陷阱

### 4.1 问题

`routers/proposal_generation.py:45-55` 从**编排器**导入 `PermissionDeniedError`：

```python
from proposal_generation_orchestrator import (
    ...
    PermissionDeniedError,     # ← 编排器自己的，继承 OrchestratorError
    ...
)
```

而 `rbac.PermissionDeniedError` 是**另一个类**，两者无继承关系：

```
proposal_generation_orchestrator.PermissionDeniedError(OrchestratorError)
rbac.PermissionDeniedError(RbacError)
```

`_map_error` 用前者做判定，因此任何来自 rbac 的授权异常都会穿过全部
`isinstance` 分支，落到：

```python
return HTTPException(status_code=500, detail=f"Proposal generation failed: {exc}")
```

`api_errors` 再把 500 标成 `retryable: true` —— 又一次把"没权限"说成"请重试"。

### 4.2 当前可达性（诚实标注）

现状下**未构造出可达路径**：`_orchestrator()` 内部只抛编排器版异常，
`_authorize()` 用 `has_permission()` 判定后抛自己的类型。
因此这是**潜在的**而非已发生的线上缺陷。

修它的理由是**成本 3 行、收益是堵死未来的静默降级**：只要有人在端点 try 块里
新增一次 rbac 调用，异常就会无声变成 500。

### 4.3 修复

```python
    # REPAIR-47A-13：上面这行判的是编排器自己的 PermissionDeniedError。
    # rbac 的同类异常与它无继承关系，一旦端点 try 块内新增 rbac 授权调用，
    # 异常会穿过全部分支落成 500 并被标 retryable:true。
    from rbac import PermissionDeniedError as _RbacPermissionDenied
    from identity_bridge import IdentityNotBoundError as _IdentityNotBound
    if isinstance(exc, (_RbacPermissionDenied, _IdentityNotBound)):
        return HTTPException(status_code=403, detail=str(exc))
```

放在编排器分支之后、`OrchestratorError → 400` 之前，保持既有判定顺序不变。

---

## 5. 全局 `RETRYABLE` 策略：分析但不改（待裁）

`api_errors.py`：

```python
RETRYABLE = {429, 500, 502, 503, 504}
```

即**所有 500 自动带 `retryable: true`**。这正是前两轮两个缺陷"看起来像瞬时故障"
的直接原因。

**为什么不改**：

1. 这是对外错误契约（`docs` 与 `test_repair42_error_contract.py` 锁定 500 的
   `error_code=INTERNAL_ERROR`），前端可能据此自动重试；
2. 改它属**策略决策**，不是修 bug。本轮两次修复已经把"确定性错误"从 500 上
   移走，该常量对已修路径不再起作用；
3. 真正未决的是：**未捕获异常（真 bug）该不该标 retryable**。
   直觉上不该（重试空指针没有意义），但这会影响客户端行为，需单独裁决。

**建议（供决策）**：在 `unhandled_exception_handler` 显式传
`retryable=False`，保留 `RETRYABLE` 对 429/502/503/504 的既有语义。
改动面 1 行 + 1 条断言，可回滚。

---

## 6. 新增测试：17 例

文件 `backend/tests/test_repair47a13_error_mapping_census.py`

| 类 | 例数 | 内容 |
|---|---|---|
| `TestDeterministicErrorsNever500` | 9 | 3 个 mapper × {PermissionDenied→403, IdentityNotBound→403, 确定性异常 <500} |
| `TestDomainNotFoundAndLifecycle` | 5 | flywheel 跨租户 404；编排器 PlanNotFound 404 / InvalidTransition 409 / PermissionDenied 403（**并断言子类关系未变**，防判定顺序被写反）；复盘三码 |
| `TestAssertPermissionIsMapped` | 3 | 静态守卫：调 `assert_permission()` 的 router 必须处理 `PermissionDeniedError` 且映射 403；flywheel 回归守卫（修复不得被回退，兜底 500 保留） |

设计要点：
- 断言用 `mapper(exc)` 直接调用，不经过 HTTP —— 这样能覆盖"未被任何端点引用"的
  分支，而 HTTP 测试只能覆盖已挂载路径；
- `test_proposal_permission_denied_does_not_fall_into_orchestrator_400` 同时断言
  `issubclass(PermissionDeniedError, OrchestratorError)`：若未来类关系变化，
  该断言会先失败并提示复核，而不是静默放过。

---

## 7. 回归

```
tests=126 failures=0 errors=0 skipped=0   time≈198s   exit=0
```

含：`test_repair47a12_zero_coverage_gates`(46) + `test_repair47a13_...`(17) +
`test_proposal_generation` + `test_proposal_generation_api` +
`test_proposal_external_result` + `test_proposal_task_package` +
`test_repair42_error_contract`。

47A-12 的 46 例在本次改动后仍全绿，说明新增 rbac 分支未改变既有的
403/404/409 判定顺序。

---

## 8. 局限

1. **未做运行时探针**证明 `rbac.PermissionDeniedError` 是否真的能到达
   `_map_error`。当前结论是静态分析 + 读码，即"潜在缺口"而非"已发生缺陷"，
   与 47A-12 的两处**已复现**缺陷性质不同，不应混为一谈。
2. 普查只覆盖 `routers/` 与 `backend/` 顶层。`backend/ai_infra/`、
   `backend/agent_optimization/`、`backend/context_intelligence/` 等子包内若有
   自己的错误映射，未纳入（AST 脚本可按同法扩展）。
3. `api_errors.RETRYABLE` 未改，`retryable:true` 仍会出现在真正的未捕获异常上。

---

## 9. 三条经验

1. **同名不同源是 Python 里最难靠读码发现的陷阱。** `PermissionDeniedError`
   在编排器与 rbac 各有一个、互不继承，`_map_error` 看起来"已经处理了权限异常"，
   实际只处理了一半。凡是"看起来已经处理过"的分支，都要顺手确认 `import` 行
   指向的是哪一个类。
2. **静态守卫比逐个补分支更能防止复发。** 本次的核心产物不是那 3 行映射，而是
   `test_every_router_using_assert_permission_maps_the_error` —— 它把"新增一次
   rbac 调用却忘了补映射"这种未来错误变成红灯，而不是又一次线上 500。
3. **区分"已复现缺陷"与"潜在缺口"，报告里必须分开写。** 47A-12 的两处有真实
   500 响应体为证；本轮的 proposal_generation 只是可达性尚未构造出来。
   把两者都写成"修复了一个 bug"会虚增战果，也会让后续排查误判风险面。
