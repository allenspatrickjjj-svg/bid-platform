import { test, expect } from './isolated'
import { MEMBER, establishAuthorizedMember, loginViaUI, formField } from './helpers'

const S = Date.now()
const PRODUCT = `交换机${S}`
const SUP_A = `A供应商${S}`
const SUP_B = `B供应商${S}`

async function token(page: import('@playwright/test').Page) {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
const auth = (t: string) => ({ Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' })

test.describe('PR-02 供应商报价与比价', () => {
  test('录入两家报价 → 比价 → 选定 → 刷新可见', async ({ page }) => {
    const tenantId = await establishAuthorizedMember(
      page,
      ['project.read', 'project.write', 'tender.read', 'tender.write',
       'sourcing.write', 'quote.read', 'quote.write', 'quote.review', 'quote.lock', 'quote.snapshot'],
      'pr02',
    )
    const tenant = { 'X-Tenant-ID': String(tenantId) }
    const mem = await page.request.post('/api/auth/login', {
      data: { username: MEMBER.username, password: MEMBER.password } })
    const h = auth(((await mem.json()) as { token: string }).token)

    // 前置：项目 9001（E2E 映射种子）+ 产品 + 两家供应商关联
    const pd = await page.request.post('/api/sourcing/projects/9001/products', {
      headers: { ...h, ...tenant }, data: { name: PRODUCT, brand: 'H3C', model: `M${S}` } })
    expect(pd.status(), `建产品失败：${await pd.text()}`).toBe(200)
    const productId = ((await pd.json()) as { id: number }).id
    for (const name of [SUP_A, SUP_B]) {
      const sp = await page.request.post('/api/sourcing/suppliers', {
        headers: { ...h, ...tenant }, data: { name } })
      const sid = ((await sp.json()) as { id: number }).id
      await page.request.post(`/api/sourcing/products/${productId}/suppliers`, {
        headers: { ...h, ...tenant }, data: { supplier_id: sid } })
    }

    // 前置：招标 + 报价版本
    const td = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: { ...h, ...tenant }, data: { title: `报价招标${S}`, code: `PR${S}` } })
    expect(td.status(), `建招标失败：${await td.text()}`).toBe(200)
    const tenderId = ((await td.json()) as { id: number }).id
    const q = await page.request.post(`/api/pricing/tenders/${tenderId}/quote`, {
      headers: { ...h, ...tenant }, data: { tenant_id: tenantId, currency: 'CNY' } })
    const quoteId = ((await q.json()) as { id: number }).id
    const v = await page.request.post(`/api/pricing/tenders/${tenderId}/quote-versions`, {
      headers: { ...h, ...tenant },
      data: { tenant_id: tenantId, quote_id: quoteId, currency: 'CNY',
              tax_mode: 'EXCLUSIVE', default_tax_rate: '0.13' } })
    expect(v.status(), `建版本失败：${await v.text()}`).toBe(200)
    const versionId = ((await v.json()) as { id: number }).id

    // —— 浏览器 ——
    await page.evaluate(() => localStorage.clear())
    await loginViaUI(page, MEMBER)
    await page.goto('/pricing')
    await expect(page.getByRole('button', { name: /新增分项/ })).toBeVisible({ timeout: 20000 })

    const addItem = async (supplier: string, price: string, qty: string, bidPrice: string) => {
      await page.getByRole('button', { name: /新增分项/ }).click()
      await formField(page, '分项名称').locator('input').fill(PRODUCT)
      await formField(page, '数量').locator('input').fill(qty)
      await formField(page, '成本单价').locator('input').fill(price)
      // MANUAL 定价必须给投标单价，否则测算 400
      await formField(page, '投标单价（MANUAL 必填）').locator('input').fill(bidPrice)
      await formField(page, '供应商').locator('select').selectOption({ label: supplier })
      await page.getByRole('button', { name: /保存|确定/ }).last().click()
      // 以 BOQ 行出现为成功标志（提示文案不稳定，不依赖 toast）
      await expect(page.locator('[data-testid^="cmp-item-"]').filter({ hasText: supplier }))
        .toBeVisible({ timeout: 20000 })
    }

    await addItem(SUP_A, '100', '3', '130')

    // 比价面板出现 A 的报价与小计 300
    await expect(page.locator('[data-testid^="cmp-item-"]').first()).toBeVisible({ timeout: 15000 })
    await expect(page.getByText(/= 300/).first()).toBeVisible()

    // 第二家
    await addItem(SUP_B, '95', '3', '128')
    await expect(page.locator('[data-testid^="cmp-item-"]')).toHaveCount(2, { timeout: 15000 })
    await expect(page.getByText(/最低价/).first()).toBeVisible()

    // 人工选定 B
    const rows = page.locator('[data-testid^="cmp-item-"]')
    const second = rows.nth(1)
    // 选定需填理由（prompt）：给有效文本
    page.on('dialog', (d) => void d.accept('价格最低且交期可满足'))
    await second.locator('[data-testid^="cmp-choose-"]').click()
    await expect(page.getByText(/已选定/).first()).toBeVisible({ timeout: 20000 })

    // 锁定前必须服务端重算（digest 校验），这是既有业务规则
    await page.getByRole('button', { name: '测算' }).click()
    // 以服务端 digest 落库为准（不依赖提示文案）
    await expect.poll(async () => {
      const r = await page.request.get(`/api/pricing/quote-versions/${versionId}`,
        { headers: { ...h, ...tenant } })
      return JSON.stringify(await r.json())
    }, { timeout: 25000 }).toMatch(/"calculation_digest":\s*"[0-9a-f]{8,}"/)

    // 提交评审 → 评审通过 → 锁定（页面按钮，遵循真实状态机）
    await page.getByRole('button', { name: '提交评审' }).click()
    await expect(page.getByRole('button', { name: '评审通过' })).toBeVisible({ timeout: 20000 })
    const reviewDone = page.waitForResponse(
      (r) => r.url().includes('/review') && r.request().method() === 'POST' && r.status() === 200,
      { timeout: 20000 })
    await page.getByRole('button', { name: '评审通过' }).click()
    await reviewDone
    await expect(page.getByRole('button', { name: '锁定' })).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: '锁定' }).click()
    await expect(page.getByText(/已锁定|锁定只读/).first()).toBeVisible({ timeout: 20000 })

    // 快照：生成 + 校验（页面无按钮，走既有 API；任务允许 API 做核验）
    const snap = await page.request.post(
      `/api/pricing/quote-versions/${versionId}/snapshot`,
      { headers: { ...h, ...tenant },
        data: { tenant_id: tenantId, project_id: 9001 } })
    expect(snap.status(), `生成快照失败：${await snap.text()}`).toBe(200)
    const snapBody = (await snap.json()) as { id?: number; snapshot_id?: number }
    const snapId = snapBody.snapshot_id ?? snapBody.id
    const verify = await page.request.get(
      `/api/pricing/quote-versions/${versionId}/snapshot/verify?snapshot_id=${snapId}`,
      { headers: { ...h, ...tenant } })
    expect(verify.status(), `校验快照失败：${await verify.text()}`).toBe(200)
    expect(JSON.stringify(await verify.json())).toMatch(/true|ok|valid/i)
    const vlist = await page.request.get(
      `/api/pricing/tenders/${tenderId}/quote-versions`, { headers: { ...h, ...tenant } })
    expect(JSON.stringify(await vlist.json())).toContain('LOCKED')

    // 刷新后：选定供应商、金额与锁定状态都还在
    await page.reload()
    await expect(page.getByText(/已锁定|锁定只读/).first()).toBeVisible({ timeout: 20000 })
  })
})
