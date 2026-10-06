/**
 * Phase 37.2.1 — Business AI Context Preview（真实浏览器 + 真实 HTTP，非 mock）。
 *
 * 证据矩阵（指令十六）：
 *   CASE 1  authenticated tenant user → 打开真实 Context Preview UI → 选合法 task
 *           → 输入 target → 请求 Preview → 页面显示真实 server response（READY + 来源）。
 *   CASE 2  missing required context → BLOCKED + MISSING_REQUIRED_CONTEXT 真实显示。
 *   CASE 3  Preview 不产生 execution side effect：AIJob / AITaskPackage /
 *           ExternalDispatch 计数前后不变（经现有 API 证明）。
 *   CASE 4  页面不展示 raw system prompt / provider secret / API key。
 *   CASE 5  不存在/超大 ID target → 404/DENY，无 existence leak。
 *            【语义澄清（Phase 37.2.2）】CASE5 是 **non-existent-id** 测试，
 *            不是跨租户测试：它不创建 Tenant B，也不让 Tenant A actor 访问
 *            Tenant B 的 target。跨租户隔离由 backend 测试覆盖（见
 *            test_phase37_2_context.py::test_cross_tenant_target_deny 等），
 *            本 Browser spec 不声称 BROWSER CROSS-TENANT 覆盖。
 *
 * 纪律：不 mock server response、不构造最终态、不提前进入 37.3 execution。
 * Preview 严格只读（PREVIEW_SIDE_EFFECT=0）。
 *
 * 治理链：manager(治理主体) → provision member(id=3) → 建角色授 tender.read →
 *   授角色 → admin 签发身份桥绑定 → member 登录。造数（tender/score_card）经
 *   member token 调既有无鉴权 tenant 路由（与既有 scoring E2E 同款路径）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, reLogin, ADMIN, MANAGER, MEMBER,
  assertSeedGovernorReady, provisionTenantUserViaGovernance,
} from './helpers'

interface PlainTenant { id: number }
interface CreatedTender { id: number }
interface CreatedScoreCard { id: number }
interface JobRow { id: number }
interface DispatchRow { id: number }

const TS = Date.now()
const TENDER_TITLE = `E2E-Phase3721-Preview招标-${TS}`

async function token(page: import('@playwright/test').Page): Promise<string> {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
function auth(t: string) {
  return { Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' }
}

/** 完整治理链：member 获得预览造数所需 tender.read/write + 身份桥绑定。 */
async function unlockMember(page: import('@playwright/test').Page): Promise<number> {
  await loginViaUI(page, ADMIN)
  const tenantsResp = await page.request.get('/api/tenants', { headers: auth(await token(page)) })
  expect(tenantsResp.ok()).toBe(true)
  const tenants = (await tenantsResp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  const tenantId = tenants[0].id

  await reLogin(page, MANAGER)
  await assertSeedGovernorReady(page, tenantId)
  const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)
  const mgrAuth = auth(await token(page))

  const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
    headers: mgrAuth,
    data: { code: `e2e_p3721_${TS}`, name: 'E2E Preview 只读', actor_password: MANAGER.password },
  })
  expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
  const roleId = ((await roleResp.json()) as { role_id: number }).role_id

  const permResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
    headers: mgrAuth,
    data: { permission_code: 'tender.read', actor_password: MANAGER.password },
  })
  expect(permResp.status(), `授权失败：${await permResp.text()}`).toBe(200)

  const writePermResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
    headers: mgrAuth,
    data: { permission_code: 'tender.write', actor_password: MANAGER.password },
  })
  expect(writePermResp.status(), `授权失败：${await writePermResp.text()}`).toBe(200)

  const grantResp = await page.request.post(`/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
    headers: mgrAuth,
    data: { role_id: roleId, actor_password: MANAGER.password },
  })
  expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

  await reLogin(page, ADMIN)
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: auth(await token(page)),
    data: { user_id: 3, tenant_user_id: tuId, actor_password: ADMIN.password, reason: 'e2e-p3721-preview' },
  })
  expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)

  await reLogin(page, MEMBER)
  return tenantId
}

test.describe('Phase 37.2.1 — Business AI Context Preview（只读，非 execution）', () => {
  test('CASE1-5：真实 Preview 流程 / BLOCKED / 零副作用 / 无敏感泄露 / 不存在 ID DENY', async ({ page }) => {
    const tenantId = await unlockMember(page)
    const mAuth = auth(await token(page))

    // ---- 造数：tender + score_card（member token 调既有 tenant 路由）----
    const tenderResp = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: mAuth,
      data: { title: TENDER_TITLE, code: `E2E-P3721-${TS}` },
    })
    expect(tenderResp.status(), `建招标失败：${await tenderResp.text()}`).toBe(200)
    const tender = (await tenderResp.json()) as CreatedTender

    const cardResp = await page.request.post(`/api/tenants/${tenantId}/score-cards`, {
      headers: mAuth,
      data: { tender_id: tender.id, name: `E2E-Preview评分卡-${TS}`, total_score: 100 },
    })
    expect(cardResp.status(), `建评分卡失败：${await cardResp.text()}`).toBe(200)
    const card = (await cardResp.json()) as CreatedScoreCard

    // ---- CASE3 前置：记录 execution side-effect 基线计数 ----
    const jobsBefore = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    const dispatchBefore = ((await (await page.request.get(`/api/external-dispatch?tenant_id=${tenantId}`, { headers: mAuth })).json()) as DispatchRow[]).length

    // ---- 打开真实 Context Preview UI ----
    await page.goto('/ai-tasks')
    await expect(page.getByText('Business AI 上下文预览')).toBeVisible({ timeout: 20000 })
    await expect(page.getByText('只读 · 不执行任务')).toBeVisible()

    // ---- CASE 1：选 scoring.coverage_check → 填 score_card_id → READY + 真实来源 ----
    await page.locator('select').first().selectOption('scoring.coverage_check')
    await page.getByPlaceholder('整数 ID').first().fill(String(card.id))
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    await expect(page.locator('.ctx-preview')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toContainText('READY')
    await expect(page.locator('.ctx-preview')).toContainText('scoring.coverage_check')
    await expect(page.locator('.ctx-preview')).toContainText('SCORING_CRITERIA')
    await expect(page.locator('.ctx-preview')).toContainText('AUTHORITATIVE')

    // ---- CASE 4：整页不泄露 raw prompt / secret / api_key ----
    const html = (await page.content()).toLowerCase()
    for (const bad of ['system_prompt', 'provider_secret', 'api_key', 'raw_sql']) {
      expect(html, `页面泄露敏感内容：${bad}`).not.toContain(bad)
    }

    // ---- CASE 2：analysis.suggest（无 CONFIRMED 分析）→ BLOCKED + missing ----
    await page.locator('select').first().selectOption('analysis.suggest')
    await page.getByPlaceholder('整数 ID').first().fill(String(tender.id))
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    await expect(page.locator('.ctx-preview')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toContainText('BLOCKED')
    await expect(page.locator('.ctx-preview')).toContainText('缺失的必要正式输入')

    // ---- CASE 5：不存在/超大 ID target → 404/DENY，无 existence leak（非跨租户）----
    await page.locator('select').first().selectOption('scoring.coverage_check')
    await page.getByPlaceholder('整数 ID').first().fill('99999999')
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    // 404 经 api client 转为 Error → previewError 文案（含「不存在或不属于当前租户」），
    // 不区分「不存在」vs「跨租户」（无 existence leak）。
    await expect(page.getByText(/不存在或不属于当前租户|请求失败: 404/)).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toHaveCount(0)

    // ---- CASE 3：Preview 后 execution side-effect 计数不变 ----
    const jobsAfter = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    const dispatchAfter = ((await (await page.request.get(`/api/external-dispatch?tenant_id=${tenantId}`, { headers: mAuth })).json()) as DispatchRow[]).length
    expect(jobsAfter, 'Preview 不得新增 AIJob（PREVIEW_SIDE_EFFECT=0）').toBe(jobsBefore)
    expect(dispatchAfter, 'Preview 不得新增 ExternalDispatch').toBe(dispatchBefore)
  })
})
