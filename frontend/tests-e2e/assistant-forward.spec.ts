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
import { loginViaUI, reLogin, ADMIN, MANAGER, MEMBER, assertSeedGovernorReady, provisionTenantUserViaGovernance } from './helpers'

interface PlainTenant { id: number }

/**
 * 治理门禁（V1.0）后的正向解锁链路。
 * 开通 TenantUser / 建角色 / 授权 / 授角色均须租户治理主体；E2E 以种子治理主体
 * manager（BID_E2E_SEED_GOVERNOR，仅 dev）打通正常治理链路，legacy admin 兼容路径
 * 签发身份桥绑定；member 登录后 /assistant 工具目录可见：
 *   治理主体(manager) → provision 租户身份(member) → 建角色 → 授 project.read → 授角色
 *   → 管理员签发绑定 → member 登录 → 工具目录可见。
 */
test('管理员签发身份桥绑定后，member 登录可见工具目录（正向解锁，真实 HTTP）', async ({ page }) => {
  // 1) 管理员登录（获取会话，token 存于 localStorage）
  await loginViaUI(page, ADMIN)
  const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  expect(adminToken.length).toBeGreaterThan(0)
  const adminAuth = { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' }

  // 2) 取默认租户 id（动态，避免硬编码）
  const tenantsResp = await page.request.get('/api/tenants', { headers: adminAuth })
  expect(tenantsResp.ok()).toBe(true)
  const tenants = (await tenantsResp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  const tenantId = tenants[0].id

  // 3) 切到种子治理主体 manager：确认治理端点就绪，为 member（id=3）开通租户身份。
  await reLogin(page, MANAGER)
  await assertSeedGovernorReady(page, tenantId)
  const mgrToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const mgrAuth = { Authorization: `Bearer ${mgrToken}`, 'Content-Type': 'application/json' }
  const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)

  // 5) manager（治理主体）建角色并授予 project.read（bid-assistant 工具所需权限码）
  const roleCode = `e2e_reader_${Date.now()}`
  const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
    headers: mgrAuth,
    data: { code: roleCode, name: 'E2E 只读', actor_password: MANAGER.password },
  })
  expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
  const roleId = ((await roleResp.json()) as { role_id: number }).role_id
  const permResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
    headers: mgrAuth,
    data: { permission_code: 'project.read', actor_password: MANAGER.password },
  })
  expect(permResp.status(), `授权失败：${await permResp.text()}`).toBe(200)

  // 6) manager（治理主体）把角色授予该租户身份（治理流程）
  const grantResp = await page.request.post(`/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
    headers: mgrAuth,
    data: { role_id: roleId, actor_password: MANAGER.password },
  })
  expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

  // 7) 切回 legacy admin：签发绑定 member(id=3) → 该 TenantUser
  await reLogin(page, ADMIN)
  const adminToken2 = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const adminAuth2 = { Authorization: `Bearer ${adminToken2}`, 'Content-Type': 'application/json' }
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: adminAuth2,
    data: {
      user_id: 3,
      tenant_user_id: tuId,
      actor_password: ADMIN.password,
      reason: 'e2e-forward-unlock',
    },
  })
  expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)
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
