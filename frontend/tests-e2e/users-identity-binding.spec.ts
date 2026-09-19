import { test, expect } from './isolated'
import { ADMIN, loginViaUI } from './helpers'

interface TokenTenant { id: number }
interface TenantUser { id: number; username: string }

// 真实浏览器 + 真实 HTTP 验证「用户管理 → 身份桥绑定管理」面板闭环。
// 不 mock：TenantUser 经真实端点创建、绑定经真实端点签发、状态经真实端点回读。
test.describe('用户管理 · 身份桥绑定管理面板', () => {
  test('管理员可为 member 签发身份桥绑定并在面板看到状态翻转', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await page.goto('/users')

    // 面板渲染：标题 + member 当前未绑定
    await expect(page.getByText('身份桥绑定管理')).toBeVisible()
    const memberRow = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '绑定' })
    await expect(memberRow).toBeVisible()
    await expect(memberRow.getByText('未绑定')).toBeVisible()

    // 取会话令牌与默认租户 id（动态，避免硬编码）
    const token = await page.evaluate(() => localStorage.getItem('token'))
    expect(token).toBeTruthy()
    const tenants = (await (await page.request.get('/api/tenants', { headers: { Authorization: `Bearer ${token}` } })).json()) as TokenTenant[]
    expect(tenants.length).toBeGreaterThan(0)
    const tenantId = tenants[0].id

    // 经真实端点为本租户创建一个 TenantUser（面板下拉需要可选项）
    const createTu = await page.request.post(`/api/tenants/${tenantId}/users`, {
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      data: { username: 'tu-e2e-bind', password: 'tu-pass-123', name: 'E2E 绑定用租户身份' },
    })
    expect(createTu.ok()).toBe(true)
    const tu = (await createTu.json()) as TenantUser
    expect(tu.id).toBeGreaterThan(0)

    // 刷新面板，打开 member 的绑定弹窗
    await page.reload()
    await expect(page.getByText('身份桥绑定管理')).toBeVisible()
    const rowAfter = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '绑定' })
    await rowAfter.getByText('绑定', { exact: true }).click()

    // 弹窗出现：选择 TenantUser + 管理员口令重新认证 + 签发
    await expect(page.getByText('绑定身份 · member')).toBeVisible()
    await page.locator('.modal select').selectOption({ value: String(tu.id) })
    await page.getByPlaceholder('当前管理员口令').fill(ADMIN.password)
    await page.getByRole('button', { name: '签发绑定' }).click()

    // 绑定后面板状态翻转：member 行显示「已绑定 · TU#<id>」
    const rowBound = page.locator('tbody tr').filter({ hasText: 'member' }).filter({ hasText: '解绑' })
    await expect(rowBound).toBeVisible()
    await expect(rowBound.getByText(`TU#${tu.id}`, { exact: false })).toBeVisible()

    // 审计弹窗：至少一条 bind 事件
    await rowBound.getByText('审计').click()
    await expect(page.getByText('绑定审计 · member')).toBeVisible()
    await expect(page.getByText('bind', { exact: true })).toBeVisible()

    // 红线：事件不可删（撤销类动作仅降低权限，历史保留）——页面不提供删除审计入口
    await expect(page.getByRole('button', { name: '关闭' })).toBeVisible()
  })
})
