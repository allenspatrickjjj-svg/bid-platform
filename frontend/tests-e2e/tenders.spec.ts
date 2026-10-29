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
  createTenderViaUI,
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

  test('列表级废标自查核对汇总：徽标三态 + 汇总提示条 + 点击徽标展开（Phase 60）', async ({ page }) => {
    // 汇总端点 GET .../tenders/abolition-check-overview 与 PATCH 核对端点同权：
    // 身份桥 + tender.read（种入/核对写操作为 tender.write）。同一 spec 隔离
    // backend 内复用 Phase 59 已装配的成员身份（establishAuthorizedMember 幂等，
    // 见 helpers.ts），结束 page 已以该 MEMBER 登录。
    const tenantId = await establishAuthorizedMember(
      page, ['tender.read', 'tender.write'], 'p60ovw', MEMBER, 3)
    await navItem(page, '招标作战中心').click()

    // 1) UI 建 4 个招标，分别喂出徽标三态 + 无自查项回落：
    //    T1 风险（1 条不满足）、T2 未决（2 条：1 满足 1 未核）、
    //    T3 全清（1 条满足）、T4 无自查项（无徽标、不进汇总）。
    const ts = Date.now()
    const t1 = `E2E 汇总风险 ${ts}`
    const t2 = `E2E 汇总未决 ${ts}`
    const t3 = `E2E 汇总全清 ${ts}`
    const t4 = `E2E 汇总无项 ${ts}`
    await createTenderViaUI(page, t1)
    await createTenderViaUI(page, t2)
    await createTenderViaUI(page, t3)
    await createTenderViaUI(page, t4)

    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    expect(listResp.ok()).toBe(true)
    const tenders = (await listResp.json()) as { id: number; title: string }[]
    const id1 = tenders.find((x) => x.title === t1)!.id
    const id2 = tenders.find((x) => x.title === t2)!.id
    const id3 = tenders.find((x) => x.title === t3)!.id
    const id4 = tenders.find((x) => x.title === t4)!.id

    // 2) 种废标/否决自查项（模拟 Phase 56 解析落库血缘）+ 人工核对（PATCH；
    //    状态只能人工设置，核对人/时间由服务端派生，前端不传）。
    const seedDisq = async (tenderId: number, name: string): Promise<number> => {
      const r = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
        headers: auth,
        data: { tenant_id: tenantId, name, category: 'disqualification', requirement_type: 'must', content: '', source_ref: '招标文件解析自动填充（废标/否决条款自查）' },
      })
      expect(r.ok(), `种入废标项失败：${r.status()}`).toBe(true)
      return ((await r.json()) as { id: number }).id
    }
    const check = async (tenderId: number, requirementId: number, status: string) => {
      const r = await page.request.patch(
        `/api/tenders/${tenderId}/requirements/${requirementId}/check`,
        { headers: auth, data: { tenant_id: tenantId, check_status: status } })
      expect(r.ok(), `核对失败：${r.status()} ${await r.text()}`).toBe(true)
    }
    const a1 = await seedDisq(id1, '投标人须具备一级资质')
    await check(id1, a1, 'unsatisfied')                     // T1：不满足 1
    const b1 = await seedDisq(id2, '投标报价不得超过最高限价')
    await check(id2, b1, 'satisfied')                       // T2：满足 1
    await seedDisq(id2, '投标保证金须从基本户转出')           // T2：未核 1
    const c1 = await seedDisq(id3, '投标文件须法定代表人或授权代表签字')
    await check(id3, c1, 'satisfied')                       // T3：全清

    // 3) 服务端契约实读：逐招标三态计数、最近核对时间、无自查项不进汇总、
    //    totals 与逐招标算术一致（含本 spec 前序用例的招标）。
    const ovResp = await page.request.get(
      `/api/tenants/${tenantId}/tenders/abolition-check-overview`, { headers: auth })
    expect(ovResp.ok(), `读取核对汇总失败：${ovResp.status()} ${await ovResp.text()}`).toBe(true)
    const ov = (await ovResp.json()) as {
      tenders: { tender_id: number; total: number; satisfied: number; unsatisfied: number; unchecked: number; last_checked_at: string | null }[]
      totals: { tenders: number; total: number; satisfied: number; unsatisfied: number; unchecked: number }
    }
    const s1 = ov.tenders.find((x) => x.tender_id === id1)!
    expect(s1).toMatchObject({ total: 1, satisfied: 0, unsatisfied: 1, unchecked: 0 })
    expect(s1.last_checked_at).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
    const s2 = ov.tenders.find((x) => x.tender_id === id2)!
    expect(s2).toMatchObject({ total: 2, satisfied: 1, unsatisfied: 0, unchecked: 1 })
    expect(s2.last_checked_at).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
    const s3 = ov.tenders.find((x) => x.tender_id === id3)!
    expect(s3).toMatchObject({ total: 1, satisfied: 1, unsatisfied: 0, unchecked: 0 })
    // 无自查项的招标不出现（零项 ≠ 已清，不制造虚假安全感）
    expect(ov.tenders.some((x) => x.tender_id === id4)).toBe(false)
    expect(ov.totals.total).toBe(ov.tenders.reduce((s, x) => s + x.total, 0))
    expect(ov.totals.satisfied).toBe(ov.tenders.reduce((s, x) => s + x.satisfied, 0))
    expect(ov.totals.unsatisfied).toBe(ov.tenders.reduce((s, x) => s + x.unsatisfied, 0))
    expect(ov.totals.unchecked).toBe(ov.tenders.reduce((s, x) => s + x.unchecked, 0))

    // 4) 刷新页面（路由保持 /tenders）→ 列表级汇总随页面加载重新拉取后断言 UI。
    await page.reload()
    await navItem(page, '招标作战中心').click()

    // 徽标三态：不满足（红）> 未核（琥珀）> 全清（绿）；文案 = 核 满足/总数；
    // title 含四态计数 + 最近核对 + 红线声明。
    const row1 = page.locator('tbody tr').filter({ hasText: t1 })
    const badge1 = row1.locator('.tc-abol-badge')
    await expect(badge1).toHaveText('核 0/1')
    await expect(badge1).toHaveClass(/is-risk/)
    await expect(badge1).toHaveAttribute('title', /共 1 条：满足 0/)
    await expect(badge1).toHaveAttribute('title', /不满足 1/)
    await expect(badge1).toHaveAttribute('title', /未核 0；最近核对 \d{4}-\d{2}-\d{2} \d{2}:\d{2}/)
    await expect(badge1).toHaveAttribute('title', /系统仅提示，不自动判定废标/)

    const row2 = page.locator('tbody tr').filter({ hasText: t2 })
    const badge2 = row2.locator('.tc-abol-badge')
    await expect(badge2).toHaveText('核 1/2')
    await expect(badge2).toHaveClass(/is-pending/)
    await expect(badge2).toHaveAttribute('title', /共 2 条：满足 1/)
    await expect(badge2).toHaveAttribute('title', /未核 1/)

    const row3 = page.locator('tbody tr').filter({ hasText: t3 })
    const badge3 = row3.locator('.tc-abol-badge')
    await expect(badge3).toHaveText('核 1/1')
    await expect(badge3).toHaveClass(/is-clear/)
    await expect(badge3).toHaveAttribute('title', /共 1 条：满足 1/)

    // 无自查项的招标：徽标列回落「—」，且不出现在汇总端点中
    const row4 = page.locator('tbody tr').filter({ hasText: t4 })
    await expect(row4.locator('.tc-abol-badge')).toHaveCount(0)
    await expect(row4.locator('td').nth(7)).toHaveText('—')

    // 汇总提示条：与 API 实读的 totals 同口径（严重度 不满足 > 未核 > 全清），
    // 并重申「系统仅提示，不自动判定废标」。
    const tt = ov.totals
    const expectCls = tt.unsatisfied > 0 ? 'is-risk' : (tt.unchecked > 0 ? 'is-pending' : 'is-clear')
    const summary = page.locator('.tc-abol-summary')
    await expect(summary).toBeVisible()
    await expect(summary).toHaveClass(new RegExp(expectCls))
    await expect(summary).toHaveText(new RegExp(`废标/否决自查共 ${tt.total} 条`))
    if (tt.unsatisfied > 0) {
      await expect(summary).toHaveText(new RegExp(`其中 ${tt.unsatisfied} 条核对为「不满足」`))
    } else if (tt.unchecked > 0) {
      await expect(summary).toHaveText(new RegExp(`还有 ${tt.unchecked} 条尚未核对`))
    }
    await expect(summary).toHaveText(/系统仅提示，不自动判定废标/)

    // 5) 点击徽标 = 展开该招标详情（与「查看」同链路）：明细红色区块与
    //    不满足风险提醒在位，进度行与徽标口径一致。
    await badge1.click()
    const abolPanel = page.locator('.panel', { hasText: /废标\/否决条款自查（1）/ })
    await expect(abolPanel).toBeVisible()
    await expect(abolPanel.locator('.tc-abol-progress'))
      .toHaveText(/满足\s*0[\s\S]{0,40}?不满足\s*1[\s\S]{0,40}?未核\s*0/)
    await expect(abolPanel.getByText(/有 1 条核对为「不满足」/)).toBeVisible()
    await expect(abolPanel.getByText(/系统仅提示，不自动判定废标/)).toBeVisible()
  })

  test('列表按核对状态筛选 + 风险优先排序（Phase 61）', async ({ page }) => {
    // 筛选/排序是 Phase 60 汇总数据上的只读视图辅助（零新端点、零迁移）：
    // 权限同汇总端点（tender.read；种入/核对写为 tender.write）。同一 spec 隔离
    // backend 内复用已装配成员身份（establishAuthorizedMember 幂等）。
    const tenantId = await establishAuthorizedMember(
      page, ['tender.read', 'tender.write'], 'p61flt', MEMBER, 3)
    await navItem(page, '招标作战中心').click()

    // 1) UI 建 4 个招标，分别喂出：风险（不满足）/ 待核（未核）/ 全清 / 无自查项。
    //    注意：本 spec 前序用例（Phase 59/60）已在同库种入四种状态的招标，
    //    故断言一律用「本用例四个标题的相对关系 + API 实读的期望计数」，
    //    绝不硬编码行号或全量计数。
    const ts = Date.now()
    const g1 = `E2E 筛选风险 ${ts}`
    const g2 = `E2E 筛选待核 ${ts}`
    const g3 = `E2E 筛选全清 ${ts}`
    const g4 = `E2E 筛选无项 ${ts}`
    await createTenderViaUI(page, g1)
    await createTenderViaUI(page, g2)
    await createTenderViaUI(page, g3)
    await createTenderViaUI(page, g4)

    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }
    const listResp = await page.request.get(`/api/tenants/${tenantId}/tenders`, { headers: auth })
    expect(listResp.ok()).toBe(true)
    const allTenders = (await listResp.json()) as { id: number; title: string }[]
    const id1 = allTenders.find((x) => x.title === g1)!.id
    const id2 = allTenders.find((x) => x.title === g2)!.id
    const id3 = allTenders.find((x) => x.title === g3)!.id

    // 2) 种自查项 + 人工核对（PATCH；状态只能人工设置，服务端派生核对人/时间）
    const seedDisq = async (tenderId: number, name: string): Promise<number> => {
      const r = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
        headers: auth,
        data: { tenant_id: tenantId, name, category: 'disqualification', requirement_type: 'must', content: '', source_ref: '招标文件解析自动填充（废标/否决条款自查）' },
      })
      expect(r.ok(), `种入废标项失败：${r.status()}`).toBe(true)
      return ((await r.json()) as { id: number }).id
    }
    const check = async (tenderId: number, requirementId: number, status: string) => {
      const r = await page.request.patch(
        `/api/tenders/${tenderId}/requirements/${requirementId}/check`,
        { headers: auth, data: { tenant_id: tenantId, check_status: status } })
      expect(r.ok(), `核对失败：${r.status()} ${await r.text()}`).toBe(true)
    }
    const a1 = await seedDisq(id1, '投标人须具备一级资质')
    await check(id1, a1, 'unsatisfied')                     // g1：不满足 1 → 风险
    await seedDisq(id2, '投标报价不得超过最高限价')           // g2：未核 1 → 待核
    const c1 = await seedDisq(id3, '投标文件须法定代表人或授权代表签字')
    await check(id3, c1, 'satisfied')                       // g3：全清
    // g4 不种自查项 → 无汇总条目 → severity='none'，仅出现在「全部」

    // 3) 期望计数全部由 API 实读派生（含本 spec 前序用例的招标，不硬编码）
    const ovResp = await page.request.get(
      `/api/tenants/${tenantId}/tenders/abolition-check-overview`, { headers: auth })
    expect(ovResp.ok(), `读取核对汇总失败：${ovResp.status()} ${await ovResp.text()}`).toBe(true)
    const ov = (await ovResp.json()) as {
      tenders: { tender_id: number; unsatisfied: number; unchecked: number }[]
    }
    const expAll = allTenders.length
    const expUnsat = ov.tenders.filter((x) => x.unsatisfied > 0).length
    const expUnchk = ov.tenders.filter((x) => x.unsatisfied === 0 && x.unchecked > 0).length
    const expClear = ov.tenders.filter((x) => x.unsatisfied === 0 && x.unchecked === 0).length
    expect(expUnsat, '本 spec 前序用例已保证至少一个风险招标').toBeGreaterThan(0)
    expect(expUnchk, '本 spec 前序用例已保证至少一个待核招标').toBeGreaterThan(0)
    expect(expClear, '本 spec 前序用例已保证至少一个全清招标').toBeGreaterThan(0)

    // 4) 刷新 → 列表
    await page.reload()
    await navItem(page, '招标作战中心').click()

    const listPanel = page.locator('.panel', { hasText: '招标项目列表' })
    const filters = listPanel.locator('.tc-abol-filters')
    await expect(filters).toBeVisible()
    await expect(filters).toHaveAttribute('aria-label', '按废标自查核对状态筛选')
    // 四档计数与 API 实读同口径（全部=列表全量；其余=汇总条目按严重度分档）
    await expect(filters.getByRole('button', { name: `全部（${expAll}）` })).toBeVisible()
    await expect(filters.getByRole('button', { name: `有不满足项（${expUnsat}）` })).toBeVisible()
    await expect(filters.getByRole('button', { name: `有待核对（${expUnchk}）` })).toBeVisible()
    await expect(filters.getByRole('button', { name: `已全清（${expClear}）` })).toBeVisible()
    // 默认激活「全部」
    await expect(filters.getByRole('button', { name: /^全部（/ }))
      .toHaveAttribute('aria-pressed', 'true')

    // 5) 默认「全部」：风险优先排序——本用例四标的相对次序
    //    风险 > 待核 > 全清 > 无自查项（汇总缺失不参与任何核对态，排最后）。
    const rowOrder = async (): Promise<string[]> =>
      listPanel.locator('tbody tr').evaluateAll((rows) => rows.map((r) => r.textContent || ''))
    const texts = await rowOrder()
    const idx = (title: string) => texts.findIndex((t) => t.includes(title))
    expect(idx(g1), '风险招标应在列表中').toBeGreaterThanOrEqual(0)
    expect(idx(g1)).toBeLessThan(idx(g2))
    expect(idx(g2)).toBeLessThan(idx(g3))
    expect(idx(g3)).toBeLessThan(idx(g4))

    // 6) 点击筛选 = 纯前端态切换，不得发起任何 /api/ 请求（零新端点的契约证据）
    let apiCalls = 0
    page.on('request', (req) => { if (req.url().includes('/api/')) apiCalls++ })

    // 「有不满足项」→ 本用例只剩风险招标；其余三标被筛掉（前序用例的招标不影响本断言）
    await filters.getByRole('button', { name: /^有不满足项（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: g1 })).toHaveCount(1)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g2 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g3 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g4 })).toHaveCount(0)
    await expect(filters.getByRole('button', { name: /^有不满足项（/ }))
      .toHaveAttribute('aria-pressed', 'true')
    await expect(filters.getByRole('button', { name: /^全部（/ }))
      .toHaveAttribute('aria-pressed', 'false')

    // 「有待核对」→ 只剩待核招标（风险招标的未核数为 0，不在本档）
    await filters.getByRole('button', { name: /^有待核对（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: g2 })).toHaveCount(1)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g1 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g3 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g4 })).toHaveCount(0)

    // 「已全清」→ 只剩全清招标
    await filters.getByRole('button', { name: /^已全清（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: g3 })).toHaveCount(1)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g1 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g2 })).toHaveCount(0)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g4 })).toHaveCount(0)

    // 回「全部」→ 四标全部回归（无自查项只出现在「全部」：视图辅助不隐藏任何招标）
    await filters.getByRole('button', { name: /^全部（/ }).click()
    await expect(listPanel.locator('tbody tr').filter({ hasText: g4 })).toHaveCount(1)
    await expect(listPanel.locator('tbody tr').filter({ hasText: g1 })).toHaveCount(1)
    expect(apiCalls, '筛选点击不得触发任何 API 请求（纯前端态切换）').toBe(0)

    // 7) 筛选不破坏 Phase 60 徽标/汇总条（同一数据源，口径一致）
    await expect(page.locator('.tc-abol-summary')).toBeVisible()
    const row1 = listPanel.locator('tbody tr').filter({ hasText: g1 })
    await expect(row1.locator('.tc-abol-badge')).toHaveClass(/is-risk/)
  })
})
