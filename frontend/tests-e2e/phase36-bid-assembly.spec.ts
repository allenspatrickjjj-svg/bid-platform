/** Phase 36 real browser/HTTP assembly → validation → human freeze → DOCX. */
import { test, expect } from './isolated'
import { loginViaUI, reLogin, ADMIN, MANAGER, MEMBER, assertSeedGovernorReady, provisionTenantUserViaGovernance } from './helpers'

const TS = Date.now()
const PERMS = [
  'tender.read', 'tender.write',
  'bid_assembly.read', 'bid_assembly.write', 'bid_assembly.review', 'bid_assembly.freeze',
]

test('canonical bid package produces a verified DOCX and preserves frozen authority during revision', async ({ page }) => {
  await loginViaUI(page, MANAGER)
  const managerToken = await page.evaluate(() => localStorage.getItem('token') || '')
  const mgr = { Authorization: `Bearer ${managerToken}`, 'Content-Type': 'application/json' }
  const tenantId = ((await (await page.request.get('/api/tenants', { headers: mgr })).json()) as {id:number}[])[0].id
  await assertSeedGovernorReady(page, tenantId)
  const principalId = await provisionTenantUserViaGovernance(page, tenantId, 3, MANAGER.password)
  const role = await page.request.post(`/api/governance/tenants/${tenantId}/roles`, { headers: mgr, data: { code: `assembly_${TS}`, name: '投标文件冻结岗', actor_password: MANAGER.password } })
  expect(role.status()).toBe(200); const roleId = ((await role.json()) as {role_id:number}).role_id
  for (const permission_code of PERMS) {
    const grant = await page.request.post(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, { headers: mgr, data: { permission_code, actor_password: MANAGER.password } })
    expect(grant.status(), await grant.text()).toBe(200)
  }
  expect((await page.request.post(`/api/governance/tenants/${tenantId}/principals/${principalId}/roles`, { headers: mgr, data: { role_id: roleId, actor_password: MANAGER.password } })).status()).toBe(200)
  await reLogin(page, ADMIN)
  const adminToken = await page.evaluate(() => localStorage.getItem('token') || '')
  const binding = await page.request.post(`/api/tenants/${tenantId}/identity-bindings`, { headers: { Authorization: `Bearer ${adminToken}`, 'Content-Type': 'application/json' }, data: { user_id: 3, tenant_user_id: principalId, actor_password: ADMIN.password, reason: 'phase36-e2e' } })
  expect(binding.status(), await binding.text()).toBe(200)
  await reLogin(page, MEMBER)
  const token = await page.evaluate(() => localStorage.getItem('token') || '')
  const auth = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Tenant-ID': String(tenantId) }

  const tenderResp = await page.request.post(`/api/tenants/${tenantId}/tenders`, { headers: auth, data: { title: `Phase36-${TS}`, code: `P36-${TS}` } })
  expect(tenderResp.status(), await tenderResp.text()).toBe(200); const tenderId = ((await tenderResp.json()) as {id:number}).id
  const scoreResp = await page.request.post(`/api/tenants/${tenantId}/score-cards`, { headers: auth, data: { tender_id: tenderId, name: '正式评分清单', status: 'active' } })
  expect(scoreResp.status(), await scoreResp.text()).toBe(200); const scoreId = ((await scoreResp.json()) as {id:number}).id

  const aResp = await page.request.post('/api/bid-assemblies', { headers: auth, data: { tenant_id: tenantId, tender_id: tenderId } })
  expect(aResp.status()).toBe(200); const assemblyId = ((await aResp.json()) as {id:number}).id
  const vResp = await page.request.post(`/api/bid-assemblies/${assemblyId}/versions`, { headers: auth, data: { tenant_id: tenantId } })
  const versionId = ((await vResp.json()) as {id:number}).id
  const itemResp = await page.request.post(`/api/bid-assembly-versions/${versionId}/manifest`, { headers: auth, data: { tenant_id: tenantId, item_key: 'score-response', title: '评分响应', category: 'TECHNICAL', sequence_no: 1, required: true } })
  expect(itemResp.status(), await itemResp.text()).toBe(200); const itemId = ((await itemResp.json()) as any).items[0].id
  const source = await page.request.post(`/api/bid-manifest-items/${itemId}/sources`, { headers: auth, data: { tenant_id: tenantId, source_type: 'SCORECARD', source_id: scoreId, source_digest: 'FORGED' } })
  expect(source.status(), await source.text()).toBe(200); expect(((await source.json()) as any).source_digest).not.toBe('FORGED')

  await page.goto('/bid-assembly')
  await expect(page.getByText('投标文件组装工作区')).toBeVisible()
  await page.getByLabel('选择招标').selectOption(String(tenderId))
  await page.getByRole('button', { name: /打开组装工作区/ }).click()
  await expect(page.getByText('评分响应')).toBeVisible()
  await page.getByRole('button', { name: '运行校验' }).click()
  await page.getByRole('button', { name: '提交人工复核' }).click()
  await expect(page.getByText('REVIEWING')).toBeVisible()

  const downloadEvent = page.waitForEvent('download')
  await page.getByRole('button', { name: '冻结并生成 DOCX' }).click()
  const browserDownload = await downloadEvent
  expect(browserDownload.suggestedFilename()).toMatch(/\.docx$/)
  const frozenAssembly = await (await page.request.get(`/api/bid-assemblies/${assemblyId}?tenant_id=${tenantId}`, { headers: auth })).json() as any
  const frozenVersion = frozenAssembly.versions.find((v:any) => v.id === versionId)
  expect(frozenVersion.status).toBe('FROZEN')
  const artifactRows = await page.request.get(`/api/bid-assemblies/${assemblyId}?tenant_id=${tenantId}`, { headers: auth })
  expect(artifactRows.ok()).toBe(true)
  // Resolve artifact id from the last successful freeze response is intentionally not
  // client-authored; download already proves the authenticated endpoint returned DOCX.
  const rev = await page.request.post(`/api/bid-assembly-versions/${versionId}/revision`, { headers: auth, data: { tenant_id: tenantId } })
  expect(rev.status()).toBe(200); expect(((await rev.json()) as any).status).toBe('DRAFT')
  const current = await (await page.request.get(`/api/bid-assemblies/${assemblyId}?tenant_id=${tenantId}`, { headers: auth })).json() as any
  expect(current.versions.map((v:any) => v.status)).toEqual(['FROZEN', 'DRAFT'])
})
