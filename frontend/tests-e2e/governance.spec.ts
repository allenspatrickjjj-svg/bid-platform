/**
 * V1.0 — 治理中心（Governance）E2E
 *
 * 验证三件事，全部围绕「系统治理 / 租户治理严格隔离」与「一次性系统引导机制 READY」：
 *   1) 系统治理区可见，且一次性引导按钮存在（bootstrap_available 因尚无平台治理主体而为 true）；
 *   2) 孤儿租户治理对普通 legacy admin 禁用（仅平台治理主体可操作）；
 *   3) 租户治理区在无治理主体/成员时返回隔离提示，绝不静默越权进入。
 *
 * 本 spec 严禁任何真实动作：不执行系统引导（不把任何用户提升为 platform_admin）、
 * 不执行孤儿租户治理、更不触碰 Phase 28 的 Human Accept / 最终态 / 知识沉淀。
 * 功能链路（bootstrap → orphan → 租户成员/角色）由 backend/tests/test_governance_security.py
 * 在测试隔离下以治理助手完整覆盖；此处只验证 UI 呈现与隔离边界。
 *
 * 遵循 Phase 14.4 隔离约定：所有 spec `import { test, expect } from './isolated'`，
 * worker 内绝不 spawn 子进程 / 发 HTTP。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN, DELIVERY_TENANT_ID } from './helpers'

test.describe('治理中心（系统治理 / 租户治理 隔离）', () => {
  test('系统治理区可见且一次性引导机制 READY（按钮存在，本轮回合不执行）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '治理中心').click()
    await expect(page.getByText('系统治理（System Administration）')).toBeVisible()
    // 机制 READY：按钮存在 = 引导通道开放（尚无平台治理主体）。
    // 注意：本回合刻意不点击执行，符合「不把任何用户提升为 platform_admin」红线。
    await expect(page.getByRole('button', { name: '执行一次性系统引导' })).toBeVisible()
  })

  test('孤儿租户治理对普通 admin 禁用（严格系统 / 租户隔离）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '治理中心').click()
    const orphanBtn = page.getByRole('button', { name: /孤儿租户治理/ })
    await expect(orphanBtn).toBeVisible()
    // 普通 legacy admin 不是平台治理主体 → 孤儿治理入口禁用，无法越权。
    await expect(orphanBtn).toBeDisabled()
  })

  test('引导关闭后平台治理主体仍可进入孤儿租户治理', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await page.route('**/api/governance/system/status', (route) => route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ bootstrap_available: false, is_platform_admin: true }),
    }))
    await navItem(page, '治理中心').click()
    await expect(page.getByText('系统治理（System Administration）')).toBeVisible()
    await expect(page.getByRole('button', { name: /孤儿租户治理/ })).toBeEnabled()
    await expect(page.getByRole('button', { name: '执行一次性系统引导' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '加载孤儿租户与用户' })).toBeVisible()
  })

  test('租户治理区在非治理主体下返回隔离提示（无自动越权）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '治理中心').click()
    await expect(page.getByText('租户治理（Tenant Administration）')).toBeVisible()
    // 全新种子库无租户治理主体 → 必须显示隔离提示，而非静默进入租户治理。
    // 租户号取交付租户（tenantStore.DEFAULT_TENANT_ID，页面 currentTenantId 同源），
    // 不硬编码（f168d9f 起默认租户=3）。
    await expect(
      page.getByText(new RegExp(`您当前不是租户 ${DELIVERY_TENANT_ID} 的治理主体或成员`)),
    ).toBeVisible()
  })
})
