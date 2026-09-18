/**
 * /assistant 投标智能助手 —— 真实浏览器 E2E（Phase 15 收官后补完）
 *
 * 背景与边界（务必先读）：
 *  - /assistant 页面已 feature-complete（前端 V1.0-85/86、后端 V1.0-84），组件层测试
 *    （static-pages.test.tsx）+ design-system 守卫（CONVERGED 含 Assistant.tsx）已覆盖。
 *  - 本 spec 补齐「真实浏览器 E2E」缺口（Phase 14 为其他页均补了 E2E）。
 *
 * 【架构事实（2026-09-18 审计确证）】身份桥唯一写通道 identity_binding.py
 * （bind_principal/revoke_binding/binding_events，V1.0-51/52 服务层+审计）**没有任何
 * 生产 HTTP 暴露面**：无 router import、无端点、Users 页无绑定 UI，唯一引用者是
 * tests/test_identity_binding.py。因此真实部署中 LegacyUserMembership.tenant_user_id
 * 恒为 NULL → resolve_principal 恒 None → 所有 /api/agents/* 端点恒 403 fail closed。
 * 本 spec 固化的正是这条红线的浏览器侧行为：**未绑定主体 → 干净报错、零能力泄露**。
 *
 * 如实记为 REAL INTEGRATION BLOCKED（不 mock、不构造最终态、不绕过）：
 *  - 正向路径（工具目录/任务范围/确认面板渲染）：需要真实桥绑定，而绑定签发无 HTTP 面
 *    → 无法经真实 UI/HTTP 到达（待「绑定签发管理面」立项后补正向用例）。
 *  - 「授权任务范围 (task_id)」来自 AITaskPackage，只能由 Workflow 运行产生（无 seed 端点）。
 *  - chat 真实对话链路依赖真实 LLM 决策器（_default_decision_provider → AIService）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN } from './helpers'

test.describe('/assistant 投标智能助手 — 真实浏览器 E2E', () => {
  test('页面渲染 + 红线横幅 + 不暴露客户端身份/确认字段', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '投标智能助手').click()

    // 页面标题（限 .content，避免与侧边栏同名按钮 strict 冲突）与红线副标题
    await expect(page.locator('.content').getByText('投标智能助手')).toBeVisible()
    await expect(page.getByText(/AI Recommendation ≠ Final/)).toBeVisible()

    // 红线：前端绝不渲染可客户端注入的身份/确认字段（服务端全量构造/校验）
    await expect(page.locator('input[name="principal_id"]')).toHaveCount(0)
    await expect(page.locator('input[name="confirmation_ref"]')).toHaveCount(0)
  })

  test('未绑定主体 fail-closed：干净报错 + 零能力泄露（红线）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '投标智能助手').click()

    // 新鲜库无任何桥绑定（唯一写通道无 HTTP 面）→ 服务端 403 fail closed
    const errPanel = page.locator('.panel', { hasText: '暂不可用' })
    await expect(errPanel).toBeVisible()
    await expect(errPanel.getByText(/403/)).toBeVisible()
    await expect(errPanel.getByText(/未绑定 TenantUser 主体/)).toBeVisible()
    await expect(errPanel.getByText(/fail closed/)).toBeVisible()

    // 零能力泄露：工具目录 / 对话区 / 发送 / 写工具确认面板一律不渲染
    await expect(page.locator('.as-layout')).toHaveCount(0)
    await expect(page.locator('.as-tool-name')).toHaveCount(0)
    await expect(page.getByText('✍ 写工具人工确认')).toHaveCount(0)
    await expect(page.getByRole('button', { name: /发送|处理中/ })).toHaveCount(0)
  })
})
