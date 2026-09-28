/**
 * Phase 37.3 — Business AI Execution Launcher（真实浏览器 + 真实 HTTP，非 mock）。
 *
 * 证据矩阵（指令三十三）：
 *   CASE A  平台 AI（PLATFORM_AI）→ 真实建 AIJob → running → awaiting_review → 写结果；
 *           UI 点击「确认并执行（平台 AI）」→ 已发起执行面板（internal: 执行 ID）。
 *   CASE B  WorkBuddy（WORKBUDDY）→ 真实建 canonical AIJob authority anchor +
 *           AITaskPackage + ExternalDispatch + ExternalExecutionAttempt（1:1:1）；
 *           UI 点击「确认并执行（WorkBuddy）」→ external: 执行 ID；
 *           AITaskPackage.input_json.job_id 锚定 canonical AIJob（WORKBUDDY_PROVIDER_CALL=0）。
 *   CASE C  BLOCKED → 预览 READY=否 + 执行按钮 disabled；直接 API 提交 → 422 fail closed。
 *   CASE D  上下文自预览以来变化（stale digest）→ API 提交 → 409 CONTEXT_CHANGED（TOCTOU）。
 *   CASE E  重复提交（同 idempotency_key）→ 第二次幂等复用，不新建执行记录。
 *
 * 纪律：
 *   - 不 mock server response、不构造最终态、不绕过 fail-closed；
 *   - PLATFORM_AI 走真实 AIService→Router→Gateway→Adapter 链（E2E 隔离 backend 注入
 *     离线 echo transport，零网络、确定性；见 backend/main.py + ai_e2e_echo.py）；
 *   - WORKBUDDY 复用既有 ExternalDispatch 控制面，不建第二套 execution authority；
 *   - 跨租户隔离由 backend 测试覆盖，本 Browser spec 不声称 BROWSER CROSS-TENANT。
 *
 * 治理链：manager（治理主体）→ provision member(id=3) → 建角色授 tender.read +
 *   tender.write → 授角色 → admin 签发身份桥绑定 → member 登录。造数（tender/solution）
 *   经 member token 调既有 tenant 路由（与 Phase37.2 同款路径）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, reLogin, ADMIN, MANAGER, MEMBER,
  assertSeedGovernorReady, provisionTenantUserViaGovernance,
} from './helpers'

interface PlainTenant { id: number }
interface CreatedTender { id: number }
interface CreatedSolution { id: number }
interface JobRow { id: number }
interface DispatchRow { id: number }

const TS = Date.now()
const TENDER_TITLE = `E2E-Phase373-招标-${TS}`

async function token(page: import('@playwright/test').Page): Promise<string> {
  return (await page.evaluate(() => localStorage.getItem('token') || '')) as string
}
function auth(t: string) {
  return { Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' }
}

/** 完整治理链：member 获得 tender.read + tender.write + 身份桥绑定，返回 { tenantId }。 */
async function unlockMember(page: import('@playwright/test').Page): Promise<number> {
  await loginViaUI(page, ADMIN)
  const tenantsResp = await page.request.get('/api/tenants', { headers: auth(await token(page)) })
  expect(tenantsResp.ok()).toBe(true)
  const tenants = (await tenantsResp.json()) as PlainTenant[]
  expect(tenants.length).toBeGreaterThan(0)
  const tenantId = tenants[0].id

  await reLogin(page, MANAGER)
  await assertSeedGovernorReady(page, tenantId)
  const tuId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)
  const mgrAuth = auth(await token(page))

  const roleResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, {
    headers: mgrAuth,
    data: { code: `e2e_p373_${TS}`, name: 'E2E Launcher 读写', actor_password: MANAGER.password },
  })
  expect(roleResp.status(), `建角色失败：${await roleResp.text()}`).toBe(200)
  const roleId = ((await roleResp.json()) as { role_id: number }).role_id

  for (const perm of ['tender.read', 'tender.write']) {
    const permResp = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, {
      headers: mgrAuth,
      data: { permission_code: perm, actor_password: MANAGER.password },
    })
    expect(permResp.status(), `授权 ${perm} 失败：${await permResp.text()}`).toBe(200)
  }

  const grantResp = await page.request.post(`/api/governance/tenants/${tenantId}/principals/${tuId}/roles`, {
    headers: mgrAuth,
    data: { role_id: roleId, actor_password: MANAGER.password },
  })
  expect(grantResp.status(), `授角色失败：${await grantResp.text()}`).toBe(200)

  await reLogin(page, ADMIN)
  const bindResp = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, {
    headers: auth(await token(page)),
    data: { user_id: 3, tenant_user_id: tuId, actor_password: ADMIN.password, reason: 'e2e-p373-launch' },
  })
  expect(bindResp.status(), `签发绑定失败：${await bindResp.text()}`).toBe(200)

  await reLogin(page, MEMBER)
  return tenantId
}

test.describe('Phase 37.3 — Business AI Execution Launcher（CASE A-E）', () => {
  test('CASE A 平台AI / B WorkBuddy / C BLOCKED / D context changed / E 幂等', async ({ page }) => {
    const tenantId = await unlockMember(page)
    const mAuth = auth(await token(page))

    // ---- 造数：tender + solution（member token 调既有 tenant 路由）----
    const tenderResp = await page.request.post(`/api/tenants/${tenantId}/tenders`, {
      headers: mAuth,
      data: { title: TENDER_TITLE, code: `E2E-P373-${TS}` },
    })
    expect(tenderResp.status(), `建招标失败：${await tenderResp.text()}`).toBe(200)
    const tender = (await tenderResp.json()) as CreatedTender

    const solResp = await page.request.post(`/api/tenants/${tenantId}/solutions`, {
      headers: mAuth,
      data: { tender_id: tender.id, name: `E2E-Launcher方案-${TS}` },
    })
    expect(solResp.status(), `建方案失败：${await solResp.text()}`).toBe(200)
    const solution = (await solResp.json()) as CreatedSolution

    // ---- 执行侧计数基线（CASE A/B/E 断言用）----
    const jobsBefore = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    const dispatchBefore = ((await (await page.request.get(`/api/external-dispatch?tenant_id=${tenantId}`, { headers: mAuth })).json()) as DispatchRow[]).length

    // ---- 打开真实 Context Preview UI ----
    await page.goto('/ai-tasks')
    await expect(page.getByText('Business AI 上下文预览')).toBeVisible({ timeout: 20000 })

    // ====================================================================
    // CASE A — 平台 AI 成功（PLATFORM_AI → 真实 AIJob 执行闭环）
    // ====================================================================
    await page.locator('select').first().selectOption('solution.consistency_review')
    await expect(page.locator('select').nth(1)).toHaveValue('PLATFORM_AI')
    await page.getByPlaceholder('整数 ID').first().fill(String(solution.id))
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    await expect(page.locator('.ctx-preview')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toContainText('READY')

    await page.getByRole('button', { name: /确认并执行/ }).click()
    await expect(page.locator('.bl-result')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.bl-result')).toContainText('internal:')

    const jobsAfterA = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    expect(jobsAfterA, 'CASE A：PLATFORM_AI 应创建 1 个 AIJob').toBe(jobsBefore + 1)
    const dispatchAfterA = ((await (await page.request.get(`/api/external-dispatch?tenant_id=${tenantId}`, { headers: mAuth })).json()) as DispatchRow[]).length
    expect(dispatchAfterA, 'CASE A：PLATFORM_AI 不应创建 ExternalDispatch（不第二套 authority）').toBe(dispatchBefore)

    // ====================================================================
    // CASE B — WorkBuddy 成功（WORKBUDDY → canonical AIJob anchor +
    //          AITaskPackage + ExternalDispatch + InitialAttempt）
    //
    // 冻结架构（Phase37.3 FINAL）：Fresh WorkBuddy launch 必须恰好创建
    //   1 个 canonical AIJob authority anchor（job_id 锚点，不执行 AI 模型）
    //   1 个 AITaskPackage（input_json.job_id 指向该 canonical AIJob）
    //   1 个 ExternalDispatch + 1 个 InitialAttempt（attempt_no=1）
    // mode = WORKBUDDY；WORKBUDDY_PROVIDER_CALL=0 / GATEWAY=0 / ROUTER=0
    //   （_launch_workbuddy 不调用 AIService.generate，仅建锚点）。
    // 统一投影：/api/business-ai/executions
    //   internal:* = AIJob 计数；external:* = package/dispatch/attempt 计数（1:1:1）。
    // ====================================================================
    await page.locator('select').nth(1).selectOption('WORKBUDDY')
    await expect(page.locator('select').nth(1)).toHaveValue('WORKBUDDY')
    await page.getByPlaceholder('整数 ID').first().fill(String(solution.id))
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    await expect(page.locator('.ctx-preview')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toContainText('READY')

    const execBeforeB = (await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string; mode: string; job_id: number | null }> }
    const jobsBeforeB = execBeforeB.executions.filter(e => e.execution_id.startsWith('internal:')).length
    const extBeforeB = execBeforeB.executions.filter(e => e.execution_id.startsWith('external:')).length

    await page.getByRole('button', { name: /确认并执行/ }).click()
    await expect(page.locator('.bl-result')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.bl-result')).toContainText('external:')

    const execAfterB = (await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string; mode: string; job_id: number | null }> }
    const jobsAfterB = execAfterB.executions.filter(e => e.execution_id.startsWith('internal:')).length
    const extAfterB = execAfterB.executions.filter(e => e.execution_id.startsWith('external:')).length

    // 冻结不变量：Fresh WorkBuddy launch 恰好 +1 canonical AIJob anchor 且 +1 external 执行
    // （external 1:1:1 蕴含 AITaskPackage + ExternalDispatch + InitialAttempt 各 +1）。
    expect(jobsAfterB, 'CASE B：WORKBUDDY 应创建 1 个 canonical AIJob anchor').toBe(jobsBeforeB + 1)
    expect(extAfterB, 'CASE B：WORKBUDDY 应创建 1 个 AITaskPackage/Dispatch/Attempt').toBe(extBeforeB + 1)

    // 新 external 执行必须 mode=WORKBUDDY 且其 job_id 锚定到 canonical AIJob。
    // 按 execution_id 的数值 id 排序（避免 "internal:9" vs "internal:10" 的字符串误序）。
    const idNum = (e: { execution_id: string }) => parseInt(e.execution_id.split(':')[1] || '0', 10)
    const sortById = (a: { execution_id: string }, b: { execution_id: string }) => idNum(b) - idNum(a)
    const newExt = [...execAfterB.executions].filter(e => e.execution_id.startsWith('external:')).sort(sortById)[0]
    const newJob = [...execAfterB.executions].filter(e => e.execution_id.startsWith('internal:')).sort(sortById)[0]
    expect(newExt.mode, 'CASE B：external 执行 mode 应为 WORKBUDDY').toBe('WORKBUDDY')
    expect(newExt.job_id, 'CASE B：AITaskPackage.input_json.job_id 必须指向 canonical AIJob.id')
      .toBe(newJob.job_id)

    // 幂等：同 idempotency_key（无论 payload 是否相同）→ 第二次复用，不新建执行记录
    // （冻结 launcher 以 idempotency_key 为权威键，fail-closed 复用既有 canonical 执行）。
    const wbIdem = `e2e-wb-idem-${TS}`
    const wbPayload = {
      task_type: 'solution.consistency_review',
      execution_mode: 'WORKBUDDY',
      business_refs: { solution_id: solution.id },
      idempotency_key: wbIdem,
    }
    const wb1 = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, { headers: mAuth, data: wbPayload })
    expect(wb1.status(), 'CASE B：WORKBUDDY 首次提交应 200').toBe(200)
    const wb1Body = (await wb1.json()) as { idempotent: boolean; mode: string }
    expect(wb1Body.idempotent, 'CASE B：WORKBUDDY 首次不应幂等复用').toBe(false)
    expect(wb1Body.mode, 'CASE B：首次执行 mode 应为 WORKBUDDY').toBe('WORKBUDDY')
    const extAfterWb1 = ((await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string }> }).executions
      .filter(e => e.execution_id.startsWith('external:')).length
    const jobsAfterWb1 = ((await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string }> }).executions
      .filter(e => e.execution_id.startsWith('internal:')).length

    const wb2 = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, {
      headers: mAuth, data: { ...wbPayload, instruction: 'different payload' },
    })
    expect(wb2.status(), 'CASE B：WORKBUDDY 二次（同 idempotency_key）应 200').toBe(200)
    const wb2Body = (await wb2.json()) as { idempotent: boolean }
    expect(wb2Body.idempotent, 'CASE B：同 idempotency_key 应幂等复用（one logical execution）').toBe(true)
    const extAfterWb2 = ((await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string }> }).executions
      .filter(e => e.execution_id.startsWith('external:')).length
    const jobsAfterWb2 = ((await (await page.request.get(
      `/api/business-ai/executions?tenant_id=${tenantId}`, { headers: mAuth })).json()) as {
      executions: Array<{ execution_id: string }> }).executions
      .filter(e => e.execution_id.startsWith('internal:')).length
    expect(extAfterWb2, 'CASE B：同 idempotency_key 不新建 external 执行').toBe(extAfterWb1)
    expect(jobsAfterWb2, 'CASE B：同 idempotency_key 不新建 AIJob').toBe(jobsAfterWb1)

    // ====================================================================
    // CASE C — BLOCKED：预览未就绪 + 执行按钮 disabled；直接 API 提交 → 422
    // ====================================================================
    await page.locator('select').first().selectOption('analysis.suggest')
    await page.getByPlaceholder('整数 ID').first().fill(String(tender.id))
    await page.getByRole('button', { name: '请求上下文预览' }).click()
    await expect(page.locator('.ctx-preview')).toBeVisible({ timeout: 20000 })
    await expect(page.locator('.ctx-preview')).toContainText('BLOCKED')

    const launchBtn = page.getByRole('button', { name: /确认并执行/ })
    await expect(launchBtn).toBeDisabled()

    const cResp = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, {
      headers: mAuth,
      data: {
        task_type: 'analysis.suggest',
        execution_mode: 'PLATFORM_AI',
        business_refs: { tender_id: tender.id },
      },
    })
    expect(cResp.status(), `CASE C：BLOCKED 应 422：${await cResp.text()}`).toBe(422)

    // ====================================================================
    // CASE D — 上下文自预览以来变化（stale digest）→ 409（TOCTOU 防护）
    // ====================================================================
    const dResp = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, {
      headers: mAuth,
      data: {
        task_type: 'solution.consistency_review',
        execution_mode: 'PLATFORM_AI',
        business_refs: { solution_id: solution.id },
        preview_manifest_digest: 'stale-digest-not-matching-server',
      },
    })
    expect(dResp.status(), `CASE D：stale digest 应 409：${await dResp.text()}`).toBe(409)

    // ====================================================================
    // CASE E — 重复提交（同 idempotency_key）→ 第二次幂等复用，不新建执行记录
    // ====================================================================
    const ePayload = {
      task_type: 'solution.consistency_review',
      execution_mode: 'PLATFORM_AI',
      business_refs: { solution_id: solution.id },
      idempotency_key: `e2e-fixed-idem-${TS}`,
    }
    // 基线须在 E 动作前即时量取：CASE B 幂等子测试（wb1 直连 WORKBUDDY 真实建
    // canonical AIJob anchor）已合法新增 1 个 AIJob，jobsAfterB 已过期，不可复用。
    const jobsBeforeE1 = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    const e1 = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, {
      headers: mAuth, data: ePayload,
    })
    expect(e1.status(), `CASE E：首次提交应 200：${await e1.text()}`).toBe(200)
    const e1Body = (await e1.json()) as { idempotent: boolean }
    expect(e1Body.idempotent, 'CASE E：首次提交不应幂等复用').toBe(false)
    const jobsAfterE1 = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    expect(jobsAfterE1, 'CASE E：首次提交应新建 1 个 AIJob').toBe(jobsBeforeE1 + 1)

    const e2 = await page.request.post(`/api/business-ai/execute?tenant_id=${tenantId}`, {
      headers: mAuth, data: ePayload,
    })
    expect(e2.status(), `CASE E：二次提交应 200：${await e2.text()}`).toBe(200)
    const e2Body = (await e2.json()) as { idempotent: boolean }
    expect(e2Body.idempotent, 'CASE E：二次提交应幂等复用').toBe(true)
    const jobsAfterE2 = ((await (await page.request.get(`/api/tenants/${tenantId}/jobs`, { headers: mAuth })).json()) as JobRow[]).length
    expect(jobsAfterE2, 'CASE E：二次提交不应新建 AIJob（幂等）').toBe(jobsAfterE1)
  })
})
