/**
 * 投标智能助手 — 正向解锁闭环（真实浏览器 + 真实 HTTP + 真实 Identity/Tenant/RBAC）。
 *
 * 背景：身份桥唯一写通道 identity_binding.py 此前零生产调用方 → 真实部署
 * tenant_user_id 恒 NULL → /assistant 及其 Agent 链路恒 403 fail closed。
 * 本用例验证「收口」后的完整正向路径：
 *   建组织 → 建 TenantUser → 建角色 → 授 project.read → 建成员关系 → 签发绑定
 *   → member 登录 → /assistant 从「暂不可用 403」变为工具目录可见。
 *
 * 纪律：
 * - 不 mock LLM、不构造最终态、不绕过 fail-closed；
 * - 绑定/授权全走既有服务层（管理员 + 口令重认证 + 禁自我签发 + append-only 审计）；
 * - member（seed id=3）作为绑定目标，避免管理员自我签发被拒；
 * - 前端 token 存于 localStorage，page.request 需手动附带 Authorization 头。
 */
import { test, expect } from './isolated'
import { loginViaUI, ADMIN, MEMBER } from './helpers'

interface PlainTenant { id: number }
interface PlainOrg { id: number }
interface PlainTU { id: number }
interface PlainRole { id: number }

test('管理员签发身份桥绑定后，member 登录可见工具目录（正向解锁，真实 HTTP）', async ({ page }) => {
  // 1) 管理员登录（获取会话，token 存于 localStorage）
  await loginViaUI(page, ADMIN)
  const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  expect(adminToken.length).toBeGreaterThan(0)
  const auth = { Authorization: `Bearer ${adminToken}` }

  // 2) 取默认租户 id（动态，避免硬编码）
  const tenantsResp = await page.request.get('/api/tenants', { headers: auth })
  expect(tenantsResp.ok()).toBe(true)
  const tenants = (await tenantsResp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  const tenantId = tenants[0].id

  // 3) 建组织（成员关系归属组织）
  const orgResp = await page.request.post(`/api/tenants/${tenantId}/organizations`, {
    headers: auth,
    data: { code: `e2e_org_${Date.now()}`, name: 'E2E 组织' },
  })
  expect(orgResp.ok()).toBe(true)
  const orgId = (await orgResp.json() as PlainOrg).id

  // 4) 新建一个 TenantUser 身份（真实端点）
  const username = `tu_fwd_${Date.now()}`
  const tuResp = await page.request.post(`/api/tenants/${tenantId}/users`, {
    headers: auth,
    data: { username, password: '123456', name: 'E2E-TU' },
  })
  expect(tuResp.ok()).toBe(true)
  const tuId = (await tuResp.json() as PlainTU).id
  expect(tuId).toBeGreaterThan(0)

  // 5) 建角色并授予 project.read（bid-assistant 工具所需权限码）
  const roleCode = `e2e_reader_${Date.now()}`
  const roleResp = await page.request.post(`/api/tenants/${tenantId}/roles`, {
    headers: auth,
    data: { code: roleCode, name: 'E2E 只读' },
  })
  expect(roleResp.ok()).toBe(true)
  const roleId = (await roleResp.json() as PlainRole).id
  const permResp = await page.request.post(`/api/roles/${roleId}/permissions`, {
    headers: auth,
    data: { permission_code: 'project.read' },
  })
  expect(permResp.ok()).toBe(true)

  // 6) 建成员关系：把 TenantUser 挂到组织并赋予角色
  const memResp = await page.request.post(`/api/tenants/${tenantId}/memberships`, {
    headers: auth,
    data: { organization_id: orgId, user_id: tuId, role_code: roleCode },
  })
  expect(memResp.ok()).toBe(true)

  // 7) 管理员签发绑定：将 seed 的 member（id=3，非自我签发）绑定到该 TenantUser
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: auth,
    data: {
      user_id: 3,
      tenant_user_id: tuId,
      actor_password: ADMIN.password,
      reason: 'e2e-forward-unlock',
    },
  })
  expect(bindResp.status()).toBe(200)
  const bindBody = (await bindResp.json()) as { action: string }
  expect(bindBody.action).toBe('bind')

  // 8) 退出 admin 会话，以 member 重新登录（绑定+授权已落库 → 主体可解析且持权）
  await page.evaluate(() => { localStorage.removeItem('token'); localStorage.removeItem('sessionExpired') })
  await page.context().clearCookies()
  await loginViaUI(page, MEMBER)

  // 9) 访问 /assistant：正向解锁 → 工具目录可见，无 403 fail-closed 横幅
  await page.goto('/assistant')
  await expect(page.getByText('暂不可用')).toHaveCount(0, { timeout: 20000 })
  await expect(page.locator('.as-tool-name').first()).toBeVisible({ timeout: 20000 })
  // 无工作流任务 → 任务范围下拉的空态 option 存在（option 在闭合 select 内不计 visible，用 attached）
  await expect(page.getByText('暂无可用任务范围')).toBeAttached()
})
