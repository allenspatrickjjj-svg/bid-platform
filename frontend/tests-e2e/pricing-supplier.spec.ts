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
       'sourcing.write', 'quote.read', 'quote.write'],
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

    // —— 浏览器 ——
    await page.evaluate(() => localStorage.clear())
    await loginViaUI(page, MEMBER)
    await page.goto('/pricing')
    await expect(page.getByRole('button', { name: /新增分项/ })).toBeVisible({ timeout: 20000 })

    const addItem = async (supplier: string, price: string, qty: string) => {
      await page.getByRole('button', { name: /新增分项/ }).click()
      await formField(page, '分项名称').locator('input').fill(PRODUCT)
      await formField(page, '数量').locator('input').fill(qty)
      await formField(page, '成本单价').locator('input').fill(price)
      await formField(page, '供应商').locator('select').selectOption({ label: supplier })
      await page.getByRole('button', { name: /保存|确定/ }).last().click()
      // 以 BOQ 行出现为成功标志（提示文案不稳定，不依赖 toast）
      await expect(page.locator('[data-testid^="cmp-item-"]').filter({ hasText: supplier }))
        .toBeVisible({ timeout: 20000 })
    }

    await addItem(SUP_A, '100', '3')

    // 比价面板出现 A 的报价与小计 300
    await expect(page.locator('[data-testid^="cmp-item-"]').first()).toBeVisible({ timeout: 15000 })
    await expect(page.getByText(/= 300/).first()).toBeVisible()

    // 第二家
    await addItem(SUP_B, '95', '3')
    await expect(page.locator('[data-testid^="cmp-item-"]')).toHaveCount(2, { timeout: 15000 })
    await expect(page.getByText(/最低价/).first()).toBeVisible()

    // 人工选定 B
    const rows = page.locator('[data-testid^="cmp-item-"]')
    const second = rows.nth(1)
    // 选定需填理由（prompt）：给有效文本
    page.on('dialog', (d) => void d.accept('价格最低且交期可满足'))
    await second.locator('[data-testid^="cmp-choose-"]').click()
    await expect(page.getByText(/已选定/).first()).toBeVisible({ timeout: 20000 })

    // 刷新后仍显示已选定（服务端持久化）
    await page.reload()
    await expect(page.getByText(/已选定/).first()).toBeVisible({ timeout: 20000 })
  })
})
