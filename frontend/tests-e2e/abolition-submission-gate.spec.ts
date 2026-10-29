/**
 * Phase 63 — 递交前人工把关：三态把关条 + prompt 前置提示 + 仅提示不阻断
 *
 * 独立 spec（Phase 14.4 per-spec 隔离 backend）：本文件独占一个全新库，
 * 状态完全可控——只建 1 个「+2 天截止」招标 + 2 条 disqualification 自查项，
 * 经人工 PATCH 核对走 risk → pending → clear 三态，验证：
 *
 *   1. 递交留痕面板顶部把关条三态（is-risk / is-pending / is-clear）+ 截止后缀；
 *   2. package / upload_receipt / final_submit 三类递交窗口内动作的 window.prompt
 *      前置提示；opening（已过递交窗口）零打扰；
 *   3. 仅提示不阻断：risk 态下应答 prompt 后最终递交照常登记成功；
 *   4. 零新端点：abolition 域请求集合 = { abolition-check-overview }（单一真相）。
 *
 * 治理红线：核对状态只能人工设置（PATCH 人工端点）；本投影零写、零迁移、
 * 绝不自动判定废标——提示文案必须带「系统仅提示，不自动判定废标，不阻断递交」。
 */
import { test, expect } from './isolated'
import {
  navItem, fillFormInput, establishAuthorizedMember, MEMBER,
} from './helpers'

test.describe('递交前人工把关提示（Phase 63）', () => {
  test('三态把关条 + 三类递交 prompt 前置提示 + 仅提示不阻断 + 零新端点', async ({ page }) => {
    // 权限：overview 只读（tender.read）+ 种入/核对写（tender.write）+
    // 递交留痕读写（logistics.read/write）+ 时间控制台链路（milestone/reminder.read）。
    const tenantId = await establishAuthorizedMember(
      page,
      ['tender.read', 'tender.write', 'logistics.read', 'logistics.write',
        'milestone.read', 'reminder.read'],
      'p63gate', MEMBER, 3)

    // 1) UI 建 1 个招标，经 FormModal「投标截止时间」填 +2 天真实截止
    //    （原文回显；期望值一律由 API 实读派生，不硬编码天数）。
    const dayStr = (offset: number): string => {
      const d = new Date()
      d.setDate(d.getDate() + offset)
      const p = (n: number) => String(n).padStart(2, '0')
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} 09:30`
    }
    const title = `E2E 递交把关 ${Date.now()}`
    const deadline = dayStr(2)
    await navItem(page, '招标作战中心').click()
    await page.getByRole('button', { name: /新建招标/ }).click()
    await expect(page.getByText('新建招标项目')).toBeVisible()
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
    await fillFormInput(page, '投标截止时间', deadline)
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

    // 2) 种 2 条自查项 + 人工核对（PATCH；状态只能人工设置，服务端派生核对人/时间）：
    //    a1 不满足 + a2 未核 → risk 态（不满足优先于未核）。
    const seedDisq = async (name: string): Promise<number> => {
      const r = await page.request.post(`/api/tenders/${tenderId}/requirements`, {
        headers: auth,
        data: {
          tenant_id: tenantId, name, category: 'disqualification',
          requirement_type: 'must', content: '',
          source_ref: '招标文件解析自动填充（废标/否决条款自查）',
        },
      })
      expect(r.ok(), `种入废标项失败：${r.status()}`).toBe(true)
      return ((await r.json()) as { id: number }).id
    }
    const check = async (requirementId: number, status: string) => {
      const r = await page.request.patch(
        `/api/tenders/${tenderId}/requirements/${requirementId}/check`,
        { headers: auth, data: { tenant_id: tenantId, check_status: status } })
      expect(r.ok(), `核对失败：${r.status()} ${await r.text()}`).toBe(true)
    }
    const a1 = await seedDisq('投标人须具备一级资质')
    const a2 = await seedDisq('投标报价不得超过最高限价')
    await check(a1, 'unsatisfied')

    // 3) 服务端契约实读：additive 字段 + 临期窗口全部由实读派生（单一真相）。
    const readSummary = async (): Promise<{
      total: number; unsatisfied: number; unchecked: number
      days_left: number | null; pressure: string
    }> => {
      const r = await page.request.get(
        `/api/tenants/${tenantId}/tenders/abolition-check-overview`, { headers: auth })
      expect(r.ok(), `读取核对汇总失败：${r.status()} ${await r.text()}`).toBe(true)
      const body = (await r.json()) as {
        tenders: {
          tender_id: number; total: number; unsatisfied: number; unchecked: number
          days_left: number | null; pressure: string
        }[]
      }
      const found = body.tenders.find((x) => x.tender_id === tenderId)!
      return found
    }
    const s0 = await readSummary()
    expect(s0.total).toBe(2)
    expect(s0.unsatisfied).toBe(1)
    expect(s0.unchecked).toBe(1)
    expect(s0.days_left as number).toBeGreaterThan(0)
    expect(s0.days_left as number).toBeLessThanOrEqual(3)   // +2 天（午夜边界最多 +1 仍闭合）
    expect(s0.pressure).toBe('critical')                    // ≤3 天临界档（后端单一真相）

    // 零新端点：abolition 域请求集合只能是既有 overview（单一真相，零 additive 端点）。
    const abolApi: string[] = []
    page.on('request', (req) => {
      const u = req.url()
      if (u.includes('/api/') && /abolition/i.test(u)) abolApi.push(u)
    })

    // 4) 进入项目时间控制台并显式选中该招标（不依赖列表首项自动选中）。
    const openTimeline = async () => {
      await navItem(page, '项目时间控制台').click()
      const sel = page.locator('#tl-tender')
      await expect(sel).toBeVisible()
      await sel.locator(`option[value="${tenderId}"]`).waitFor({ state: 'attached' })
      await sel.selectOption(String(tenderId))
      return page.locator('.panel', { hasText: '递交留痕（封装 / 上传回执 / 最终递交 / 开标）' })
    }
    const logisticsPanel = await openTimeline()
    const gate = logisticsPanel.locator('.lg-abol-gate')

    // 5) risk 态把关条：组合类 + 主文案（含红线声明）+ 截止后缀（临期 ≤7 天）。
    await expect(gate).toBeVisible()
    await expect(gate).toHaveClass(/lg-abol-gate/)
    await expect(gate).toHaveClass(/is-risk/)
    await expect(gate).toContainText('⛔ 递交前人工把关')
    await expect(gate).toContainText('本招标废标/否决自查共 2 条，其中 1 条核对为「不满足」')
    await expect(gate).toContainText('存在废标/否决风险')
    await expect(gate).toContainText('系统仅提示，不自动判定废标，不阻断递交')
    await expect(gate.locator('.lg-abol-gate-dl'))
      .toHaveText(`（⏰ 距投标截止还有 ${s0.days_left as number} 天）`)

    // 6) prompt 前置提示：三类递交窗口内动作带提示；opening 已过递交窗口 → 零打扰。
    //    真实 window.prompt（type=prompt），逐次 once 注册、捕获消息后 dismiss。
    const promptFor = async (buttonName: string): Promise<{ type: string; message: string }> => {
      const captured: { type: string; message: string }[] = []
      page.once('dialog', (d) => {
        captured.push({ type: d.type(), message: d.message() })
        void d.dismiss()
      })
      await page.getByRole('button', { name: buttonName }).click()
      await expect.poll(() => captured.length, { timeout: 10000 }).toBe(1)
      return captured[0]!
    }

    const submitPrompt = await promptFor('登记最终递交')
    expect(submitPrompt.type).toBe('prompt')
    expect(submitPrompt.message).toContain('⛔ 递交前人工把关')
    expect(submitPrompt.message).toContain('请确认已知悉并处置后再递交')
    expect(submitPrompt.message).toContain(`；⏰ 距投标截止还有 ${s0.days_left as number} 天`)
    expect(submitPrompt.message).toContain('（系统仅提示，不自动判定废标，不阻断递交）')
    expect(submitPrompt.message).toContain('最终递交：填写回执编号（现场递交可填“现场”）')

    const pkgPrompt = await promptFor('登记封装')
    expect(pkgPrompt.type).toBe('prompt')
    expect(pkgPrompt.message).toContain('⛔ 递交前人工把关')
    expect(pkgPrompt.message).toContain('封装：填写承运方或经办人（留痕证据）')

    const upPrompt = await promptFor('登记上传回执')
    expect(upPrompt.type).toBe('prompt')
    expect(upPrompt.message).toContain('⛔ 递交前人工把关')
    expect(upPrompt.message).toContain('电子上传：填写回执编号')

    const openingPrompt = await promptFor('登记开标')
    expect(openingPrompt.type).toBe('prompt')
    // 开标已过递交窗口：只有基础文案，零把关提示
    expect(openingPrompt.message).toBe('开标：填写开标地点')

    // 7) 仅提示不阻断：risk 态下应答 prompt（填回执编号）→ 最终递交照常登记成功。
    page.once('dialog', (d) => { void d.accept('E2E-RCPT-63') })
    await page.getByRole('button', { name: '登记最终递交' }).click()
    const submitRow = logisticsPanel.locator('.tl-table tbody tr', { hasText: '最终递交' })
    await expect(submitRow).toHaveCount(1)
    await expect(submitRow).toContainText('E2E-RCPT-63')
    await expect(submitRow).toContainText('待确认')
    // 登记不改变核对态：把关条仍为 risk（投影只读，写递交留痕不回写核对状态）。
    await expect(gate).toHaveClass(/is-risk/)

    // 8) pending 态：a1 改「满足」→ 还有 1 条未核 → is-pending + 待办文案 + 提示照旧。
    await check(a1, 'satisfied')
    await page.reload()
    const panel2 = await openTimeline()
    const gate2 = panel2.locator('.lg-abol-gate')
    const s1 = await readSummary()
    await expect(gate2).toHaveClass(/is-pending/)
    await expect(gate2).toContainText('⚠️ 递交前人工把关')
    await expect(gate2).toContainText('本招标废标/否决自查共 2 条，还有 1 条尚未核对')
    await expect(gate2).toContainText('请在递交前逐条人工核对')
    await expect(gate2).toContainText('系统仅提示，不自动判定废标，不阻断递交')
    await expect(gate2.locator('.lg-abol-gate-dl'))
      .toHaveText(`（⏰ 距投标截止还有 ${s1.days_left as number} 天）`)
    const pendingPrompt = await promptFor('登记上传回执')
    expect(pendingPrompt.message).toContain('⚠️ 递交前人工把关')
    expect(pendingPrompt.message).toContain('还有 1 条尚未核对')
    expect(pendingPrompt.message).toContain(`；⏰ 距投标截止还有 ${s1.days_left as number} 天`)
    expect(pendingPrompt.message).toContain('（系统仅提示，不自动判定废标，不阻断递交）')
    expect(pendingPrompt.message).toContain('电子上传：填写回执编号')

    // 9) clear 态：a2 也「满足」→ 全清 → is-clear 正向确认；prompt 零打扰（不加提示）。
    await check(a2, 'satisfied')
    await page.reload()
    const panel3 = await openTimeline()
    const gate3 = panel3.locator('.lg-abol-gate')
    await expect(gate3).toHaveClass(/is-clear/)
    await expect(gate3).toContainText('✅ 递交前人工把关')
    await expect(gate3).toContainText('本招标 2 条废标/否决自查项均已人工核对且满足')
    await expect(gate3).toContainText('系统仅作提示，不自动判定废标，不阻断递交')
    const clearSubmitPrompt = await promptFor('登记最终递交')
    expect(clearSubmitPrompt.message)
      .toBe('最终递交：填写回执编号（现场递交可填“现场”）')
    const clearOpeningPrompt = await promptFor('登记开标')
    expect(clearOpeningPrompt.message).toBe('开标：填写开标地点')

    // 10) 零新端点收口：abolition 域请求全部指向既有 overview（单一真相）。
    const overviewCalls = abolApi.filter((u) => u.includes('abolition-check-overview'))
    expect(
      abolApi.length,
      `abolition 域只应调用既有 abolition-check-overview，实际：${JSON.stringify(abolApi)}`,
    ).toBe(overviewCalls.length)
    expect(overviewCalls.length, '至少一次 overview 实读（把关数据来源）').toBeGreaterThan(0)
  })
})
