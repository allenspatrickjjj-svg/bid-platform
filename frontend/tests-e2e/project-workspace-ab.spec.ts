/**
 * M1B / UNIFIED_PROJECT_PLATFORM_01 — 浏览器 A/B 项目切换 19 项验收（移植自
 * `.tmp/m1b-browser/ab.js` 的 19 条 `rec(...)`，在隔离 E2E backend 上用真实
 * API 造数，不依赖任何预先种入的项目 13/14）。
 *
 * 原脚本口径：断言只认「真实 DOM 文本 / 真实 URL / 真实 XHR 响应体」，不用恒真
 * 表达式；A/B 两个项目的编号、分析条目、评分卡、方案互不串号。
 *
 * 隔离说明（与原始脚本的必要差异，均为隔离环境约束，非弱化断言）：
 * - 原脚本连 127.0.0.1:18095 dev 库、硬编码项目 13/14；这里每个 spec 独享
 *   临时 SQLite + 真实 Alembic，通过真实治理序列（establishAuthorizedMember）
 *   取得带权限的成员令牌，再用真实 API 创建 A/B 两项目及其招标/评分卡/分析条目/方案。
 * - 19 条检查保持原编号与语义；数据名/项目号改为本次运行实时生成。
 */
import { test, expect } from './isolated'
import { establishAuthorizedMember, MEMBER } from './helpers'

const STAMP = Date.now()
const CODE_A = `M1B-A-${STAMP}`
const CODE_B = `M1B-B-${STAMP}`
const NAME_A = `M1B-A 项目 ${STAMP}`
const NAME_B = `M1B-B 项目 ${STAMP}`
const ANALYSIS_A = `M1B_ANALYSIS_PROJECT_A_${STAMP}`
const ANALYSIS_B = `M1B_ANALYSIS_PROJECT_B_${STAMP}`
const SOLUTION_B = `M1B-B 方案 ${STAMP}`

type Check = { no: string; name: string; ok: boolean; detail: string }

test.describe('M1B 浏览器 A/B 项目切换 19 项验收', () => {
  test('A/B 项目切换闭环（19 项检查）', async ({ page }) => {
    const results: Check[] = []
    function rec(no: string, name: string, ok: boolean, detail = ''): void {
      results.push({ no, name, ok: !!ok, detail })
      // 逐项打印 PASS/FAIL，便于对齐原 ab.js 的 19 行验收输出。
      console.log(`${ok ? 'PASS' : 'FAIL'}  ${no} ${name}  ${detail}`)
    }

    const pageErrors: string[] = []
    page.on('pageerror', (e) => pageErrors.push(String(e)))

    const api: Array<{ url: string; status: number; body: any }> = []
    page.on('response', async (res) => {
      const url = res.url().replace(/^https?:\/\/[^/]+/, '')
      if (!url.startsWith('/api/')) return
      let body: any = null
      try { body = await res.json() } catch { body = null }
      api.push({ url, status: res.status(), body })
    })
    const lastApi = (suffix: string) => [...api].reverse().find((a) => a.url.includes(suffix))
    const bodyText = async () => (await page.locator('body').innerText()).replace(/\s+/g, ' ')

    async function openTab(label: string, apiSuffix?: string): Promise<boolean> {
      for (let i = 0; i < 4; i++) {
        const wait = apiSuffix
          ? page.waitForResponse(
              (r) => r.url().includes(apiSuffix) && r.status() === 200,
              { timeout: 8000 },
            ).catch(() => null)
          : null
        const btn = page.locator('button', { hasText: new RegExp(`^${label}$`) }).first()
        if (!(await btn.count())) { await page.waitForTimeout(300); continue }
        await btn.click()
        if (!apiSuffix) { await page.waitForTimeout(600); return true }
        if (await wait) { await page.waitForTimeout(300); return true }
        await page.waitForTimeout(400)
      }
      return false
    }

    // ---- 01 未登录访问出现登录页 ----
    await page.goto('/', { waitUntil: 'domcontentloaded' })
    rec('01', '未登录访问出现登录页',
      await page.locator('input[type="password"]').first().isVisible().catch(() => false))

    // ---- 02 授权成员登录成功（真实治理序列 + 真实登录 UI） ----
    const tenantId = await establishAuthorizedMember(
      page,
      ['project.read', 'project.write', 'tender.read', 'tender.write',
        'analysis.read', 'analysis.edit', 'solution.write'],
      'abwork', MEMBER,
    )
    const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
    rec('02', '登录成功并写入 64 位令牌', token.length === 64, `token len=${token.length}`)

    const H = {
      Authorization: `Bearer ${token}`,
      'X-Tenant-ID': String(tenantId),
      'Content-Type': 'application/json',
    }
    // ---- 真实 API 造数：项目 A/B + 各自招标/评分卡/技术分析条目/方案 ----
    const pjA = await page.request.post(`/api/tenants/${tenantId}/projects`, {
      headers: H, data: { name: NAME_A, code: CODE_A, description: 'A/B 验收 A' },
    })
    expect(projRespOk(pjA.status()), `建 A 项目失败：${await pjA.text()}`).toBe(true)
    const projA = (await pjA.json()) as { id: number }
    const pjB = await page.request.post(`/api/tenants/${tenantId}/projects`, {
      headers: H, data: { name: NAME_B, code: CODE_B, description: 'A/B 验收 B' },
    })
    expect(projRespOk(pjB.status()), `建 B 项目失败：${await pjB.text()}`).toBe(true)
    const projB = (await pjB.json()) as { id: number }

    const tenderA = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: H, data: { title: `${NAME_A} 招标`, biz_project_id: projA.id, code: `TA-${STAMP}`, tenderer: 'E2E' },
    })
    expect(projRespOk(tenderA.status()), `建 A 招标失败：${await tenderA.text()}`).toBe(true)
    const tenderAId = ((await tenderA.json()) as { id: number }).id
    const tenderB = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: H, data: { title: `${NAME_B} 招标`, biz_project_id: projB.id, code: `TB-${STAMP}`, tenderer: 'E2E' },
    })
    expect(projRespOk(tenderB.status()), `建 B 招标失败：${await tenderB.text()}`).toBe(true)
    const tenderBId = ((await tenderB.json()) as { id: number }).id

    for (const [tenderId, tag] of [[tenderAId, 'A'], [tenderBId, 'B']] as const) {
      for (let i = 1; i <= 3; i++) {
        const r = await page.request.post(`/api/tenants/${tenantId}/score-cards`, {
          headers: H, data: { tender_id: tenderId, name: `E2E ${tag} 评分卡 ${i}`, total_score: 100 },
        })
        expect(projRespOk(r.status()), `建 ${tag} 评分卡失败：${await r.text()}`).toBe(true)
      }
    }
    const verA = await page.request.post(`/api/tenders/${tenderAId}/analysis/versions`, {
      headers: H,
      data: { items: [{ domain: 'TECHNICAL', requirement: ANALYSIS_A, mandatory: true }] },
    })
    expect(projRespOk(verA.status()), `建 A 分析版本失败：${await verA.text()}`).toBe(true)
    const verB = await page.request.post(`/api/tenders/${tenderBId}/analysis/versions`, {
      headers: H,
      data: { items: [{ domain: 'TECHNICAL', requirement: ANALYSIS_B, mandatory: true }] },
    })
    expect(projRespOk(verB.status()), `建 B 分析版本失败：${await verB.text()}`).toBe(true)

    const solB = await page.request.post(`/api/tenants/${tenantId}/solutions`, {
      headers: H, data: { tender_id: tenderBId, name: SOLUTION_B, description: 'A/B 验收 B 方案' },
    })
    expect(projRespOk(solB.status()), `建 B 方案失败：${await solB.text()}`).toBe(true)

    // ---- 03 进入项目 A：页面显示编号 + 顶栏选中 A ----
    await page.goto(`/projects/${projA.id}/workspace`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('.pctx-select', { timeout: 20000 })
    await page.waitForFunction(
      (id) => (document.querySelector('.pctx-select') as HTMLSelectElement | null)?.value === String(id),
      projA.id, { timeout: 15000 },
    ).catch(() => null)
    await page.waitForTimeout(800)
    let bt = await bodyText()
    rec('03', '项目A 页面显示编号', bt.includes(CODE_A), bt.slice(0, 80))

    // ---- 04 项目 A context 200 且编号正确 ----
    const ctxA = lastApi(`/projects/${projA.id}/context`)
    rec('04', '项目A context 200 且编号正确',
      ctxA?.status === 200 && ctxA?.body?.project?.project_code === CODE_A,
      ctxA ? `HTTP ${ctxA.status} code=${ctxA.body?.project?.project_code}` : 'no context call')

    // ---- 05 项目 A 概览「招标」计数 = 1 ----
    rec('05', '项目A 概览「招标」计数 = 1',
      ctxA?.body?.modules?.tenders === 1 && bt.includes('招标 1'),
      `tenders=${ctxA?.body?.modules?.tenders}`)

    // ---- 06 项目 A 评分要求 3 条（UI 行数 = API count） ----
    const okScoreA = await openTab('评分要求', `/projects/${projA.id}/score-cards`)
    bt = await bodyText()
    const scoreApiA = lastApi(`/projects/${projA.id}/score-cards`)
    const scoreRowsA = await page.locator('table.table tbody tr').count()
    rec('06', '项目A 评分要求 3 条（UI 行数 = API count）',
      okScoreA && scoreRowsA === 3 && scoreApiA?.body?.count === 3 && bt.includes('评分要求（3）'),
      `fired=${okScoreA} rows=${scoreRowsA} api=${scoreApiA?.body?.count}`)

    // ---- 07 项目 A 招标资料面板显示 1 条 ----
    await openTab('招标资料')
    bt = await bodyText()
    rec('07', '项目A 招标资料面板显示 1 条', bt.includes('招标资料（1）'),
      bt.match(/招标资料（\d+）/)?.[0] || '未显示')

    // ---- 08 进入项目 B：页面显示编号 ----
    await page.goto(`/projects/${projB.id}/workspace`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('.pctx-select', { timeout: 20000 })
    await page.waitForTimeout(1200)
    bt = await bodyText()
    rec('08', '项目B 页面显示编号', bt.includes(CODE_B), bt.slice(0, 80))

    // ---- 09 项目 B context 返回 B 的编号（未串号） ----
    const ctxB = lastApi(`/projects/${projB.id}/context`)
    rec('09', '项目B context 返回 B 的编号（未串号）',
      ctxB?.status === 200 && ctxB?.body?.project?.project_code === CODE_B,
      `code=${ctxB?.body?.project?.project_code}`)

    // ---- 10 切换项目后分区复位到「项目概览」 ----
    const activeTab = ((await page.locator('button.primary').first().innerText().catch(() => '')) || '').trim()
    rec('10', '项目切换后分区复位到「项目概览」',
      activeTab === '项目概览' && bt.includes('项目概览'), `activeTab=${activeTab}`)

    // ---- 11 项目 B 评分要求 3 条 ----
    const okScoreB = await openTab('评分要求', `/projects/${projB.id}/score-cards`)
    bt = await bodyText()
    const scoreApiB = lastApi(`/projects/${projB.id}/score-cards`)
    const scoreRowsB = await page.locator('table.table tbody tr').count()
    rec('11', '项目B 评分要求 3 条',
      okScoreB && scoreRowsB === 3 && scoreApiB?.body?.count === 3,
      `fired=${okScoreB} rows=${scoreRowsB} api=${scoreApiB?.body?.count}`)

    // ---- 12 项目 B 投标方案为真实面板（加载完成且含真实字段） ----
    const okWorkbenchB = await openTab('投标方案', `/workbench/projects/${projB.id}`)
    await page.waitForFunction(
      () => !document.body.innerText.includes('加载中…'),
      null, { timeout: 15000 },
    ).catch(() => null)
    bt = await bodyText()
    const proposalWired = bt.includes('章节') && bt.includes(`/api/workbench/projects/${projB.id}`)
    rec('12', '项目B 投标方案为真实面板（加载完成且含真实字段）',
      okWorkbenchB && proposalWired && bt.includes(SOLUTION_B) && !bt.includes('加载中…'),
      `fired=${okWorkbenchB} solution=${bt.includes(SOLUTION_B)}`)

    // ---- 13 切回项目 A 编号正确且 context 未被 B 污染 ----
    await page.goto(`/projects/${projA.id}/workspace`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('.pctx-select', { timeout: 20000 })
    await page.waitForTimeout(1000)
    bt = await bodyText()
    const ctxA2 = lastApi(`/projects/${projA.id}/context`)
    rec('13', '切回项目A 编号正确且 context 未被 B 污染',
      bt.includes(CODE_A) && !bt.includes(CODE_B) && ctxA2?.body?.project?.project_code === CODE_A,
      `code=${ctxA2?.body?.project?.project_code}`)

    // ---- 14 项目 A 审计分区调用项目级端点并返回 total=0 ----
    const okAudit = await openTab('项目审计', `/projects/${projA.id}/audits`)
    const auditApiA = lastApi(`/projects/${projA.id}/audits`)
    bt = await bodyText()
    rec('14', '项目A 审计分区调用项目级端点并返回 total=0',
      okAudit && auditApiA?.status === 200 && auditApiA?.body?.total === 0
        && bt.includes('项目审计（最近 50 / 共 0）'),
      auditApiA ? `HTTP ${auditApiA.status} total=${auditApiA.body?.total} items=${auditApiA.body?.items?.length}` : 'no /audits call')

    // ---- 15 不存在项目显示「项目不可访问」 ----
    await page.goto('/projects/99999/workspace', { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('text=项目不可访问', { timeout: 15000 }).catch(() => null)
    rec('15', '不存在项目显示「项目不可访问」', (await bodyText()).includes('项目不可访问'))

    // ---- 16/17/18 分析条目项目级隔离（浏览器内带真实令牌调用） ----
    const analysis = await page.evaluate(async ({ a, b, tok, tid }) => {
      const get = async (p: string) => {
        const r = await fetch(p, { headers: { Authorization: 'Bearer ' + tok, 'X-Tenant-ID': String(tid) } })
        let body: any = null
        try { body = await r.json() } catch { body = null }
        return { status: r.status, body }
      }
      return {
        a: await get(`/api/projects/${a}/analysis-items?domain=TECHNICAL`),
        b: await get(`/api/projects/${b}/analysis-items?domain=TECHNICAL`),
        x: await get('/api/projects/99999/analysis-items?domain=TECHNICAL'),
      }
    }, { a: projA.id, b: projB.id, tok: token, tid: tenantId })
    const reqA = (analysis.a.body?.items || []).map((i: any) => i.requirement)
    const reqB = (analysis.b.body?.items || []).map((i: any) => i.requirement)
    rec('16', '分析条目 项目A 只含 A 项目条目',
      analysis.a.status === 200 && reqA.length === 1 && reqA[0] === ANALYSIS_A, JSON.stringify(reqA))
    rec('17', '分析条目 项目B 只含 B 项目条目',
      analysis.b.status === 200 && reqB.length === 1 && reqB[0] === ANALYSIS_B, JSON.stringify(reqB))
    rec('18', '不存在项目分析端点 404', analysis.x.status === 404, `HTTP ${analysis.x.status}`)

    // ---- 19 全程无未捕获前端运行时异常 ----
    rec('19', '全程无未捕获前端运行时异常', pageErrors.length === 0, pageErrors.slice(0, 2).join(' | '))

    // 汇总：19 条全部执行且全部 PASS 才算通过（与原脚本 total/pass/fail 口径一致）。
    console.log(`--- SUMMARY --- total=${results.length} pass=${results.filter((r) => r.ok).length} fail=${results.filter((r) => !r.ok).length}`)
    const failed = results.filter((r) => !r.ok)
    expect(results.length, '应执行 19 项检查').toBe(19)
    expect(failed, `失败项：${failed.map((f) => `${f.no} ${f.name} ${f.detail}`).join(' | ')}`).toEqual([])
  })
})

function projRespOk(status: number): boolean {
  return status === 200 || status === 201
}
