/**
 * Phase 64 — 商务条款中心：招标下拉契约修复 + 真实商务条款写入闭环
 *
 * 缺陷族背景（E2E 实测复现的口径来源）：
 *   后端 GET /api/canonical/tenders 契约为 { tenant_id, count, items }，
 *   CommercialCenter 曾按不存在的 data.tenders 解析 → undefined || [] →
 *   招标下拉恒空（「（无可用招标）」+ EmptyBlock），商务条款功能不可达。
 *   Phase 63 在 TimelineWorkspace 修复并实测复现；Phase 64 全仓盘点修复
 *   Commercial / Inquiry / Sourcing 三页同形态缺陷。
 *
 * 独立 spec（Phase 14.4 per-spec 隔离 backend）：
 *   1. UI 真实建 1 个招标（TenderCenter FormModal，非 inject）；
 *   2. /commercial 下拉按 {items} 契约真实填充并默认选中该招标
 *      （option[value=tenderId] 存在即反证恒空缺陷已修复）；
 *   3. 新建商务条款（DRAFT）→ UI 回显 + 服务端实读（单一真相）；
 *   4. 提交（SUBMITTED）→ 批准（真实 window.prompt 人工操作者）→
 *      锁定态（APPROVED 内容不可变）。
 *
 * 权限：tender.read/write（建招标）+ commercial.read/write（条款读写）。
 */
import { test, expect } from './isolated'
import {
  navItem, establishAuthorizedMember, MEMBER,
} from './helpers'

test.describe('商务条款中心招标下拉与写入闭环（Phase 64）', () => {
  test('下拉按 {items} 契约真实填充 + 默认选中 + 条款 DRAFT→SUBMITTED→APPROVED 全链路', async ({ page }) => {
    // 权限：建招标（tender.read/write）+ 商务条款读写（commercial.read/write）。
    const tenantId = await establishAuthorizedMember(
      page,
      ['tender.read', 'tender.write', 'commercial.read', 'commercial.write'],
      'p64cc', MEMBER, 3)

    // 1) UI 建 1 个真实招标（TenderCenter FormModal；canonical 投影直接读 Tender 表）。
    const title = `E2E 商务条款 ${Date.now()}`
    // 侧边栏按钮 accessible name 含 emoji 前缀（如「📄 招标作战中心」）→ 非 exact 匹配；
    // 该子串在侧边栏唯一（无 strict mode violation）。
    await navItem(page, '招标作战中心').click()
    await page.getByRole('button', { name: /新建招标/ }).click()
    await expect(page.getByText('新建招标项目')).toBeVisible()
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
    await page.getByRole('button', { name: '创建招标' }).click()
    await expect(page.getByText(title)).toBeVisible()

    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
      'X-Tenant-ID': String(tenantId),
    }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    expect(listResp.ok()).toBe(true)
    const allTenders = (await listResp.json()) as { id: number; title: string }[]
    const tenderId = allTenders.find((x) => x.title === title)!.id

    // 服务端契约实读：/api/canonical/tenders 必须含该招标（{tenant_id,count,items}）。
    const canonResp = await page.request.get(`/api/canonical/tenders`, { headers: auth })
    expect(canonResp.ok()).toBe(true)
    const canonBody = (await canonResp.json()) as {
      tenant_id: number; count: number; items: { tender_id: number; title?: string }[]
    }
    expect(canonBody.tenant_id).toBe(tenantId)
    expect(canonBody.items.some((x) => x.tender_id === tenderId)).toBe(true)

    // 2) 打开商务条款中心：下拉按 {items} 契约真实填充并默认选中该招标。
    await navItem(page, '商务条款中心').click()
    const sel = page.locator('.panel', { hasText: '选择招标' }).locator('select.cc-input')
    await expect(sel).toBeVisible()
    // 反证：Phase 38/64 缺陷族复萌时下拉恒空（仅「（无可用招标）」占位 option）。
    await sel.locator(`option[value="${tenderId}"]`).waitFor({ state: 'attached' })
    await expect(sel).toHaveValue(String(tenderId))
    await expect(page.getByText('当前租户下暂无 canonical 招标')).toHaveCount(0)
    // 该租户仅此一个招标（per-spec 隔离库）→ 默认选中即首项。
    await expect(sel.locator('option')).toHaveCount(1)

    // 3) 新建商务条款（404 → 新建态）：填名称/付款条件 → 创建并保存（草稿）。
    const nameVal = `标准商务条款包-${tenderId}`
    const paymentVal = '合同签订后预付30%，验收后付60%，质保金10%'
    await page.getByPlaceholder('如：标准商务条款包').fill(nameVal)
    await page.getByPlaceholder('如：合同签订后预付30%，验收后付60%，质保金10%').fill(paymentVal)
    await page.getByRole('button', { name: '创建并保存（草稿）' }).click()

    // UI 回显：商务条款面板 + 草稿 Tag + 表单回填。
    // 定位口径：Panel 标题 span.t 精确「商务条款」（hasText 全文本过滤会误中
    // 「选择招标」面板——其 option 文案含招标标题「E2E 商务条款 …」）。
    const termPanel = page.locator('.panel', {
      has: page.locator('.panel-h > .t', { hasText: /^商务条款$/ }),
    })
    await expect(termPanel).toBeVisible()
    await expect(termPanel).toContainText('草稿')
    await expect(page.getByPlaceholder('如：标准商务条款包')).toHaveValue(nameVal)
    await expect(page.getByPlaceholder('如：合同签订后预付30%，验收后付60%，质保金10%'))
      .toHaveValue(paymentVal)

    // 服务端实读（单一真相）：DRAFT + 字段落库。
    const readTerm = async (): Promise<{ id: number; status: string; payment: string }> => {
      const r = await page.request.get(
        `/api/commercial/terms?tenant_id=${tenantId}&tender_id=${tenderId}`, { headers: auth })
      expect(r.ok(), `读取商务条款失败：${r.status()} ${await r.text()}`).toBe(true)
      return (await r.json()) as { id: number; status: string; payment: string }
    }
    const draft = await readTerm()
    expect(draft.status).toBe('DRAFT')
    expect(draft.payment).toBe(paymentVal)

    // 4) 提交 → SUBMITTED（按钮态 + Tag + 服务端）。
    await page.getByRole('button', { name: '提交', exact: true }).click()
    await expect(termPanel).toContainText('已提交')
    const submitted = await readTerm()
    expect(submitted.status).toBe('SUBMITTED')

    // 5) 批准：真实 window.prompt 人工输入操作者（AI 不得自动批准）→ APPROVED 锁定。
    page.once('dialog', (d) => { void d.accept('E2E审批人') })
    await page.getByRole('button', { name: '批准（人工确认）' }).click()
    await expect(termPanel).toContainText('已批准')
    await expect(termPanel).toContainText('批准并锁定')
    const approved = await readTerm()
    expect(approved.status).toBe('APPROVED')

    // 锁定态：表单控件全部 disabled（APPROVED 后内容不可变，409 由服务端兜底）。
    await expect(page.getByPlaceholder('如：标准商务条款包')).toBeDisabled()
    await expect(page.getByPlaceholder('如：合同签订后预付30%，验收后付60%，质保金10%')).toBeDisabled()
    await expect(page.getByRole('button', { name: '保存（草稿）' })).toBeDisabled()
  })
})
