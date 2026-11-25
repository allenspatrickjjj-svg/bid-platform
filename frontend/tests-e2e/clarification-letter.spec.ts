import { test, expect } from './isolated'
import fs from 'node:fs'
import zlib from 'node:zlib'
import { establishAuthorizedMember } from './helpers'

/** 从 docx（zip）中取出 word/document.xml 文本：无第三方依赖的最小实现。 */
function docxText(file: string): string {
  const buf = fs.readFileSync(file)
  // 遍历本地文件头（PK\x03\x04），找到 word/document.xml 并 inflateRaw
  for (let i = 0; i < buf.length - 4; i++) {
    if (buf.readUInt32LE(i) !== 0x04034b50) continue
    const method = buf.readUInt16LE(i + 8)
    let compSize = buf.readUInt32LE(i + 18)
    const nameLen = buf.readUInt16LE(i + 26)
    const extraLen = buf.readUInt16LE(i + 28)
    const name = buf.subarray(i + 30, i + 30 + nameLen).toString('utf8')
    const dataStart = i + 30 + nameLen + extraLen
    if (name === 'word/document.xml') {
      if (!compSize) compSize = buf.length - dataStart
      const raw = buf.subarray(dataStart, dataStart + compSize)
      const out = method === 0 ? raw : zlib.inflateRawSync(raw)
      return out.toString('utf8')
    }
  }
  return ''
}

const STAMP = Date.now()
const PROJECT = `CL澄清项目${STAMP}`
const LETTER = `澄清函${STAMP}`
const EDITED = `人工改写请明确技术参数数值${STAMP}`
const DOC_TEXT = [
  'XX医院设备采购招标文件',
  '技术参数要求未明确，投标人自行判断',
  '交付边界与前述章节要求不一致',
  '付款方式按合同约定',
].join('\n')

async function token(page: import('@playwright/test').Page): Promise<string> {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
const auth = (t: string) => ({ Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' })

test.describe('BC-01 澄清问询函', () => {
  test('生成 → 编辑 → 保存 → 刷新 → 确认 → 导出 DOCX', async ({ page }) => {
    const tenantId = await establishAuthorizedMember(
      page,
      ['project.read', 'project.write', 'tender.read', 'tender.write', 'agent.review'],
      'clarify',
    )
    const tenant = { 'X-Tenant-ID': String(tenantId) }
    const h = auth(await token(page))

    // 造数：项目（member）
    const projResp = await page.request.post(`/api/tenants/${tenantId}/projects`, {
      headers: { ...h, ...tenant },
      data: { name: PROJECT, tenderer: '测试招标人', description: '澄清用例' },
    })
    expect(projResp.status(), `建项目失败：${await projResp.text()}`).toBe(200)
    const projectId = ((await projResp.json()) as { id: number }).id

    const letterResp = await page.request.post('/api/clarification/letters', {
      headers: { ...h, ...tenant },
      data: { project_id: projectId, text: DOC_TEXT, title: LETTER },
    })
    expect(letterResp.status(), `建函失败：${await letterResp.text()}`).toBe(200)
    const letter = (await letterResp.json()) as { id: number; items: unknown[] }
    expect(letter.items.length, '应识别出待澄清问题').toBeGreaterThan(0)

    // 1) 打开页面并切换项目
    await page.goto('/clarification')
    await expect(page.locator('[data-testid="cl-project"]')).toBeVisible()
    await page.locator('[data-testid="cl-project"] select').selectOption({ label: PROJECT })

    // 2) 打开函件，原文依据可追溯
    await page.locator(`[data-testid="cl-letter-${letter.id}"]`).click()
    await expect(page.getByText(/依据（line:/).first()).toBeVisible()

    // 3) 未确认不可导出
    await expect(page.locator('[data-testid="cl-export"]')).toBeDisabled()

    // 4) 真实输入并校验回显
    const q = page.locator('[data-testid="cl-q-0"]')
    await q.fill(EDITED)
    await expect(q).toHaveValue(EDITED)
    await page.locator('[data-testid="cl-save"]').click()
    await expect(page.getByText(/草稿已保存 v\d+/)).toBeVisible({ timeout: 15000 })

    // 5) 刷新后正文仍在
    await page.reload()
    await page.locator('[data-testid="cl-project"] select').selectOption({ label: PROJECT })
    await page.locator(`[data-testid="cl-letter-${letter.id}"]`).click()
    await expect(page.locator('[data-testid="cl-q-0"]')).toHaveValue(EDITED)

    // 6) 确认正式
    page.on('dialog', (d) => void d.accept())
    await page.locator('[data-testid="cl-confirm"]').click()
    await expect(page.getByText(/已确认，可导出正式问询函/)).toBeVisible({ timeout: 15000 })

    // 7) 确认后可导出，并校验 DOCX 内含人工编辑文字
    const dl = page.waitForEvent('download')
    await page.locator('[data-testid="cl-export"]').click()
    const file = await dl
    expect(file.suggestedFilename()).toMatch(/\.docx$/)
    const dlPath = await file.path()
    expect(dlPath, '下载文件应落盘').toBeTruthy()
    const xml = docxText(dlPath as string)
    expect(xml.length, 'DOCX 正文 XML 应可解析').toBeGreaterThan(200)
    // 人工编辑的文字必须出现在正式函件正文里（按词切分以避开 XML 转义干扰）
    expect(xml.includes('人工改写'), 'DOCX 应包含人工编辑内容').toBe(true)
    expect(xml.includes(String(STAMP)), 'DOCX 应来自本次已确认版本').toBe(true)

    // 8) 确认后不可再保存草稿（旧版本不可覆盖）
    await expect(page.locator('[data-testid="cl-save"]')).toBeDisabled()
  })

  test('无 agent.review：页面确认被拒，状态仍为 DRAFT', async ({ page }) => {
    const tenantId = await establishAuthorizedMember(
      page, ['project.read', 'project.write', 'tender.read'], 'clarify_norev')
    const tenant = { 'X-Tenant-ID': String(tenantId) }
    const h = auth(await token(page))
    const pj = await page.request.post(`/api/tenants/${tenantId}/projects`, {
      headers: { ...h, ...tenant }, data: { name: `${PROJECT}n`, tenderer: 'x', description: 'd' } })
    const projectId = ((await pj.json()) as { id: number }).id
    const lr = await page.request.post('/api/clarification/letters', {
      headers: { ...h, ...tenant }, data: { project_id: projectId, title: `${LETTER}n` } })
    expect(lr.status(), `建函失败：${await lr.text()}`).toBe(200)
    const letterId = ((await lr.json()) as { id: number }).id

    await page.goto('/clarification')
    await page.locator('[data-testid="cl-project"] select').selectOption({ label: `${PROJECT}n` })
    await page.locator(`[data-testid="cl-letter-${letterId}"]`).click()
    page.on('dialog', (d) => void d.accept())
    await page.locator('[data-testid="cl-confirm"]').click()
    // 页面不得出现“已确认”成功提示；服务端状态必须仍为 DRAFT
    await expect(page.getByText(/已确认，可导出正式问询函/)).toHaveCount(0)
    const check = await page.request.get(`/api/clarification/letters/${letterId}`, {
      headers: { ...h, ...tenant } })
    expect(((await check.json()) as { status: string }).status).toBe('DRAFT')
  })
})
