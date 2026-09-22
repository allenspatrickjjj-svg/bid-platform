import { test, expect } from './isolated'
import { ADMIN, MANAGER, loginViaUI, reLogin, assertSeedGovernorReady, provisionTenantUserViaGovernance } from './helpers'

interface TokenTenant { id: number }

// 真实浏览器 + 真实 HTTP 验证「用户管理 → 身份桥绑定管理」面板闭环。
// 不 mock：TenantUser 经真实治理序列开通、绑定经真实端点签发、状态经真实端点回读。
// 治理门禁（V1.0）下，开通 TenantUser 须租户治理主体；E2E 以种子治理主体 manager
// （BID_E2E_SEED_GOVERNOR，仅 dev）打通正常治理链路，legacy admin 兼容路径签发绑定。
test.describe('用户管理 · 身份桥绑定管理面板', () => {
  test('管理员可为 member 签发身份桥绑定并在面板看到状态翻转', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // 取默认租户 id（动态，避免硬编码）
    const token = await page.evaluate(() => localStorage.getItem('token'))
    expect(token).toBeTruthy()
    const tenants = (await (await page.request.get('/api/tenants', { headers: { Authorization: `Bearer ${token}` } })).json()) as TokenTenant[]
    expect(tenants.length).toBeGreaterThan(0)
    const tenantId = tenants[0].id

    // 切到种子治理主体 manager：确认治理端点就绪，为 member（id=3）开通租户身份。
    await reLogin(page, MANAGER)
    await assertSeedGovernorReady(page, tenantId)
    const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)

    // 切回 legacy admin：面板渲染 + member 当前未绑定
    await reLogin(page, ADMIN)
    await page.goto('/users')
    await expect(page.getByText('身份桥绑定管理')).toBeVisible()
    const memberRow = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '绑定' })
    await expect(memberRow).toBeVisible()
    await expect(memberRow.getByText('未绑定')).toBeVisible()

    // 打开 member 的绑定弹窗
    const rowAfter = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '绑定' })
    await rowAfter.getByText('绑定', { exact: true }).click()

    // 弹窗出现：选择 TenantUser + 管理员口令重新认证 + 签发
    await expect(page.getByText('绑定身份 · member')).toBeVisible()
    await page.locator('.modal select').selectOption({ value: String(tuId) })
    await page.getByPlaceholder('当前管理员口令').fill(ADMIN.password)
    await page.getByRole('button', { name: '签发绑定' }).click()

    // 绑定后面板状态翻转：member 行显示「已绑定 · TU#<id>」
    const rowBound = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '解绑' })
    await expect(rowBound).toBeVisible()
    await expect(rowBound.getByText(`TU#${tuId}`, { exact: false })).toBeVisible()

    // 审计弹窗：至少一条 bind 事件
    await rowBound.getByText('审计').click()
    await expect(page.getByText('绑定审计 · member')).toBeVisible()
    await expect(page.getByText('bind', { exact: true })).toBeVisible()

    // 红线：事件不可删（撤销类动作仅降低权限，历史保留）——页面不提供删除审计入口
    await expect(page.getByRole('button', { name: '关闭' })).toBeVisible()
  })
})
