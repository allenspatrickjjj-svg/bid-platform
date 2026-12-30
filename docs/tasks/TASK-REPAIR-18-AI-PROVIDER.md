# TASK-REPAIR-18 — AI Provider 配置真实闭环

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE**（CRUD + 连通测试 + 掩码，全部真实接口） |
| 时间 | 2026-12-05 11:15–11:40 |

## 1. 现状

`AiProviders.tsx` 已接 6 个真实接口（list/create/update/delete/test/toggle），
本轮**不复写**，只做真实验收并记录后端安全约束。

## 2. 后端安全约束（实测）

| 约束 | 证据 |
|---|---|
| 必须可解析域名（SSRF 防护） | `https://example.invalid/v1` → 400「地址未通过安全校验：域名无法解析」 |
| 必须填写 API Key | 无 key → 400「必须填写 API Key」 |
| Key 不明文回显 | 列表返回 `api_key_masked: "sk-r…ummy"` |
| 连通测试诚实失败 | 指向 `httpbin.org/v1` → `{ok:false,error:"HTTP 404"}`，不伪装成功 |

## 3. 验收（Chromium 6/6）

| # | 断言 | 结果 |
|---|---|---|
| 01 | 列表展示已建 Provider | PASS |
| 02 | API Key 掩码、原始 key 不出现 | PASS |
| 03 | 测试按钮存在 | PASS |
| 04 | 失败有明确错误 | PASS |
| 05 | 启停切换并回显 | `停用 → 启用` |
| 06 | 无 JS 异常 | PASS |

删除：`DELETE /api/ai-providers/1` → 200，随后列表 `providers: []`。

## 4. 未做

- 未接真实模型调用（需有效 key，属外部依赖，不伪造成功）
- `private_allowed=false` 时的内网 Provider 白名单配置 UI 未做
