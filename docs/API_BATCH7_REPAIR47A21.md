# API BATCH 7 · REPAIR-47A-21：审计写入失败不得静默吞掉

- 任务：`审计写入失败静默吞异常（_audit 用 except Exception: pass）`
- 领取 → 完成：`2026-12-07T09:00:29` → `09:03:37`（+08:00）
- HEAD：`f41e77c`（未 stage / 未 commit / 未 push；`git diff --cached` = 0）
- 生产：零变更（纯 `backend/` 两个 router + 一个新测试文件）

---

## 1. 结论速览

| 项 | 结果 |
|---|---|
| `def _audit` 助手总数 | **31 个**（可解析出失败处理逻辑的） |
| 失败时无 `try`（fail loud、可见） | **28** |
| 失败时 `except Exception: pass`（静默） | **2** → 本轮修 |
| 失败时 `raise`（明确不吞） | **1**（`mcp_tools`） |
| 新增测试 | `test_repair47a21_audit_swallow.py` **9 例**，全绿 |
| 回归 | 80 例 1 失败 0 错误 0 skip（唯一红为他会话 WIP，见 §6） |
| 前端 | 零改动，无需 `tsc` / `vite build` |

两个静默点：

```
routers/import_intel.py:_audit       except Exception: pass
routers/scoring_workbench.py:_audit  except Exception: pass
```

---

## 2. 为什么这不是「只是少了一行日志」

### 2.1 注释与实现不符

`import_intel._audit` 的注释原文：

```python
    except Exception:  # noqa: BLE001
        # 审计失败不阻断导入，但会在结构化日志里留下异常
        pass
```

承诺「会在结构化日志里留下异常」，实际 `pass` —— 一行日志都不会产生。

### 2.2 静态守卫证明不了运行时

`tests/test_phase42_audit_coverage.py`（Phase 42 审计覆盖守卫）**全部是 AST 静态断言**：

```
test_covered_module_has_no_unaudited_write     断言写端点调用了审计
test_covered_modules_have_audit_helper_visible 断言 _audit 助手存在
test_service_layer_audit_chain                 断言路由→服务方法→action 链路
```

它们能证明**审计调用写在代码里**，无法证明**运行时真的写进去了**。而 `except Exception: pass` 恰好能让静态守卫全绿、审计实际全丢 —— 这是覆盖盲区，不是遗漏。

### 2.3 真实语义是「业务已落库、审计缺失」

调用点顺序（以导入会话创建为例）：

```python
row = svc.create_session(db, tenant_id, user)   # ← service 内部已 commit
_audit(db, tenant_id, user, action="create", entity_id=row.id)
return {"id": row.id, "status": row.status}     # ← 200
```

`_audit` 内部的 `audit_write(..., commit=True)` 是**第二次** commit。它失败时：

- 业务数据**在库里**（第一次 commit 已生效）；
- 审计行**不在**（第二次 commit 失败）；
- 响应仍是 **200**，客户端毫无察觉。

---

## 3. 修法：只加可观测性，不改控制流

```python
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "audit write failed: entity_type=import_session action=%s",
            action,
            extra={"event": "audit.write_failed",
                   "error_code": type(exc).__name__},
        )
```

**为什么不改成抛错**：业务已经 commit，抛错会让一个**已经成功**的写操作返回 5xx，客户端重试反而产生重复数据 —— 比审计缺失更糟。保留「不阻断」的既有意图。

**为什么这样记是安全的**：

| 字段 | 内容 | 是否敏感 |
|---|---|---|
| 消息里的 `entity_type` | 代码内字面量（`import_session` / `workbench_task`） | 否 |
| 消息里的 `action` | 调用点字面量（`create` / `commit` / `save_summary`…） | 否 |
| `extra["event"]` | 固定常量 `audit.write_failed` | 否 |
| `extra["error_code"]` | 异常**类名** | 否 |

`event` 与 `error_code` 均已在 `structured_logging.SAFE_EXTRA_FIELDS` 白名单内，**不需要放宽日志序列化**。`detail`（含 `sha=…` / `project=…`）与异常原文（含 SQL / DSN / 路径）一律不落日志。

---

## 4. 新增测试：9 例

`backend/tests/test_repair47a21_audit_swallow.py`

| 类 | 例数 | 内容 |
|---|---|---|
| `TestNoSilentAuditSwallow` | 5 | 静态守卫：`_audit` 的失败分支不得只剩 `pass` / `...` / `return`；allowlist 空且无僵尸条目；3 条自检（违规样例必被抓红、打了日志的分支不误伤、非 `_audit` 助手不误伤） |
| `TestAuditFailureIsObservable` | 4 | 行为契约：`audit_write` 打桩抛错 → 不抛出 + 必须产生一条 `event=audit.write_failed` 的 ERROR 记录 + `error_code` 为类名 + 消息含 `action`/`entity` + **日志不含** `deadbeef` / `SELECT 1` / `audit_log` / `db is gone` |

打桩方式：`_audit` 内是**惰性导入**（`from audit_ops import audit_write`），因此必须打在 `audit_ops` 模块属性上，打在 `routers.import_intel.audit_write` 上无效 —— 这一点写在夹具注释里，避免后来者踩同一个坑。

---

## 5. 决定性 A/B（同一守卫，HEAD 旧码 vs 工作树新码）

```
HEAD   backend/routers/import_intel.py       : [('_audit', 30)]   ← 抓红
工作树 backend/routers/import_intel.py       : []                  ← 干净
HEAD   backend/routers/scoring_workbench.py  : [('_audit', 39)]   ← 抓红
工作树 backend/routers/scoring_workbench.py  : []                  ← 干净
```

即：**守卫对旧代码确实报红、对新代码放行**，不是「写完就绿」的空守卫。

---

## 6. 回归

```
tests=80  failures=1  errors=0  skipped=0
```

含 `test_repair47a21_audit_swallow`(9) + `test_import_intel_01` + `test_scoring_workbench_01` + `test_phase42_audit_coverage`。

**唯一红灯归属（非本轮引入）**：

```
test_phase42_audit_coverage.py::test_service_layer_audit_chain[ai.py]
AssertionError: ai.py::apply_review 路由已不存在，请更新映射
```

证据：

```
git show HEAD:backend/routers/ai.py | grep -c "def apply_review"  → 1
grep -c "def apply_review" backend/routers/ai.py                  → 0
git diff --numstat backend/routers/ai.py                          → 6  64
```

`backend/routers/ai.py` 被**其他会话未提交**回退 APPLY-01C。本轮未改该文件、未修他人 WIP（与前几轮归属一致）。

---

## 7. 局限

1. 只修了**可观测性**，没有改「审计失败是否应阻断业务」这个策略 —— 那需要先决定 `audit_write` 的 `commit=True` 是否应改为与业务同一事务（当前是两次 commit）。属架构决策，未在本轮自决。
2. 28 个「无 `try`」的 `_audit` 没有动：它们审计失败会让业务 500，是 fail-loud、可见的，风险方向与本轮相反（可用性 vs 合规性），不宜在同一轮里同时收紧。
3. 未做运行时端到端验证「审计失败后业务确实已落库」—— 该结论由调用顺序读码得出（service 先 commit），未在实机上构造审计表故障。

---

## 8. 三条经验

1. **`except Exception: pass` 加一句「会记日志」的注释，比完全没有注释更危险。** 它让读者以为可观测性已经解决，从而不再检查。注释承诺的行为必须能在代码里指出来——指不出来就是缺陷，而不是「文档待补」。
2. **静态守卫能证明「代码里有调用」，永远证明不了「运行时写成功」。** 凡是守卫只做 AST 检查的地方，都要问一句：如果这个调用每次都抛异常然后被吞掉，守卫会不会仍然全绿？本题答案就是「会」。
3. **「不阻断业务」和「静默失败」不是同义词。** 前者是控制流决策（不抛），后者是缺日志。两个都可以要，但必须分开实现：不抛 + 记 ERROR 才叫「不阻断且可观测」；只有 `pass` 是「不阻断且不可知」。

---

## 入库说明（2026-12-26）

- `backend/routers/import_intel.py` 仅取 `_audit` 失败分支补 `logger.error`（`event=audit.write_failed`、
  只记类名与 action 常量，不记 detail/异常原文）的 1 个 hunk；`scoring_workbench._audit` 同类修复已随
  错误信封链 `9a24045` 入库；列表页（`/sessions`）与 409 契约属 M1B 链，未纳入。
- 新增 `backend/tests/test_repair47a21_audit_swallow.py`（静态守卫 `_audit` 不得裸 `pass` + 行为/脱敏用例）。
