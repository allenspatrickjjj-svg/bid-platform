/**
 * Phase 34 — 定价/报价引擎 Browser E2E（真实浏览器 + 真实 HTTP + 真实身份治理）。
 *
 * 链路（不 mock、不构造最终态）：
 *   种子治理主体 manager → 为 member 开通 TenantUser → 建角色 → 授 quote.* + analysis.*
 *   → legacy admin 签发身份桥绑定 → member 登录 → /pricing 建报价版本 → 加 BOQ 行
 *   → 服务端测算 → 提交评审 → 评审通过 → 锁定 → 生成快照 → digest 校验
 *
 * 断言的不变式：
 *   - 锁定后版本只读（UI 不再提供编辑/删除入口）
 *   - 改价派生 v2 DRAFT 时 v1 保持 LOCKED（权威无空窗）；仅 v2 锁定成功才原子取代 v1
 *   - 快照生成后 digest 可复算；后续改价/取代不改动历史快照
 *   - 金额来自服务端计算结果（非前端汇总）
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, reLogin, ADMIN, MANAGER, MEMBER,
  assertSeedGovernorReady, provisionTenantUserViaGovernance,
} from './helpers'

interface PlainTenant { id: number }

const TS = Date.now()
const TENDER_TITLE = `E2E-Phase34-报价招标-${TS}`
const PRODUCT_LINE = `E2E-核心交换机-${TS}`

const QUOTE_PERMS = ['quote.read', 'quote.write', 'quote.review', 'quote.lock', 'quote.snapshot']
const ANALYSIS_PERMS = ['analysis.read', 'analysis.edit', 'analysis.confirm']

async function defaultTenantId(page: import('@playwright/test').Page): Promise<number> {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const resp = await page.request.get('/api/tenants', { headers: { Authorization: `Bearer ${token}` } })
  expect(resp.ok()).toBe(true)
  const tenants = (await resp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  return tenants[0].id
}

/** 切换到 /pricing 并选中本 spec 的招标。 */
async function openPricing(page: import('@playwright/test').Page) {
  await page.goto('/pricing')
  const sel = page.locator('select.pr-select')
  await sel.waitFor({ state: 'attached', timeout: 20000 })
  await sel.locator('option', { hasText: TENDER_TITLE }).first()
    .waitFor({ state: 'attached', timeout: 20000 })
  await sel.selectOption({ label: TENDER_TITLE })
}

test.describe('Phase 34 报价锁定闭环', () => {
  test('member 走真实治理链：建版本 → 测算 → 评审 → 锁定 → 快照 → 改价新版本', async ({ page }) => {
    // ---- 1) 治理链路：为 member 开通租户身份并授权 quote.* / analysis.* ----
    await loginViaUI(page, MANAGER)
    const tenantId = await defaultTenantId(page)
    await assertSeedGovernorReady(page, tenantId)
    const mgrToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const mgrAuth = { Authorization: `Bearer ${mgrToken}`, 'Content-Type': 'application/json' }

    const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)

    const roleCode = `e2e_quote_${TS}`
    const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
      headers: mgrAuth, data: { code: roleCode, name: 'E2E 报价岗', actor_password: MANAGER.password },
    })
    expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
    const roleId = ((await roleResp.json()) as { role_id: number }).role_id
    for (const perm of [...QUOTE_PERMS, ...ANALYSIS_PERMS]) {
      const pr = await page.request.post(
        `/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
          headers: mgrAuth, data: { permission_code: perm, actor_password: MANAGER.password },
        })
      expect(pr.status(), `授 ${perm} 失败：${await pr.text()}`).toBe(200)
    }
    const grantResp = await page.request.post(
      `/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
        headers: mgrAuth, data: { role_id: roleId, actor_password: MANAGER.password },
      })
    expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

    // ---- 2) legacy admin 签发身份桥绑定 ----
    await reLogin(page, ADMIN)
    const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
      headers: { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' },
      data: { user_id: 3, tenant_user_id: tuId, actor_password: ADMIN.password,
              reason: 'e2e-phase34-quote' },
    })
    expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)

    // ---- 3) member 登录，建招标 + 报价版本 ----
    await reLogin(page, MEMBER)
    const memToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const memAuth = {
      Authorization: `Bearer ${memToken}`,
      'Content-Type': 'application/json',
      'X-Tenant-ID': String(tenantId),
    }
    const tenderResp = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: memAuth, data: { title: TENDER_TITLE, code: `E2E-Q-${TS}`, tenderer: 'E2E 招标人' },
    })
    expect(tenderResp.status(), `建招标失败：${await tenderResp.text()}`).toBe(200)
    const tenderId = ((await tenderResp.json()) as { id: number }).id

    const vResp = await page.request.post(
      `/api/pricing/tenders/${tenderId}/quote-versions`, {
        headers: memAuth,
        data: {
          tax_mode: 'EXCLUSIVE', default_tax_rate: 13,
          items: [{ name: PRODUCT_LINE, quantity: '2', unit: '台', unit_cost: '12.5',
                    pricing_mode: 'MANUAL', unit_bid_price: '16.8' }],
        },
      })
    expect(vResp.status(), `建报价版本失败：${await vResp.text()}`).toBe(200)
    const version = (await vResp.json()) as { id: number; version_no: number; status: string }
    expect(version.status).toBe('DRAFT')

    // ---- 4) UI：测算（服务端确定性引擎） ----
    await openPricing(page)
    await expect(page.locator('.content').getByText(PRODUCT_LINE).first())
      .toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '测算' }).click()
    // 含税 = 2×16.8×1.13 = 37.97；不含税 33.60
    // 注意：「不含税报价合计」包含「含税报价合计」子串，必须精确匹配 k-label
    const kpi = (label: string) =>
      page.locator('.kpi').filter({ has: page.getByText(label, { exact: true }) }).locator('.k-value')
    await expect(kpi('不含税报价合计')).toContainText('33.60', { timeout: 20000 })
    await expect(kpi('含税报价合计')).toContainText('37.97', { timeout: 20000 })

    // ---- 5) 提交评审 → 评审通过 → 锁定 ----
    await page.getByRole('button', { name: '提交评审' }).click()
    await expect(page.locator('.content').getByText('PENDING_REVIEW').first())
      .toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '评审通过' }).click()
    await expect(page.getByRole('button', { name: '锁定' })).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '锁定' }).click()
    await expect(page.locator('.content').getByText('LOCKED').first())
      .toBeVisible({ timeout: 20000 })

    // 锁定人服务端派生（member），不得为客户端可控值
    await expect(page.locator('.pr-meta')).toContainText('member', { timeout: 20000 })

    // ---- 6) 锁定后只读：不再有编辑/删除入口 ----
    await expect(page.locator('.content').getByText('锁定只读')).toBeVisible()
    await expect(page.locator('.row-ops').getByText('编辑')).toHaveCount(0)

    // ---- 7) 锁定版本「生成快照」控件可见；生成快照 + digest 可复算 ----
    await expect(page.getByRole('button', { name: '生成快照' })).toBeVisible({ timeout: 20000 })
    const snapResp = await page.request.post(
      `/api/pricing/quote-versions/${version.id}/snapshot`, {
        headers: memAuth, data: {},
      })
    expect(snapResp.status(), `生成快照失败：${await snapResp.text()}`).toBe(200)
    const snapshotId = ((await snapResp.json()) as { snapshot_id: number }).snapshot_id
    const verify1 = await page.request.get(
      `/api/pricing/quote-versions/${version.id}/snapshot/verify?snapshot_id=${snapshotId}`,
      { headers: memAuth })
    expect(verify1.status(), `快照校验失败：${await verify1.text()}`).toBe(200)
    const vfy1 = (await verify1.json()) as { reproducible: boolean; stored_digest: string }
    expect(vfy1.reproducible).toBe(true)
    const digestBefore = vfy1.stored_digest

    // ---- 8) 改价：派生新版本（v1 保持 LOCKED，v2 DRAFT；权威无空窗） ----
    await page.getByRole('button', { name: '改价（新版本）' }).click()
    await expect(page.locator('.pr-ver')).toContainText('v2', { timeout: 20000 })
    await expect(page.locator('.content').getByText('DRAFT').first()).toBeVisible()
    // v1 仍为权威 LOCKED（不得被立即取代）
    const histDuring = page.locator('table').last()
    await expect(histDuring.getByText('LOCKED').first()).toBeVisible()
    await expect(histDuring.getByText('SUPERSEDED')).toHaveCount(0)

    // ---- 8b) 重新锁定 v2（原子取代 v1） ----
    await page.getByRole('button', { name: '提交评审' }).click()
    await expect(page.locator('.content').getByText('PENDING_REVIEW').first()).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '评审通过' }).click()
    await expect(page.getByRole('button', { name: '锁定' })).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '锁定' }).click()
    await expect(page.locator('.content').getByText('LOCKED').first()).toBeVisible({ timeout: 20000 })
    // 历史：v1 → SUPERSEDED，v2 → LOCKED
    const histAfter = page.locator('table').last()
    await expect(histAfter.getByText('SUPERSEDED').first()).toBeVisible()

    // ---- 9) 历史快照(v1) 仍可复算且 digest 不变（改价/取代不得改动历史证据） ----
    const verify2 = await page.request.get(
      `/api/pricing/quote-versions/${version.id}/snapshot/verify?snapshot_id=${snapshotId}`,
      { headers: memAuth })
    expect(verify2.status(), `快照复算失败：${await verify2.text()}`).toBe(200)
    const vfy2 = (await verify2.json()) as { reproducible: boolean; stored_digest: string }
    expect(vfy2.reproducible).toBe(true)
    expect(vfy2.stored_digest).toBe(digestBefore)
  })
})
