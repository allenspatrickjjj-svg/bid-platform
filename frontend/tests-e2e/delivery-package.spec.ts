import { test, expect } from './isolated'
import zlib from 'node:zlib'
import { MEMBER, establishAuthorizedMember, loginViaUI, selectCurrentProject } from './helpers'

const S = Date.now()
const PROJECT_NAME = 'E2E 映射项目'
const TITLE = `交付包${S}`

async function token(page: import('@playwright/test').Page) {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
const auth = (t: string) => ({ Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' })

/** 读 zip 内指定条目（无第三方依赖）：返回 { name: Buffer } */
function unzip(buf: Buffer): Record<string, Buffer> {
  const out: Record<string, Buffer> = {}
  for (let i = 0; i < buf.length - 4; i++) {
    if (buf.readUInt32LE(i) !== 0x04034b50) continue
    const method = buf.readUInt16LE(i + 8)
    let compSize = buf.readUInt32LE(i + 18)
    const nameLen = buf.readUInt16LE(i + 26)
    const extraLen = buf.readUInt16LE(i + 28)
    const name = buf.subarray(i + 30, i + 30 + nameLen).toString('utf8')
    const start = i + 30 + nameLen + extraLen
    if (!compSize) compSize = buf.length - start
    const raw = buf.subarray(start, start + compSize)
    out[name] = method === 0 ? raw : zlib.inflateRawSync(raw)
  }
  return out
}

test.describe('DL-01 交付成果包', () => {
  test('创建 → 冻结 → 导出 → 刷新可见', async ({ page }) => {
    const tenantId = await establishAuthorizedMember(
      page, ['project.read', 'project.write', 'agent.review'],
      'dl01')
    const tenant = { 'X-Tenant-ID': String(tenantId) }
    const mem = await page.request.post('/api/auth/login', {
      data: { username: MEMBER.username, password: MEMBER.password } })
    const h = auth(((await mem.json()) as { token: string }).token)

    // 前置：已确认澄清函（成果来源）
    const lr = await page.request.post('/api/clarification/letters', {
      headers: { ...h, ...tenant },
      data: { project_id: 9001, title: `交付澄清${S}`,
              text: '技术参数要求未明确，投标人自行判断' } })
    expect(lr.status(), `建澄清函失败：${await lr.text()}`).toBe(200)
    const letterId = ((await lr.json()) as { id: number }).id
    const cf = await page.request.post(`/api/clarification/letters/${letterId}/confirm`, {
      headers: { ...h, ...tenant }, data: {} })
    expect(cf.status(), `确认澄清函失败：${await cf.text()}`).toBe(200)

    // 前置：成果包 + 两个章节（澄清 + 手工基本信息）
    const pk = await page.request.post('/api/delivery/packages', {
      headers: { ...h, ...tenant }, data: { project_id: 9001, title: TITLE } })
    expect(pk.status(), `建成果包失败：${await pk.text()}`).toBe(200)
    const pkgId = ((await pk.json()) as { id: number }).id
    await page.request.post(`/api/delivery/packages/${pkgId}/items`, {
      headers: { ...h, ...tenant },
      data: { section_key: 'basic', source_type: 'manual',
              manual_text: `项目：${PROJECT_NAME}\n投标人：E2E` } })
    const it = await page.request.post(`/api/delivery/packages/${pkgId}/items`, {
      headers: { ...h, ...tenant },
      data: { section_key: 'clarification', source_type: 'clarification', source_id: letterId } })
    expect(it.status(), `加章节失败：${await it.text()}`).toBe(200)

    // —— 浏览器 ——
    await page.evaluate(() => localStorage.clear())
    await loginViaUI(page, MEMBER)
    // 成果包归属映射项目 9001（种子名「E2E 映射项目」）；页面要求先有当前项目
    await selectCurrentProject(page, 'E2E 映射项目')
    await page.goto('/delivery')
    await expect(page.locator(`[data-testid="dl-pkg-${pkgId}"]`)).toBeVisible({ timeout: 20000 })
    await page.locator(`[data-testid="dl-pkg-${pkgId}"]`).click()
    await expect(page.locator('[data-testid="dl-item-clarification"]')).toBeVisible({ timeout: 15000 })

    // 冻结（确认框）
    page.on('dialog', (d) => void d.accept())
    await page.locator('[data-testid="dl-freeze"]').click()
    await expect(page.locator('[data-testid="dl-status"]')).toContainText('已冻结', { timeout: 20000 })

    // 导出 ZIP
    // 页面导出按钮：真实点击并断言浏览器收到下载
    const dl = page.waitForEvent('download', { timeout: 25000 })
    await page.locator('[data-testid="dl-export"]').click()
    const file = await dl
    expect(await file.path(), '浏览器应收到下载文件').toBeTruthy()

    // 内容与冻结版本一致性：同受权接口取回并校验 manifest
    const zipResp = await page.request.get(
      `/api/delivery/packages/${pkgId}/export.zip`, { headers: { ...h, ...tenant } })
    expect(zipResp.status(), `导出失败：${await zipResp.text()}`).toBe(200)
    const files = unzip(Buffer.from(await zipResp.body()))

    const manifest = JSON.parse(files['manifest.json'].toString('utf8')) as
      { package_id: number; files: Array<{ file: string; sha256: string }> }
    expect(manifest.package_id).toBe(pkgId)
    expect(manifest.files.length).toBeGreaterThanOrEqual(2)

    // 刷新后仍是已冻结
    await page.reload()
    await page.locator(`[data-testid="dl-pkg-${pkgId}"]`).click()
    await expect(page.locator('[data-testid="dl-status"]')).toContainText('已冻结', { timeout: 20000 })
  })
})
