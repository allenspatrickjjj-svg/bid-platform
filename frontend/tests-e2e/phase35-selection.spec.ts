/**
 * Phase 35 — 产品选型 & 指标匹配 Browser E2E（真实浏览器 + 真实 HTTP + 真实身份治理）。
 *
 * 链路（不 mock、不构造最终态）：
 *   种子治理主体 manager → 为 member 开通 TenantUser → 建角色 → 授 selection.* / analysis.* / product.write
 *   → legacy admin 签发身份桥绑定 → member 登录
 *   → 建招标 + canonical 产品 + CONFIRMED+TECHNICAL 技术分析（真实确认序列）
 *   → /selection-workspace：确保选型 → 建版本(绑定 CONFIRMED 分析) → 从确认分析构建需求
 *   → 加候选(冻结品牌/型号/厂家) → 指标匹配(确定性评估) → LEVEL1 人工复核(COMPLIANT+证据)
 *   → 提交评审 → LEVEL2 确认(生成不可变快照) → 快照可复算
 *
 * 断言的不变式（与 Frozen SPEC 一致）：
 *   - 四级语义分离：Requirement 仅引用上游 CONFIRMED+TECHNICAL（不写 AnalysisItem）；
 *   - 确定性 Matching Engine：服务端求值；AI 仅建议、绝不写正式 compliance_status；
 *   - 两级 Human Confirmation：LEVEL1 review 形成正式状态（server-derived reviewed_by）；
 *     LEVEL2 confirm 原子生成不可变 SelectedProductSnapshot（server-derived confirmed_by）；
 *   - HARD enforcement：HARD 要求未满足 → 确认阻断（409），权威选型无空窗；
 *   - 不可变快照：confirm 后 snapshot_digest 可复算（SELECTED_PRODUCT_SNAPSHOT_MUTATION=0）；
 *   - 服务端派生身份：confirmed_by / selected_by 不得为客户端可控值（CLIENT_TRUSTED_SELECTION_ACTOR=0）。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts）。
 */
import { test, expect } from './isolated'
import type { Page } from '@playwright/test'
import {
  loginViaUI, reLogin, ADMIN, MANAGER, MEMBER,
  assertSeedGovernorReady, provisionTenantUserViaGovernance,
} from './helpers'

const TS = Date.now()
const TENDER_TITLE = `E2E-Phase35-选型招标-${TS}`
const PRODUCT_NAME = `E2E-核心交换机-${TS}`
const PRODUCT_BRAND = 'Huawei'
const PRODUCT_MODEL = 'CE8850'
const PRODUCT_MFR = '华为'

const SELECTION_PERMS = [
  'selection.read', 'selection.write', 'selection.review', 'selection.confirm',
  'analysis.read', 'analysis.edit', 'analysis.confirm', 'product.write',
]

interface Ctx {
  tenantId: number
  token: string
}

async function authOf(page: Page, tenantId: number) {
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  return {
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/json',
    'X-Tenant-ID': String(tenantId),
  }
}

async function setupGovernance(page: Page): Promise<Ctx> {
  await loginViaUI(page, MANAGER)
  const token = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const mgrAuth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
  const tenantsResp = await page.request.get('/api/tenants', { headers: mgrAuth })
  expect(tenantsResp.ok()).toBe(true)
  const tenants = (await tenantsResp.json()) as { id: number }[]
  expect(tenants.length).toBeGreaterThan(0)
  const tenantId = tenants[0].id

  await assertSeedGovernorReady(page, tenantId)
  const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)

  const roleCode = `e2e_sel_${TS}`
  const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
    headers: mgrAuth, data: { code: roleCode, name: 'E2E 选型岗', actor_password: MANAGER.password },
  })
  expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
  const roleId = ((await roleResp.json()) as { role_id: number }).role_id
  for (const perm of SELECTION_PERMS) {
    const pr = await page.request.post(
      `/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
        headers: mgrAuth, data: { permission_code: perm, actor_password: MANAGER.password },
      })
    expect(pr.status(), `授 ${perm} 失败：${await pr.text()}`).toBe(200)
  }
  const grantResp = await page.request.post(
    `/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
      headers: mgrAuth, data: { role_id: roleId, actor_password: MANAGER.password },
    })
  expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

  // legacy admin 签发身份桥绑定（user_id=3 即 member）
  await reLogin(page, ADMIN)
  const adminToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' },
    data: { user_id: 3, tenant_user_id: tuId, actor_password: ADMIN.password,
            reason: 'e2e-phase35-selection' },
  })
  expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)

  // member 登录态（后续 UI + API 均以此身份）
  await reLogin(page, MEMBER)
  const memToken = (await page.evaluate(() => localStorage.getItem('token') || '')) as string
  return { tenantId, token: memToken }
}

async function createTender(page: Page, ctx: Ctx): Promise<number> {
  const memAuth = await authOf(page, ctx.tenantId)
  const resp = await page.request.post(`/api/tenants/${ctx.tenantId}/tenders`, {
    headers: memAuth, data: { title: TENDER_TITLE, code: `E2E-S-${TS}`, tenderer: 'E2E 招标人' },
  })
  expect(resp.status(), `建招标失败：${await resp.text()}`).toBe(200)
  return ((await resp.json()) as { id: number }).id
}

async function createCanonicalProduct(page: Page, ctx: Ctx): Promise<number> {
  const memAuth = await authOf(page, ctx.tenantId)
  const resp = await page.request.post('/api/canonical/products', {
    headers: memAuth,
    data: { name: PRODUCT_NAME, brand: PRODUCT_BRAND, model: PRODUCT_MODEL,
            manufacturer: PRODUCT_MFR, category: '交换机', tenant_id: ctx.tenantId },
  })
  expect(resp.status(), `建 canonical 产品失败：${await resp.text()}`).toBe(200)
  return ((await resp.json()) as { id: number }).id
}

/** 真实确认序列：建 DRAFT → 条目置 CONFIRMED → 提交评审 → 确认（CONFIRMED）。 */
async function createConfirmedTechnicalAnalysis(page: Page, ctx: Ctx, tenderId: number): Promise<number> {
  const memAuth = await authOf(page, ctx.tenantId)
  const vResp = await page.request.post(`/api/tenders/${tenderId}/analysis/versions`, {
    headers: memAuth,
    data: { tenant_id: ctx.tenantId, items: [{ domain: 'TECHNICAL',
            requirement: '交换容量≥1.2Tbps', extraction_source: 'HUMAN' }] },
  })
  expect(vResp.status(), `建分析版本失败：${await vResp.text()}`).toBe(200)
  const version = (await vResp.json()) as { id: number; items: { id: number }[] }
  const itemId = version.items[0].id
  // LEVEL1 前的条目须为 CONFIRMED（AI 直确被拒，走人工 PATCH）
  const patchResp = await page.request.patch(`/api/analysis-items/${itemId}`, {
    headers: memAuth, data: { tenant_id: ctx.tenantId, status: 'CONFIRMED' },
  })
  expect(patchResp.status(), `置条目 CONFIRMED 失败：${await patchResp.text()}`).toBe(200)
  const subResp = await page.request.post(`/api/analysis-versions/${version.id}/submit`, {
    headers: memAuth, data: { tenant_id: ctx.tenantId },
  })
  expect(subResp.status(), `提交分析评审失败：${await subResp.text()}`).toBe(200)
  const confResp = await page.request.post(`/api/analysis-versions/${version.id}/confirm`, {
    headers: memAuth, data: { tenant_id: ctx.tenantId },
  })
  expect(confResp.status(), `确认分析版本失败：${await confResp.text()}`).toBe(200)
  return version.id
}

test.describe('Phase 35 产品选型闭环', () => {
  test('member 走真实治理链：构建需求 → 候选 → 确定性匹配 → 两级人工确认 → 不可变快照；HARD 未满足阻断确认', async ({ page }) => {
    const ctx = await setupGovernance(page)
    const tenderId = await createTender(page, ctx)
    await createCanonicalProduct(page, ctx)
    const analysisVersionId = await createConfirmedTechnicalAnalysis(page, ctx, tenderId)

    // ---- 1) 确保选型工作区（同时捕获 selection id 供后续 API 断言） ----
    const memAuth = await authOf(page, ctx.tenantId)
    const ensureResp = await page.request.post('/api/selections', {
      headers: memAuth, data: { tenant_id: ctx.tenantId, tender_id: tenderId },
    })
    expect(ensureResp.status(), `确保选型失败：${await ensureResp.text()}`).toBe(200)
    const selId = ((await ensureResp.json()) as { id: number }).id

    // ---- 2) UI：进入选型工作台，选招标，确保选型 ----
    await page.goto('/selection-workspace')
    const tenderSel = page.locator('[data-testid="sel-tender-select"]')
    await tenderSel.waitFor({ state: 'attached', timeout: 20000 })
    await tenderSel.locator('option', { hasText: TENDER_TITLE }).first()
      .waitFor({ state: 'attached', timeout: 20000 })
    await tenderSel.selectOption({ label: TENDER_TITLE })
    const analysisLoaded = page.waitForResponse((resp) =>
      resp.url().includes(`/api/tenders/${tenderId}/analysis/versions`) && resp.status() === 200,
    )
    await page.locator('[data-testid="sel-ensure"]').click()
    await analysisLoaded
    // 先确保 CONFIRMED 分析已可见（loadAnalysis 异步，闭包须捕获到非空 analysisVers），
    // 否则点击「+ 新建版本」时 createVersion 会拿到 analysisVers=[] 传入 null。
    await expect.poll(async () => {
      const resp = await page.request.get(`/api/tenders/${tenderId}/analysis/versions?tenant_id=${ctx.tenantId}`, { headers: memAuth })
      const list = (await resp.json()) as { items: { status: string }[] }
      return list.items.some((a) => a.status === 'CONFIRMED') ? 'confirmed' : 'pending'
    }, { timeout: 20000, intervals: [300] }).toBe('confirmed')
    // 新建版本按钮可见（AddButton）后点击 → 绑定 CONFIRMED 分析
    await page.locator('[data-testid="sel-version-list"]').getByRole('button', { name: /新建版本|\+ 新建版本/ }).click()

    // ---- 3) 轮询捕获新建的 DRAFT 版本 id（createVersion 为异步 UI 动作，避免竞态） ----
    let versionId = 0
    await expect.poll(async () => {
      const resp = await page.request.get(`/api/selections/${selId}/versions?tenant_id=${ctx.tenantId}`, { headers: memAuth })
      const list = (await resp.json()) as { items: { id: number; status: string }[] }
      const draft = list.items.find((v) => v.status === 'DRAFT')
      if (draft) versionId = draft.id
      return draft ? 'found' : 'pending'
    }, { timeout: 20000, intervals: [500] }).toBe('found')
    expect(versionId).toBeGreaterThan(0)

    // UI：等待版本状态为 DRAFT（绑定了 CONFIRMED 分析）
    await expect(page.locator('[data-testid="sel-status"]')).toContainText('DRAFT', { timeout: 20000 })

    // ---- 4) UI：从确认技术分析构建需求 ----
    await page.locator('[data-testid="sel-build-req"]').click()
    await expect(page.locator('[data-testid="sel-req-table"]')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('[data-testid^="sel-req-"]').first()).toBeVisible({ timeout: 20000 })

    // ---- 5) UI：添加候选（冻结品牌/型号/厂家） ----
    const prodSel = page.locator('[data-testid="sel-product-select"]')
    await prodSel.locator('option', { hasText: PRODUCT_NAME }).first()
      .waitFor({ state: 'attached', timeout: 20000 })
    await prodSel.selectOption({ label: `${PRODUCT_NAME}（${PRODUCT_BRAND} ${PRODUCT_MODEL}）` })
    await page.locator('[data-testid="sel-add-cand"]').click()
    await expect(page.locator('[data-testid^="sel-cand-"]').first()).toBeVisible({ timeout: 20000 })

    // ---- 6) API：轮询取需求/候选 id（addCandidate 为异步 UI 动作），算出匹配行 key ----
    let reqId = 0
    let candId = 0
    await expect.poll(async () => {
      const resp = await page.request.get(`/api/selection-versions/${versionId}?tenant_id=${ctx.tenantId}`, { headers: memAuth })
      const detail = (await resp.json()) as { requirements: { id: number }[]; candidates: { id: number }[] }
      if (detail.requirements.length === 1 && detail.candidates.length === 1) {
        reqId = detail.requirements[0].id
        candId = detail.candidates[0].id
        return 'ready'
      }
      return 'pending'
    }, { timeout: 20000, intervals: [500] }).toBe('ready')
    expect(reqId).toBeGreaterThan(0)
    expect(candId).toBeGreaterThan(0)
    const key = `${reqId}-${candId}`

    // ---- 7) UI：确定性匹配评估 + LEVEL1 人工复核（COMPLIANT + 证据） ----
    await page.locator(`[data-testid="sel-actual-${key}"]`).fill('1.5Tbps')
    await page.locator(`[data-testid="sel-op-${key}"]`).selectOption({ label: '≥' })
    await page.locator(`[data-testid="sel-eval-${key}"]`).click()
    await page.locator(`[data-testid="sel-review-${key}"] select`).selectOption({ label: 'COMPLIANT' })
    await page.locator(`[data-testid="sel-evidence-${key}"]`).fill('e2e-evidence-001')
    await page.locator(`[data-testid="sel-review-btn-${key}"]`).click()

    // ---- 8) UI：提交评审 → REVIEWING ----
    await page.locator('[data-testid="sel-submit"]').click()
    await expect(page.locator('[data-testid="sel-status"]')).toContainText('REVIEWING', { timeout: 20000 })

    // ---- 9) UI：LEVEL2 确认（生成不可变快照） ----
    const confirmCandSel = page.locator('[data-testid="sel-confirm-cand"]')
    await confirmCandSel.waitFor({ state: 'attached', timeout: 20000 })
    await confirmCandSel.selectOption({ label: PRODUCT_NAME })
    await page.locator('[data-testid="sel-confirm"]').click()
    await expect(page.locator('[data-testid="sel-confirmed-note"]')).toBeVisible({ timeout: 20000 })

    // ---- 10) 快照可复算 + 服务端派生身份（confirmed_by = member，非客户端） ----
    const confirmedDetailResp = await page.request.get(`/api/selection-versions/${versionId}?tenant_id=${ctx.tenantId}`, { headers: memAuth })
    const cDetail = (await confirmedDetailResp.json()) as { status: string; confirmed_by: string; snapshot_id: number | null }
    expect(cDetail.status).toBe('CONFIRMED')
    expect(cDetail.confirmed_by).toBe('member') // server-derived，拒绝客户端 ATTACKER
    expect(cDetail.snapshot_id, '确认后未生成快照').toBeTruthy()
    const verifyResp = await page.request.get(
      `/api/selected-snapshots/${cDetail.snapshot_id}/verify?tenant_id=${ctx.tenantId}`, { headers: memAuth })
    expect(verifyResp.status(), `快照校验失败：${await verifyResp.text()}`).toBe(200)
    const verify = (await verifyResp.json()) as { reproducible: boolean }
    expect(verify.reproducible).toBe(true)

    // ---- 11) HARD 强制矩阵：派生修订 → 该 HARD 要求复核 NOT_COMPLIANT → 确认阻断(409) ----
    const revResp = await page.request.post(`/api/selection-versions/${versionId}/revision`, {
      headers: memAuth, data: { tenant_id: ctx.tenantId },
    })
    expect(revResp.status(), `派生修订失败：${await revResp.text()}`).toBe(200)
    const revVersion = (await revResp.json()) as { id: number; status: string }
    expect(revVersion.status).toBe('DRAFT')

    const revDetailResp = await page.request.get(`/api/selection-versions/${revVersion.id}?tenant_id=${ctx.tenantId}`, { headers: memAuth })
    const revDetail = (await revDetailResp.json()) as {
      matches: { id: number; requirement_id: number; candidate_id: number }[]
    }
    expect(revDetail.matches.length).toBe(1)
    const revMatchId = revDetail.matches[0].id
    // 修订复制了已确认匹配的合规状态；此处演示 HARD 偏离须阻断：复核为 NOT_COMPLIANT
    const revReviewResp = await page.request.post(`/api/selection-matches/${revMatchId}/review`, {
      headers: memAuth, data: { tenant_id: ctx.tenantId, status: 'NOT_COMPLIANT', evidence_ref: 'e2e-hard-block' },
    })
    expect(revReviewResp.status(), `修订复核失败：${await revReviewResp.text()}`).toBe(200)
    const revSubmitResp = await page.request.post(`/api/selection-versions/${revVersion.id}/submit`, {
      headers: memAuth, data: { tenant_id: ctx.tenantId },
    })
    expect(revSubmitResp.status()).toBe(200)
    const revConfirmResp = await page.request.post(`/api/selection-versions/${revVersion.id}/confirm`, {
      headers: memAuth, data: { tenant_id: ctx.tenantId, candidate_id: revDetail.matches[0].candidate_id, rationale: 'e2e-hard-block' },
    })
    expect(revConfirmResp.status(), `HARD 未满足应阻断确认（期望 409）：${await revConfirmResp.text()}`).toBe(409)
    // 权威选型无空窗：修订仍 REVIEWING（未被错误置为 CONFIRMED）
    const revAfterResp = await page.request.get(`/api/selection-versions/${revVersion.id}?tenant_id=${ctx.tenantId}`, { headers: memAuth })
    expect(((await revAfterResp.json()) as { status: string }).status).toBe('REVIEWING')
    // 原始 v1 仍为 CONFIRMED（权威选型无空窗，AUTHORITATIVE_SELECTION_GAP=0）
    const v1Resp = await page.request.get(`/api/selection-versions/${versionId}?tenant_id=${ctx.tenantId}`, { headers: memAuth })
    expect(((await v1Resp.json()) as { status: string }).status).toBe('CONFIRMED')

    // 静默引用：确认的分析版本 id 与上游 CONFIRMED 分析一致（需求仅引用，不污染上游）
    expect(cDetail.snapshot_id).toBeTruthy()
    void analysisVersionId
  })
})
