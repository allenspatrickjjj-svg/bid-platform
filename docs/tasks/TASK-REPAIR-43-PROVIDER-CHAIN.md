# REPAIR-43 — AI Provider / AI 任务 / 知识飞轮协同

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（Provider 与写作链路；飞轮侧沿用既有证据）** |
| 时间 | 2026-12-06 01:08–01:30 |
| 基线 | HEAD `f41e77c`，dirty 272，迁移 144031 |

## 1. 真实链路盘点

| 段 | 实现 | 证据 |
|---|---|---|
| Provider 配置 | `ai_authoring_providers` + `/api/ai-providers` CRUD | 真实 API |
| 密钥保存 | `encrypt_key` 落库，接口只返回 `api_key_masked` | `sk-t…7890`，原始串 0 命中 |
| 连通性测试 | `POST /api/ai-providers/{id}/test` 请求 `/models`，写 `last_test_ok/error` | 关闭端口 → `ConnectTimeout` 落库 |
| 任务创建 | `/api/ai-authoring/preview` 生成本地 request（含 payload hash、有效期） | 200 + request_id |
| 任务执行 | `/api/ai-authoring/run` 需 `confirmed=true`，hash 必须一致 | 未确认 → 400 |
| 失败状态 | 失败写 `status=failed + error`，不写业务成果 | 库中 `failed / Provider 调用超时` |
| 重复发送 | 已处理 request 再次 run → 400 | `该请求已处理（failed）` |
| 正式成果 | 成功才写 `WorkbenchTask` **draft** + 新版本 | 失败场景未产生任何 task |
| 人工确收 | 既有 Human Gate `/api/jobs/{id}/review`（REPAIR-40 已验） | 未改动 |
| 知识飞轮 | 复盘 CONFIRMED → 知识文档 + 案例投影（REPAIR-24/24A 已验） | 未改动 |

## 2. 本轮修复（P1）

**问题**：`create_preview` 校验 `provider.enabled`，但 `run_request` 不校验——
"预览时启用、随后停用、再点执行"仍会调用已停用的 Provider。

**修复**：`run_request` 在调用前重新校验 `enabled` 与 `base_url` 安全策略。

## 3. 真实验收（隔离开发库，不外发业务数据）

Provider 指向 `http://127.0.0.1:9`（关闭端口），仅在 `ALLOW_PRIVATE_PROVIDER=1` 的隔离模式下允许：

| 步骤 | 结果 |
|---|---|
| 创建 Provider | 200，`api_key_masked=sk-t…7890` |
| 列表泄露检查 | 原始 key 0 命中 |
| 连通性测试 | `{ok:false, error:"ConnectTimeout"}` 并落库 |
| 停用后 preview | 400「该 Provider 已停用」 |
| 重新启用 + preview | 200，返回 request_id + payload |
| run 未确认 | 400「必须显式确认后才能发送」 |
| run 已确认（端口关闭） | 400「Provider 调用超时」，request → `failed` |
| 同 request 再 run | 400「该请求已处理（failed）」，**未重复发送** |
| 业务成果检查 | 失败场景未生成 WorkbenchTask（原有 1 条 R25 任务未变） |

**pytest**：5 项（停用阻断、预览后停用阻断、未确认阻断、结果仅 draft、密钥掩码），
回归 `test_ai_authoring_01` + REPAIR-42 共 **24 passed**。

**Chromium**：`/ai-providers` 显示真实 Provider，无 JS 异常。

## 4. 未验证 / 边界

- **真实外部 Provider 调用未执行**（遵守"不得向外发送业务资料"）→ NOT_RUN
- 飞轮"结果 → 复盘 → 知识"链路本轮未重跑，沿用 REPAIR-24/24A 证据（标注为引用，非本轮 PASS）
- 429 限流、485 路径反向映射仍为 REPAIR-42 遗留
