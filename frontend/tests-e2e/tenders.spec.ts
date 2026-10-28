/**
 * Phase 14.2 P0 — 招标基本链路（TenderCenter /tenders）
 *
 * 干净库下验证真实空态 + 新建招标真实写库 + 列表回显 + 查看详情。
 * 真实 CRUD：POST /api/tenants/1/tenders（租户隔离，单租户自动推断）。
 *
 * 【空态前提如何保证 — Phase 14.4】本 spec 独享一个 backend + 独立临时 SQLite
 * （见 isolated.ts / backend-registry.ts），因此「空库空态」不依赖任何执行顺序或
 * 文件命名：无论 scoring/strategy/solution 是否已跑、无论字母序如何，本文件看到的
 * 永远是一个全新的库。
 *
 * 历史：本文件曾被迫改名为 `b-tenders.spec.ts`，靠「首字母早于所有写招标的 spec」
 * 来抢先执行（Phase 14.3 的 CI 失败即由此脆弱约定引起）。该命名 hack 已随
 * Phase 14.4 的 per-spec 隔离移除 —— 请勿再引入任何文件名/顺序约定。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, assertDeliveryTenantReady, establishAuthorizedMember,
  ADMIN, MEMBER,
} from './helpers'

const TENDER_TITLE = `E2E 测试招标 ${Date.now()}`

// 仅约束本文件内两个用例的顺序（先空态、后新建），与跨 spec 隔离无关：
// 跨 spec 隔离由 per-spec 独立 backend 保证。
test.describe.configure({ mode: 'serial' })

test.describe('招标基本链路', () => {
  test('空库时招标列表给出空态提示', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '招标作战中心').click()

    await expect(page.getByText('📄 招标作战中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建招标/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '招标名称' })).toBeVisible()
    // 干净库（每 worker 独立临时 SQLite）→ 空态
    await expect(page.getByText('暂无招标项目，点击右上角「新建招标」开始')).toBeVisible()
  })

  test('新建招标 → 真实写库并在列表回显，可展开详情', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '招标作战中心').click()

    await page.getByRole('button', { name: /新建招标/ }).click()
    await expect(page.getByText('新建招标项目')).toBeVisible()

    // 必填：招标项目名称
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(TENDER_TITLE)
    await page.getByRole('button', { name: '创建招标' }).click()

    // 列表回显
    await expect(page.getByText(TENDER_TITLE)).toBeVisible()

    // 展开详情（查看 → 章节/要求/文档面板出现）
    // 面板标题带计数（章节结构（0）/招标要求（0）/招标文档（0）），用精确前缀避免与副标题 strict 冲突
    await page.getByRole('button', { name: '查看' }).first().click()
    await expect(page.getByText(/章节结构（/)).toBeVisible()
    await expect(page.getByText(/招标要求（/)).toBeVisible()
    await expect(page.getByText(/招标文档（/)).toBeVisible()
  })

  test('废标/否决条款独立成红色自查区块，不混入普通招标要求表（Phase 58）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    const tenantId = await assertDeliveryTenantReady(page)
    await navItem(page, '招标作战中心').click()

    // 1) 真实 UI 建招标（前置依赖走真实链路，不直接构造最终态）
    const title = `E2E 废标自查 ${Date.now()}`
    await page.getByRole('button', { name: /新建招标/ }).click()
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
    await page.getByRole('button', { name: '创建招标' }).click()
    await expect(page.getByText(title)).toBeVisible()

    // 2) 经 API 取回招标 id（废标项只能由解析落库 / 服务端写入，UI 表单不开放该类别）
    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    expect(listResp.ok()).toBe(true)
    const tenders = (await listResp.json()) as { id: number; title: string }[]
    const tenderId = tenders.find((t) => t.title === title)!.id

    // 3) 种入：一条废标/否决自查项（解析自动填充血缘）+ 一条普通技术要求
    const abolResp = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
      headers: auth,
      data: { tenant_id: tenantId, name: '投标人须具备一级资质', category: 'disqualification', requirement_type: 'must', content: '不具备者投标将被否决', source_ref: '招标文件解析自动填充（废标/否决条款自查）' },
    })
    expect(abolResp.ok(), `种入废标项失败：${abolResp.status()}`).toBe(true)
    const normalResp = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
      headers: auth,
      data: { tenant_id: tenantId, name: '系统应支持双活部署', category: 'technical', requirement_type: 'must', content: '技术指标' },
    })
    expect(normalResp.ok()).toBe(true)

    // 4) 展开详情：必须点开「本用例刚建招标」所在行的查看（serial 同库下列表含历史招标，
    //    用 .first() 会误中其它招标）。废标项独立红色区块，普通要求表计数为 1（不含废标项）
    await page.locator('tbody tr').filter({ hasText: title }).getByRole('button', { name: '查看' }).click()
    await expect(page.getByText('⚠️ 废标/否决条款自查（1）')).toBeVisible()
    await expect(page.getByText('⚠️ 投标人须具备一级资质')).toBeVisible()
    await expect(page.getByText('强制条款').first()).toBeVisible()
    await expect(page.getByText(/仅用于自查提醒/)).toBeVisible()
    await expect(page.getByText(/不会自动判定废标或否决投标/)).toBeVisible()
    await expect(page.getByText('招标文件解析自动填充（废标/否决条款自查）')).toBeVisible()

    // 普通要求表只剩技术要求，废标条款名不得出现在通用表
    await expect(page.getByText('招标要求（1）')).toBeVisible()
    await expect(page.getByText('系统应支持双活部署')).toBeVisible()
    const normalPanel = page.locator('.panel', { hasText: '招标要求（1）' })
    await expect(normalPanel.getByText('投标人须具备一级资质')).toHaveCount(0)
  })

  test('废标自查项可人工核对：满足/不满足/未核持久化 + 进度与红色提醒（Phase 59）', async ({ page }) => {
    // PATCH 核对端点与生产废标项创建链（v11 doc-autofill）/评分写端点一致，要求
    // 身份桥 + tender.write。经真实治理链装配一个带桥 + tender.read/write 的
    // MEMBER 主体（对齐真实交付 biz-admin 拓扑），结束后 page 已以 MEMBER 登录。
    const tenantId = await establishAuthorizedMember(
      page, ['tender.read', 'tender.write'], 'p59check', MEMBER, 3)
    await navItem(page, '招标作战中心').click()

    // 真实 UI 建招标
    const title = `E2E 废标核对 ${Date.now()}`
    await page.getByRole('button', { name: /新建招标/ }).click()
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
    await page.getByRole('button', { name: '创建招标' }).click()
    await expect(page.getByText(title)).toBeVisible()

    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    const tenders = (await listResp.json()) as { id: number; title: string }[]
    const tenderId = tenders.find((t) => t.title === title)!.id

    // 种两条废标自查项 + 一条普通技术要求（普通要求不应出现核对控件）。
    // 注意：此处用同表 POST（成员即可）模拟 Phase 56 解析落库的废标行；
    // 真正被 Phase 59 新增 RBAC 保护的是下方的 PATCH 核对端点。
    for (const name of ['投标人须具备一级资质', '投标报价不得超过最高限价']) {
      const r = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
        headers: auth,
        data: { tenant_id: tenantId, name, category: 'disqualification', requirement_type: 'must', content: '', source_ref: '招标文件解析自动填充（废标/否决条款自查）' },
      })
      expect(r.ok()).toBe(true)
    }
    const techResp = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
      headers: auth,
      data: { tenant_id: tenantId, name: '系统应支持双活部署', category: 'technical', requirement_type: 'must', content: '技术指标' },
    })
    expect(techResp.ok()).toBe(true)

    // 展开本用例招标
    await page.locator('tbody tr').filter({ hasText: title }).getByRole('button', { name: '查看' }).click()
    const abolPanel = page.locator('.panel', { hasText: /废标\/否决条款自查（2）/ })
    await expect(abolPanel).toBeVisible()

    // 初始：未核 2、进度行与未决红色提醒出现；不满足风险提醒不出现。
    // 进度行用语义类 .tc-abol-progress 定位，分隔符（中点）用宽松匹配，避免码点差异。
    const progress = abolPanel.locator('.tc-abol-progress')
    await expect(progress).toHaveText(/未核\s*2/)
    await expect(abolPanel.getByText(/还有 2 条[\s\S]*尚未核对/)).toBeVisible()
    await expect(abolPanel.getByText(/核对为「不满足」/)).toHaveCount(0)

    // 行内人工核对：把第一条置为「满足」（在该条款所在 item 内点按钮）。
    // name 必须 exact：默认子串匹配下「满足」会同时命中「不满足」按钮。
    const item1 = abolPanel.locator('.tc-abol-item', { hasText: '投标人须具备一级资质' })
    await item1.getByRole('button', { name: '满足', exact: true }).click()
    // 持久化回显：状态 Tag「满足」+ 核对人/时间血缘；进度更新为 满足 1 / 未核 1
    await expect(item1.getByText('满足', { exact: true }).first()).toBeVisible()
    // 血缘用语义类 .tc-abol-who 定位：getByText(/核对：/) 会同时命中控件静态标签
    // 「人工核对：」（tc-abol-ctl-label），strict 模式下必错，禁用文本匹配。
    await expect(item1.locator('.tc-abol-who')).toBeVisible()
    await expect(progress).toHaveText(/满足\s*1[\s\S]{0,40}?不满足\s*0[\s\S]{0,40}?未核\s*1/)
    await expect(abolPanel.getByText(/还有 1 条[\s\S]*尚未核对/)).toBeVisible()

    // 第二条置为「不满足」→ 不满足风险红色提醒出现，未决提醒消失
    const item2 = abolPanel.locator('.tc-abol-item', { hasText: '投标报价不得超过最高限价' })
    await item2.getByRole('button', { name: '不满足', exact: true }).click()
    await expect(item2.getByText('不满足', { exact: true }).first()).toBeVisible()
    await expect(abolPanel.getByText(/有 1 条核对为「不满足」/)).toBeVisible()
    await expect(abolPanel.getByText(/系统仅提示，不自动判定废标/)).toBeVisible()
    await expect(abolPanel.getByText(/尚未核对/)).toHaveCount(0)

    // 刷新页面后状态仍持久化（真实写库，非纯前端态）
    await page.reload()
    await page.locator('tbody tr').filter({ hasText: title }).getByRole('button', { name: '查看' }).click()
    const abolPanel2 = page.locator('.panel', { hasText: /废标\/否决条款自查（2）/ })
    await expect(abolPanel2.locator('.tc-abol-progress')).toHaveText(/满足\s*1[\s\S]{0,40}?不满足\s*1[\s\S]{0,40}?未核\s*0/)
    await expect(abolPanel2.getByText(/有 1 条核对为「不满足」/)).toBeVisible()

    // 把第一条重置为「置为未核」→ 核对人/时间血缘清空、未决提醒重新出现
    const item1b = abolPanel2.locator('.tc-abol-item', { hasText: '投标人须具备一级资质' })
    await item1b.getByRole('button', { name: '置为未核' }).click()
    await expect(abolPanel2.locator('.tc-abol-progress')).toHaveText(/满足\s*0[\s\S]{0,40}?不满足\s*1[\s\S]{0,40}?未核\s*1/)
    await expect(abolPanel2.getByText(/还有 1 条[\s\S]*尚未核对/)).toBeVisible()
    // 置为未核后血缘 span（.tc-abol-who）应消失；同样禁用 /核对：/ 文本匹配（会命中静态标签）
    await expect(item1b.locator('.tc-abol-who')).toHaveCount(0)

    // 普通技术要求所在的通用招标要求表内不出现任何人工核对控件
    const normalPanel2 = page.locator('.panel', { hasText: '招标要求（1）' })
    await expect(normalPanel2.getByRole('button', { name: '满足', exact: true })).toHaveCount(0)
  })
})
