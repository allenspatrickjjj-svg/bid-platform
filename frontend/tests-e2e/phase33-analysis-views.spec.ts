/**
 * Phase 33.6 — Business/Technical/Price Workspace 三域视图 E2E（真实浏览器 + 真实 HTTP）。
 *
 * 证据矩阵（对应 docs/phase-33 规格 §「Business/Technical/Price view → real analysis data」）：
 *   同一 confirmed Structured Tender Analysis 版本 → 三个路由视图各自仅渲染对应
 *   domain 的真实条目（BUSINESS/TECHNICAL/PRICE），互不串域、非评分投影。
 *
 * 真实链路（不 mock / 不构造最终态）：
 *   种子治理主体 manager → 为 member 开通 TenantUser → 建角色 → 授 analysis.*
 *   → 授角色 → legacy admin 签发身份桥绑定 → member 登录
 *   → member 经 create-version API 建 draft（analysis.edit）→ PATCH 每条 item 置 CONFIRMED
 *   → confirm-version（analysis.confirm）→ 三视图读取真实 confirmed 数据。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts）；demo 数据按招标标题选择器隔离。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, reLogin, ADMIN, MANAGER, MEMBER,
  assertSeedGovernorReady, provisionTenantUserViaGovernance,
} from './helpers'

interface PlainTenant { id: number }
interface CreatedVersion { id: number; status: string; items?: Array<{ id: number; status: string }> }

const TS = Date.now()
const TENDER_TITLE = `E2E-Phase33-三域视图招标-${TS}`
const REQ_BIZ = `E2E-商务资质要求-${TS}`
const REQ_TECH = `E2E-技术指标要求-${TS}`
const REQ_PRICE = `E2E-价格评分要求-${TS}`

/** 以当前登录态取默认租户 id。 */
async function defaultTenantId(page: import('@playwright/test').Page): Promise<number> {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const resp = await page.request.get('/api/tenants', { headers: { Authorization: `Bearer ${token}` } })
  expect(resp.ok()).toBe(true)
  const tenants = (await resp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  return tenants[0].id
}

test.describe('Phase 33.6 三域分析视图 → 真实分析数据', () => {
  test('同一 confirmed 版本 → 商务/技术/价格三视图各自渲染对应 domain 真实条目', async ({ page }) => {
    // ---- 1) 治理链路：manager 为 member 开通 TenantUser + 建角色 + 授 analysis.* ----
    await loginViaUI(page, MANAGER)
    const tenantId = await defaultTenantId(page)
    await assertSeedGovernorReady(page, tenantId)
    const mgrToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const mgrAuth = { Authorization: `Bearer ${mgrToken}`, 'Content-Type': 'application/json' }

    const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)

    const roleCode = `e2e_analysis_${TS}`
    const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
      headers: mgrAuth, data: { code: roleCode, name: 'E2E 分析岗', actor_password: MANAGER.password },
    })
    expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
    const roleId = ((await roleResp.json()) as { role_id: number }).role_id
    for (const perm of ['analysis.read', 'analysis.edit', 'analysis.confirm']) {
      const pr = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
        headers: mgrAuth, data: { permission_code: perm, actor_password: MANAGER.password },
      })
      expect(pr.status(), `授 ${perm} 失败：${await pr.text()}`).toBe(200)
    }
    const grantResp = await page.request.post(`/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
      headers: mgrAuth, data: { role_id: roleId, actor_password: MANAGER.password },
    })
    expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

    // ---- 2) legacy admin 签发身份桥绑定 member → TenantUser ----
    await reLogin(page, ADMIN)
    const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const adminAuth = { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' }
    const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
      headers: adminAuth,
      data: { user_id: 3, tenant_user_id: tuId, actor_password: ADMIN.password, reason: 'e2e-phase33-views' },
    })
    expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)

    // ---- 3) member 登录（绑定+授权已落库）----
    await reLogin(page, MEMBER)
    const memToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const memAuth = {
      Authorization: `Bearer ${memToken}`,
      'Content-Type': 'application/json',
      'X-Tenant-ID': String(tenantId),
    }

    // ---- 4) member 建本 spec 专属 tender ----
    const tenderResp = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: memAuth,
      data: { title: TENDER_TITLE, code: `E2E-${TS}`, tenderer: 'E2E 招标人' },
    })
    expect(tenderResp.status(), `建招标失败：${await tenderResp.text()}`).toBe(200)
    const tenderId = ((await tenderResp.json()) as { id: number }).id

    // ---- 5) 建 draft 版本（3 条不同 domain 的 AI 提取条目）----
    const createResp = await page.request.post(`/api/tenders/${tenderId}/analysis/versions`, {
      headers: memAuth,
      data: {
        items: [
          { domain: 'BUSINESS', requirement: REQ_BIZ, mandatory: false, extraction_source: 'AI', response_strategy: '商务响应对策' },
          { domain: 'TECHNICAL', requirement: REQ_TECH, mandatory: true, extraction_source: 'AI', response_strategy: '技术响应对策' },
          { domain: 'PRICE', requirement: REQ_PRICE, mandatory: false, extraction_source: 'AI', response_strategy: '价格响应对策' },
        ],
      },
    })
    expect(createResp.status(), `建 draft 失败：${await createResp.text()}`).toBe(200)
    const draft = (await createResp.json()) as CreatedVersion
    expect(draft.status).not.toBe('CONFIRMED') // AI 产物绝不直接 CONFIRMED
    expect(draft.items?.length).toBe(3)

    // ---- 6) 人工确认前置：每条 item 须置 CONFIRMED（analysis.edit）----
    for (const it of draft.items || []) {
      const patch = await page.request.patch(`/api/analysis-items/${it.id}`, {
        headers: memAuth, data: { status: 'CONFIRMED' },
      })
      expect(patch.status(), `置 item ${it.id} CONFIRMED 失败：${await patch.text()}`).toBe(200)
    }
    // draft → PENDING_REVIEW → confirm（真实身份链：User→Bridge→TenantUser→RBAC）
    const submitResp = await page.request.post(`/api/analysis-versions/${draft.id}/submit`, {
      headers: memAuth, data: {},
    })
    expect(submitResp.status(), `提交评审失败：${await submitResp.text()}`).toBe(200)
    const confirmResp = await page.request.post(`/api/analysis-versions/${draft.id}/confirm`, {
      headers: memAuth, data: {},
    })
    expect(confirmResp.status(), `人工确认失败：${await confirmResp.text()}`).toBe(200)

    // ---- 7) 三视图读取真实 confirmed 数据（UI 渲染层证据）----
    // 商务视图：仅见商务条目，不见技术/价格
    await page.goto('/analysis/business')
    const sel = page.locator('select.an-select')
    await sel.waitFor({ state: 'attached', timeout: 20000 })
    await sel.locator('option', { hasText: TENDER_TITLE }).first().waitFor({ state: 'attached', timeout: 20000 })
    await sel.selectOption({ label: TENDER_TITLE })
    await expect(page.locator('.content').getByText(REQ_BIZ).first()).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.content').getByText(REQ_TECH)).toHaveCount(0)
    await expect(page.locator('.content').getByText(REQ_PRICE)).toHaveCount(0)
    // 版本徽标 + CONFIRMED 状态可见（真实版本，非模拟投影）
    await expect(page.locator('.content').getByText(/版本 v\d+/)).toBeVisible()
    await expect(page.locator('.content').getByText('CONFIRMED').first()).toBeVisible()

    // 技术视图：仅见技术条目（强制标记可见）
    await page.goto('/analysis/technical')
    const sel2 = page.locator('select.an-select')
    await sel2.waitFor({ state: 'attached', timeout: 20000 })
    await sel2.locator('option', { hasText: TENDER_TITLE }).first().waitFor({ state: 'attached', timeout: 20000 })
    await sel2.selectOption({ label: TENDER_TITLE })
    await expect(page.locator('.content').getByText(REQ_TECH).first()).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.content').getByText(REQ_BIZ)).toHaveCount(0)
    await expect(page.locator('.content').getByText(REQ_PRICE)).toHaveCount(0)
    await expect(page.locator('.content').getByText('强制')).toBeVisible()

    // 价格视图：仅见价格条目
    await page.goto('/analysis/price')
    const sel3 = page.locator('select.an-select')
    await sel3.waitFor({ state: 'attached', timeout: 20000 })
    await sel3.locator('option', { hasText: TENDER_TITLE }).first().waitFor({ state: 'attached', timeout: 20000 })
    await sel3.selectOption({ label: TENDER_TITLE })
    await expect(page.locator('.content').getByText(REQ_PRICE).first()).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.content').getByText(REQ_BIZ)).toHaveCount(0)
    await expect(page.locator('.content').getByText(REQ_TECH)).toHaveCount(0)
  })
})
