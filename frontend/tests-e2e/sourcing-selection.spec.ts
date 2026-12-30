import { test, expect } from './isolated'
import { MEMBER, establishAuthorizedMember, loginViaUI, selectCurrentProject } from './helpers'

const S = Date.now()
const PROJECT_NAME = 'E2E 映射项目'
const PROJECT_ID = 9001
const PRODUCT = `核心交换机${S}`
const SUPPLIER = `代理商${S}`

async function token(page: import('@playwright/test').Page) {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
const auth = (t: string) => ({ Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' })

test.describe('BS-05 映射项目 → 寻源 → 人工确认', () => {
  test('产品可见 → 供应商 → 偏差 → 候选 → 确认 → 刷新持久化', async ({ page }) => {
    const tenantId = await establishAuthorizedMember(
      page,
      ['project.read', 'project.write', 'tender.read', 'tender.write',
       'sourcing.write', 'selection.write', 'selection.read', 'selection.confirm'],
      'bs05',
    )
    const tenant = { 'X-Tenant-ID': String(tenantId) }
    const mem = await page.request.post('/api/auth/login', {
      data: { username: MEMBER.username, password: MEMBER.password } })
    expect(mem.status(), 'member API 登录失败').toBe(200)
    const h = auth(((await mem.json()) as { token: string }).token)

    // 前置数据（API）：产品 + 一条负偏差参数、供应商与关联
    const pd = await page.request.post(`/api/sourcing/projects/${PROJECT_ID}/products`, {
      headers: { ...h, ...tenant },
      data: { name: PRODUCT, brand: 'H3C', model: `S5130-${S}`,
              specs: [{ spec_type: '技术', spec_name: '交换容量',
                        requirement_value: '>=598', our_value: '432',
                        match_status: '偏差' }] } })
    expect(pd.status(), `建产品失败：${await pd.text()}`).toBe(200)
    const productId = ((await pd.json()) as { id: number }).id

    const sup = await page.request.post('/api/sourcing/suppliers', {
      headers: { ...h, ...tenant }, data: { name: SUPPLIER } })
    expect(sup.status(), `建供应商失败：${await sup.text()}`).toBe(200)
    const supplierId = ((await sup.json()) as { id: number }).id

    // Selection 草稿版本（页面确认目标）
    const td = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: { ...h, ...tenant }, data: { title: `寻源招标${S}`, code: `SRC${S}` } })
    expect(td.status(), `建招标失败：${await td.text()}`).toBe(200)
    const tenderId = ((await td.json()) as { id: number }).id
    const sl = await page.request.post('/api/selections', {
      headers: { ...h, ...tenant },
      data: { tenant_id: tenantId, tender_id: tenderId, name: `寻源选型${S}` } })
    expect(sl.status(), `建选型失败：${await sl.text()}`).toBe(200)
    const selectionId = ((await sl.json()) as { id: number }).id
    const ver = await page.request.post(`/api/selections/${selectionId}/versions?tenant_id=${tenantId}`, {
      headers: { ...h, ...tenant }, data: { tenant_id: tenantId } })
    expect(ver.status(), `建版本失败：${await ver.text()}`).toBe(200)
    const versionId = ((await ver.json()) as { id: number }).id

    // —— 以下为真实页面操作 ——
    await page.evaluate(() => localStorage.clear())
    await loginViaUI(page, MEMBER)
    // 顶栏当前项目切到映射项目（种子名「E2E 映射项目」）；
    // 页面未选项目时渲染「请选择项目」空态（不再回退第一个项目）
    await selectCurrentProject(page, PROJECT_NAME)
    await page.goto('/sourcing')
    await expect(page.locator('[data-testid="src-product"]')).toBeVisible({ timeout: 20000 })

    // 1) 映射项目出现在项目下拉
    const projSelect = page.locator('select:not(.pctx-select)').first()
    await expect(projSelect.locator('option', { hasText: PROJECT_NAME }).first())
      .toBeAttached({ timeout: 15000 })
    await projSelect.selectOption({ label: PROJECT_NAME })

    // 2) 刚建的产品出现在产品下拉（数据流修复的直接验收）
    const prodSelect = page.locator('[data-testid="src-product"]')
    await expect(prodSelect.locator('option', { hasText: PRODUCT }).first())
      .toBeAttached({ timeout: 15000 })
    await prodSelect.selectOption(String(productId))

    // 3) 技术偏差可见（负偏差提示）
    await expect(page.locator('[data-testid="src-dev-summary"]')).toContainText('偏差', { timeout: 15000 })
    await expect(page.getByText(/交换容量/).first()).toBeVisible()

    // 4) 关联供应商（页面动作）
    await page.locator('[data-testid="src-supplier"]').selectOption({ label: SUPPLIER })
    await page.getByRole('button', { name: '关联' }).click()

    // 5) 加入选型候选
    await page.locator('[data-testid="src-version"]').fill(String(versionId))
    await page.locator('[data-testid="src-bridge"]').click()
    await expect(page.getByText(/已加入选型候选|已在选型候选中/)).toBeVisible({ timeout: 15000 })

    // 5b) 业务前置：为该候选建立需求与匹配（确认接口要求每条需求均有匹配结论）
    // 候选 id：先经 API 加入（同一幂等接口），页面点击随后复用同一条候选
    const bridge = await page.request.post(`/api/sourcing/projects/${PROJECT_ID}/selection-bridge`, {
      headers: { ...h, ...tenant },
      data: { product_id: productId, selection_version_id: versionId, supplier_id: supplierId } })
    expect(bridge.status(), `加入候选失败：${await bridge.text()}`).toBe(200)
    const candidateId = ((await bridge.json()) as { candidate_id: number }).candidate_id

    const reqResp = await page.request.post(`/api/selection-versions/${versionId}/requirements`, {
      headers: { ...h, ...tenant },
      data: { tenant_id: tenantId, normalized_requirement: '交换容量',
              required_value: '598', unit: 'Gbps', operator: '>=',
              enforcement: 'WARNING', category: '技术' } })
    expect(reqResp.status(), `建需求失败：${await reqResp.text()}`).toBe(200)
    const requirementId = ((await reqResp.json()) as { id: number }).id
    const mResp = await page.request.post(`/api/selection-versions/${versionId}/matches`, {
      headers: { ...h, ...tenant },
      data: { tenant_id: tenantId, requirement_id: requirementId,
              candidate_id: candidateId, actual_value: '432',
              comparison_operator: '>=', unit: 'Gbps' } })
    expect(mResp.status(), `建匹配失败：${await mResp.text()}`).toBe(200)

    // 6) 提交评审 → 人工确认（负偏差风险确认 + 选型依据）
    await page.locator('[data-testid="src-submit"]').click()
    // 提交成功后确认按钮才可用；以最终确认成功反向证明状态流转（不猜字段名）
    await page.waitForTimeout(1200)

    // 第一个是风险确认（confirm），第二个是选型依据（prompt）：都要给有效值
    page.on('dialog', (d) => void d.accept('技术满足且价格可接受'))
    await page.locator('[data-testid="src-confirm"]').click()
    await expect.poll(async () => {
      const r = await page.request.get(`/api/selections/${selectionId}/versions?tenant_id=${tenantId}`,
        { headers: { ...h, ...tenant } })
      return JSON.stringify(await r.json())
    }, { timeout: 25000 }).toContain('CONFIRMED')

    // 7) 刷新后服务端仍为 CONFIRMED，且候选指向本产品
    await page.reload()
    const conf = await page.request.get(`/api/selections/${selectionId}/versions?tenant_id=${tenantId}`,
      { headers: { ...h, ...tenant } })
    expect(conf.status(), '读取版本列表失败').toBe(200)
    expect(JSON.stringify(await conf.json())).toContain('CONFIRMED')

    // 数据库关联核验：候选来自 sourcing 且产品挂在该项目
    const cand = await page.request.get(
      `/api/sourcing/projects/${PROJECT_ID}/candidates`, { headers: { ...h, ...tenant } })
    const rows = ((await cand.json()) as { candidates: Array<{ id: number }> }).candidates
    expect(rows.map((r) => r.id)).toContain(productId)
  })
})
