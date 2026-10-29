/**
 * Phase 61 — 列表按核对状态筛选：筛选空态 + 计数 + 无自查项仅出现在「全部」
 *
 * 独立 spec（Phase 14.4 per-spec 隔离 backend）：本文件独占一个全新库，
 * 状态完全可控——只建 1 个「全清」招标，从而确定性地构造
 * 「有不满足项（0）」「有待核对（0）」两个空筛选结果，验证空态文案。
 * （tenders.spec.ts 的同库前序用例已覆盖四种状态，无法构造空筛选，
 *   故空态契约放本文件；筛选/排序主行为在 tenders.spec.ts 第 6 例。）
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, establishAuthorizedMember,
  createTenderViaUI,
  ADMIN, MEMBER,
} from './helpers'

test.describe('招标列表核对状态筛选（Phase 61）', () => {
  test('筛选为空时给出明确空态；计数与状态一致；无自查项仅出现在「全部」', async ({ page }) => {
    // 权限同汇总端点（tender.read；种入/核对写为 tender.write）。
    const tenantId = await establishAuthorizedMember(
      page, ['tender.read', 'tender.write'], 'p61empty', MEMBER, 3)
    await navItem(page, '招标作战中心').click()

    // 1) 全新库只建 1 个招标，种 1 条自查项并人工核对为「满足」→ 全清态
    const title = `E2E 筛选空态 ${Date.now()}`
    await createTenderViaUI(page, title)

    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    expect(listResp.ok()).toBe(true)
    const tenders = (await listResp.json()) as { id: number; title: string }[]
    const tenderId = tenders.find((t) => t.title === title)!.id

    const disqResp = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
      headers: auth,
      data: { tenant_id: tenantId, name: '投标文件须法定代表人或授权代表签字', category: 'disqualification', requirement_type: 'must', content: '', source_ref: '招标文件解析自动填充（废标/否决条款自查）' },
    })
    expect(disqResp.ok(), `种入废标项失败：${disqResp.status()}`).toBe(true)
    const disqId = ((await disqResp.json()) as { id: number }).id
    const checkResp = await page.request.patch(
      `/api/tenders/${tenderId}/requirements/${disqId}/check`,
      { headers: auth, data: { tenant_id: tenantId, check_status: 'satisfied' } })
    expect(checkResp.ok(), `核对失败：${checkResp.status()} ${await checkResp.text()}`).toBe(true)

    // 2) 刷新 → 列表：全新库恰 1 个招标，四档计数确定（不硬编码之外的任何数）
    await page.reload()
    await navItem(page, '招标作战中心').click()

    const listPanel = page.locator('.panel', { hasText: '招标项目列表' })
    const filters = listPanel.locator('.tc-abol-filters')
    await expect(filters).toBeVisible()
    await expect(filters.getByRole('button', { name: '全部（1）' })).toBeVisible()
    await expect(filters.getByRole('button', { name: '有不满足项（0）' })).toBeVisible()
    await expect(filters.getByRole('button', { name: '有待核对（0）' })).toBeVisible()
    await expect(filters.getByRole('button', { name: '已全清（1）' })).toBeVisible()

    // 3) 「有不满足项」空筛选：明确空态 + 红线声明，且不出现任何数据行
    await filters.getByRole('button', { name: /^有不满足项（/ }).click()
    await expect(listPanel.locator('tbody tr')).toHaveCount(1) // 仅空态行
    await expect(listPanel.locator('.tc-empty'))
      .toHaveText(/当前没有核对为「不满足」的废标\/否决自查项（系统仅提示，不自动判定废标）/)

    // 4) 「有待核对」空筛选：空态口径为「均已人工核对」，不谎称「全部满足」
    await filters.getByRole('button', { name: /^有待核对（/ }).click()
    await expect(listPanel.locator('tbody tr')).toHaveCount(1)
    await expect(listPanel.locator('.tc-empty'))
      .toHaveText(/当前没有待核对的招标：所有废标\/否决自查项均已人工核对（系统仅提示，不自动判定废标）/)

    // 5) 「已全清」→ 唯一招标在列（全清态属实）
    await filters.getByRole('button', { name: /^已全清（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: title })).toHaveCount(1)
    await expect(listPanel.locator('.tc-empty')).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: title }).locator('.tc-abol-badge'))
      .toHaveText('核 1/1')

    // 6) 回「全部」→ 招标仍在（视图辅助不隐藏任何数据）
    await filters.getByRole('button', { name: /^全部（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: title })).toHaveCount(1)
    await expect(listPanel.locator('.tc-empty')).toHaveCount(0)
  })
})
