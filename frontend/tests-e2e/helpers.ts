/**
 * Phase 14.2 P0 — 共享辅助
 *
 * loginViaUI：走真实登录 UI（不绕过 Identity），返回已登录 page。
 * 用于需要已登录态的用例，避免每个用例重复表单操作样板。
 */
import { expect, type Page } from '@playwright/test'
import { DEFAULT_TENANT_ID } from '../src/store/tenantStore'

/**
 * 交付租户 id —— 与产品单一真相 tenantStore.DEFAULT_TENANT_ID 同源（f168d9f：
 * 前端默认租户收敛到交付租户 3，request() 全局注入 X-Tenant-ID）。
 *
 * E2E 隔离 backend 由 backend/e2e_seed.ensure_e2e_delivery_tenant 幂等种入
 * 同一租户拓扑（租户存在 + 种子用户成员关系 + manager 治理主体）。
 * 治理链必须落在该租户，否则「租户 1 授权、租户 3 操作」错位 → RBAC/越权 404。
 */
export const DELIVERY_TENANT_ID = DEFAULT_TENANT_ID

/** 确认交付租户在隔离 backend 中就绪并返回其 id（fail-fast；替代 tenants[0].id）。 */
export async function assertDeliveryTenantReady(page: Page): Promise<number> {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const resp = await page.request.get('/api/tenants', { headers: { Authorization: `Bearer ${token}` } })
  expect(resp.ok(), `读取租户列表失败：${resp.status()} ${await resp.text()}`).toBe(true)
  const tenants = (await resp.json()) as { id: number }[]
  expect(
    tenants.some((t) => t.id === DELIVERY_TENANT_ID),
    `交付租户 ${DELIVERY_TENANT_ID} 未就绪（E2E 种子 ensure_e2e_delivery_tenant 未生效？）；实际租户：${JSON.stringify(tenants)}`,
  ).toBe(true)
  return DELIVERY_TENANT_ID
}

export interface Account {
  username: string
  password: string
}

// 外部 production-like runtime 不使用 dev 默认口令。凭据仅从运行环境注入，
// 未配置 external runtime 时继续使用隔离 dev backend 的确定性账号。
export const ADMIN: Account = {
  username: process.env.E2E_ADMIN_USERNAME || 'admin',
  password: process.env.E2E_ADMIN_PASSWORD || '123456',
}
export const MANAGER: Account = {
  username: process.env.E2E_MANAGER_USERNAME || 'manager',
  password: process.env.E2E_MANAGER_PASSWORD || '123456',
}
export const MEMBER: Account = {
  username: process.env.E2E_MEMBER_USERNAME || 'member',
  password: process.env.E2E_MEMBER_PASSWORD || '123456',
}

/** 真实 UI 登录：填表 → 提交 → 等待进入主内容区。 */
export async function loginViaUI(page: Page, account: Account): Promise<void> {
  await page.goto('/')
  await page.getByPlaceholder('请输入用户名').fill(account.username)
  await page.getByPlaceholder('请输入密码').fill(account.password)
  await page.getByRole('button', { name: /登\s*录|登录中/ }).click()
  // 30s：登录是每用例第一个真实网络交互，多 spec 并行 + 多 backend 常驻时
  // 本机负载抖动会拖慢它（globalSetup 已预热，这里再留足余量）。
  // 放宽的是「等待时间」，断言语义不变——登录失败仍会在此 timeout 报错。
  await expect(page.locator('.content')).toBeVisible({ timeout: 30000 })
}

/**
 * 顶栏「当前项目」选择（全平台唯一入口，select.pctx-select）：按项目名精确选择。
 * 依赖项目选择的页面在未选择时渲染「请选择项目」空态（不再回退第一个项目），
 * 用例须先经此入口建立当前项目上下文。
 */
export async function selectCurrentProject(page: Page, name: string): Promise<void> {
  const sel = page.locator('select.pctx-select')
  await expect(sel).toBeVisible({ timeout: 20000 })
  let value = ''
  await expect.poll(async () => {
    value = (await sel.evaluate((el, target) => {
      const opt = Array.from((el as HTMLSelectElement).options)
        .find((o) => (o.textContent || '').trim() === target)
      return opt ? opt.value : ''
    }, name)) as string
    return value
  }, { timeout: 20000, message: `顶栏项目下拉未出现项目：${name}` }).not.toBe('')
  await sel.selectOption(value)
  await expect(sel).toHaveValue(value)
}

/** 侧边栏菜单按钮（button.nav-item，文本=label）。 */
export function navItem(page: Page, label: string) {
  return page.locator('.sidebar').getByRole('button', { name: label })
}

/**
 * 侧边栏菜单按钮（**精确**匹配）。
 * 侧边栏存在「🧭 投标策略」与「🧭 投标策略中心」这类前缀重叠的项，
 * 用 navItem() 会 strict mode violation，必须用 exact 精确匹配。
 */
export function navItemExact(page: Page, label: string) {
  return page.locator('.sidebar').getByRole('button', { name: label, exact: true })
}

/* ------------------------------------------------------------------ P1 辅助 */

/**
 * 通过 UI 创建招标（真实链路，非 inject），返回招标名称。
 * P1 各域（评分卡/策略/方案）的新建表单均需先存在招标（tender 下拉）；
 * 此处走 TenderCenter 真实 UI 建立前置依赖，不直接构造被测实体最终态。
 */
export async function createTenderViaUI(page: Page, title: string): Promise<void> {
  await navItem(page, '招标作战中心').click()
  await page.getByRole('button', { name: /新建招标/ }).click()
  await expect(page.getByText('新建招标项目')).toBeVisible()
  await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
  await page.getByRole('button', { name: '创建招标' }).click()
  await expect(page.getByText(title)).toBeVisible()
}

/** FormModal 字段定位：按 f-label 文本找所在 label.field，再取其中控件。 */
export function formField(page: Page, label: string) {
  return page.locator('label.field', { hasText: label })
}

/** 填 FormModal 文本/数字输入（label 包裹 input，无 htmlFor）。 */
export async function fillFormInput(page: Page, label: string, value: string): Promise<void> {
  await formField(page, label).locator('input, textarea').first().fill(value)
}

/** 选 FormModal 下拉（按 option 文本）。等待目标 option 真实渲染后再选（数据异步加载）。 */
export async function selectFormOption(page: Page, label: string, option: string): Promise<void> {
  const sel = formField(page, label).locator('select')
  await sel.locator('option', { hasText: option }).first().waitFor({ state: 'attached' })
  await sel.selectOption({ label: option })
}

/* ------------------------------------------------------------------ 治理辅助 */

/** 与 backend-registry.ts 注入的确定性 E2E 引导令牌一致（仅隔离临时 backend）。 */
export const E2E_BOOTSTRAP_TOKEN = 'e2e-governance-bootstrap-token-0123456789abcdef-0123456789'

/**
 * 真实治理序列：把指定租户变为「指定治理主体（governorUserId）可治理」。
 *
 * 仅在「该租户为孤儿（无任何治理主体/成员）且尚无平台治理主体」时执行完整序列；
 * 若治理主体已存在则直接返回（幂等，供同 spec 多用例复用）。
 *
 * 全走真实治理端点，绝不绕过门禁：
 *   bootstrap_system(admin) → admin 成为平台治理主体
 *   → admin 以平台治理主体身份，将孤儿租户指派给 manager 为租户治理主体
 *   （platform_admin 与租户治理主体刻意分离，验证系统/租户隔离）。
 *
 * 注意：仅当 admin 尚未是平台治理主体时 bootstrap 才开放（否则 403）。
 */
/**
 * 治理 E2E 预备：确认 E2E 种子治理主体（manager → 默认租户）已就位。
 *
 * dev 种子库中默认租户非孤儿（manager 已是成员），孤儿治理天然拒绝；首个治理主体
 * 由 main.py 的 E2E 种子钩子（BID_E2E_SEED_GOVERNOR=1，仅 dev）注入。本函数以
 * manager 登录态验证治理端点可达（listGovernanceMembers 200），作为前置确认；
 * 真正的治理操作（provision/角色/授权）由调用方以 manager 身份直接发起。
 */
export async function assertSeedGovernorReady(page: Page, tenantId: number): Promise<void> {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const auth = { Authorization: `Bearer ${token}` }
  const resp = await page.request.get(`/api/governance/tenants/${tenantId}/members`, { headers: auth })
  expect(resp.status(), `种子治理主体未就绪：${resp.status()} ${await resp.text()}`).toBe(200)
}

/**
 * 以【当前登录的治理主体】身份，为目标用户开通租户身份 TenantUser。
 * 调用方须已以治理主体（非 platform_admin）登录。返回新建的 tenant_user_id。
 *
 * 治理链路（与后端 provision_tenant_user 契约一致）：
 *   1) add_existing_user —— 目标须先是该租户成员（幂等跳过：已是成员则 4xx）。
 *   2) provision_tenant_user —— 为该成员创建独立 TenantUser 身份。
 */
export async function provisionTenantUserViaGovernance(
  page: Page,
  tenantId: number,
  targetUserId: number,
  actorPassword: string,
): Promise<number> {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }

  // 0) 幂等复用：目标已是绑定的租户成员时直接返回其既有租户身份。
  //    同一 spec 内重复装配（per-spec 隔离 backend 跨用例复用同一库）时，
  //    服务端会拒绝重复 provision（「目标用户不是未绑定的租户成员」）与
  //    重复绑定（「该成员关系已绑定」）；此前置探测成员列表，命中即复用，
  //    不影响各 spec 首次调用时的全新 provision 语义。
  const membersResp = await page.request.get(
    `/api/governance/tenants/${tenantId}/members`, { headers: auth })
  expect(membersResp.status(),
    `读取租户成员失败：${membersResp.status()} ${await membersResp.text()}`).toBe(200)
  const members = (await membersResp.json()) as
    { user_id: number; tenant_user_id: number | null }[]
  const boundMember = members.find((m) => m.user_id === targetUserId)
  if (boundMember && boundMember.tenant_user_id) {
    return boundMember.tenant_user_id
  }

  // 1) 确保目标是租户成员（幂等：已是成员则「已是成员」4xx，跳过）。
  const addResp = await page.request.post(`/api/governance/tenants/${tenantId}/members`, {
    headers: auth,
    data: { user_id: targetUserId, actor_password: actorPassword },
  })
  if (addResp.status() !== 200) {
    const body = (await addResp.json().catch(() => ({}))) as { detail?: string }
    expect(String(body.detail || ''), `加入租户成员失败：${JSON.stringify(body)}`)
      .toMatch(/已是成员|不存在或已是成员/)
  }

  // 2) 为该成员开通租户身份。
  const resp = await page.request.post(`/api/governance/tenants/${tenantId}/principals`, {
    headers: auth,
    data: {
      user_id: targetUserId,
      actor_password: actorPassword,
      initial_password: 'tu-e2e-pass-123456',
    },
  })
  expect(resp.status(), `provision 租户身份失败：${resp.status()} ${await resp.text()}`).toBe(200)
  const body = (await resp.json()) as { tenant_user_id: number }
  expect(body.tenant_user_id).toBeGreaterThan(0)
  return body.tenant_user_id
}

/** 切换登录态：清空会话并以指定账号重新登录（治理主体/platform_admin 角色切换用）。 */
export async function reLogin(page: Page, account: Account): Promise<void> {
  await page.evaluate(() => { localStorage.removeItem('token'); localStorage.removeItem('sessionExpired') })
  await page.context().clearCookies()
  await loginViaUI(page, account)
}

/**
 * 为旧业务闭环 spec 建立一个真实、最小授权的租户业务主体。
 *
 * 治理链严格走现有端点：manager(治理主体) → member TenantUser → role/permissions
 * → admin 签发 Identity Bridge → member 登录。调用方须按本 spec 的真实业务动作传入
 * 最小权限集合；本辅助不赋 platform_admin，也不绕过 tenant/RBAC/identity 门禁。
 *
 * 租户作用域固定为【交付租户】（DELIVERY_TENANT_ID，与前端默认租户同源）：
 * UI 侧 request() 全局注入 X-Tenant-ID，治理链若建在其它租户将全链路错位。
 */
export async function establishAuthorizedMember(
  page: Page,
  permissions: string[],
  roleSuffix: string,
  targetAccount: Account = MEMBER,
  targetUserId = 3,
): Promise<number> {
  await loginViaUI(page, ADMIN)
  const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const adminAuth = { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' }
  const tenantsResp = await page.request.get('/api/tenants', { headers: adminAuth })
  expect(tenantsResp.ok(), `读取租户失败：${await tenantsResp.text()}`).toBe(true)
  const tenants = (await tenantsResp.json()) as { id: number }[]
  expect(
    tenants.some((t) => t.id === DELIVERY_TENANT_ID),
    `交付租户 ${DELIVERY_TENANT_ID} 未就绪（E2E 种子 ensure_e2e_delivery_tenant 未生效？）；实际租户：${JSON.stringify(tenants)}`,
  ).toBe(true)
  const tenantId = DELIVERY_TENANT_ID

  await reLogin(page, MANAGER)
  await assertSeedGovernorReady(page, tenantId)
  const tenantUserId = await provisionTenantUserViaGovernance(
    page, tenantId, targetUserId, MANAGER.password,
  )
  const managerToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const managerAuth = { Authorization: `Bearer ${managerToken}`, 'Content-Type': 'application/json' }

  // 幂等复用（同一 spec 内二次装配；per-spec 隔离 backend 跨用例复用同库）：
  // 目标已是绑定的租户身份时，上方 provision 已返回既有 tenant_user_id。
  // 后端模型下一个租户身份仅一条组织成员关系（单一 role_code），重复
  // grant 会 403「已有组织成员关系，请先核对有效权限」——故按后端指引
  // 先读有效权限端点：请求集已被既有角色覆盖 → 跳过新建角色/授权/重复
  // 绑定，直接复用既有身份（页面切回目标账号）；未覆盖 → 明确失败
  // （同一 spec 不应给同一目标用户请求不同权限集，请换 targetUserId，
  // 绝不伪造授权）。各 spec 首次调用时成员未绑定，本分支不触发。
  const reuseResp = await page.request.get(
    `/api/governance/tenants/${tenantId}/members`, { headers: managerAuth })
  expect(reuseResp.status(),
    `读取租户成员失败：${reuseResp.status()} ${await reuseResp.text()}`).toBe(200)
  const membersNow = (await reuseResp.json()) as
    { user_id: number; tenant_user_id: number | null }[]
  const boundMember = membersNow.find((m) => m.user_id === targetUserId)
  if (boundMember && boundMember.tenant_user_id === tenantUserId) {
    const effResp = await page.request.get(
      `/api/governance/tenants/${tenantId}/principals/${tenantUserId}/permissions`,
      { headers: managerAuth })
    expect(effResp.status(),
      `读取有效权限失败：${effResp.status()} ${await effResp.text()}`).toBe(200)
    const effective = new Set(
      ((await effResp.json()) as { permissions: string[] }).permissions)
    const missing = permissions.filter((p) => !effective.has(p))
    expect(missing.length,
      `同一 spec 内二次装配用户 ${targetUserId} 时权限集不一致：既有角色缺少 `
      + `${missing.join(', ')}（后端模型：一个租户身份仅一条组织成员关系/单一角色；`
      + '请为不同权限集使用不同 targetUserId）').toBe(0)
    await reLogin(page, targetAccount)
    return tenantId
  }

  const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
    headers: managerAuth,
    data: {
      code: `e2e_${roleSuffix}_${Date.now()}`,
      name: `E2E ${roleSuffix}`,
      actor_password: MANAGER.password,
    },
  })
  expect(roleResp.status(), `创建 E2E 角色失败：${await roleResp.text()}`).toBe(200)
  const roleId = ((await roleResp.json()) as { role_id: number }).role_id
  for (const permissionCode of permissions) {
    const permissionResp = await page.request.post(
      `/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`,
      {
        headers: managerAuth,
        data: { permission_code: permissionCode, actor_password: MANAGER.password },
      },
    )
    expect(
      permissionResp.status(),
      `授予 ${permissionCode} 失败：${await permissionResp.text()}`,
    ).toBe(200)
  }
  const grantResp = await page.request.post(
    `/api/governance/tenants/${tenantId}/principals/${tenantUserId}/roles`,
    {
      headers: managerAuth,
      data: { role_id: roleId, actor_password: MANAGER.password },
    },
  )
  expect(grantResp.status(), `授予 E2E 角色失败：${await grantResp.text()}`).toBe(200)

  await reLogin(page, ADMIN)
  const signerToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  // X-Tenant-ID 必传：require_legacy_tenant 以该头解析租户；admin 持多租户成员
  // 关系时缺头即 403「缺少唯一有效的租户成员关系」（fail closed，与 api.js 的
  // request() 全局注入行为一致）。
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: {
      Authorization: `Bearer ${signerToken}`,
      'Content-Type': 'application/json',
      'X-Tenant-ID': String(tenantId),
    },
    data: {
      user_id: targetUserId,
      tenant_user_id: tenantUserId,
      actor_password: ADMIN.password,
      reason: `e2e-${roleSuffix}`,
    },
  })
  expect(bindResp.status(), `签发 E2E 身份桥失败：${await bindResp.text()}`).toBe(200)
  await reLogin(page, targetAccount)
  return tenantId
}
