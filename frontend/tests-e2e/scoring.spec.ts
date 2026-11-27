/**
 * Phase 14.3 P1-A — Scoring 作战域（ScoringWorkspace /score-cards）
 *
 * 真实链路：UI 建招标（前置）→ 评分拆解中心新建评分卡（关联该招标）
 * → 展开评分项 → 新增评分项 → 加权分统计更新。
 * 真实 HTTP + Identity/Tenant/RBAC，临时 SQLite，AI 不设密钥（simulated）。
 * 评分卡新建走真实 UI（非 inject），不构造最终态。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, createTenderViaUI, fillFormInput, selectFormOption, MEMBER,
  establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const TENDER = `P1A 评分招标 ${STAMP}`
const CARD = `P1A 评分卡 ${STAMP}`
const ITEM = `P1A 技术方案 ${STAMP}`

// 仅约束本文件内用例顺序（建卡依赖前文建的招标），与跨 spec 隔离无关：
// 跨 spec 隔离由 per-spec 独立 backend + 独立临时 SQLite 保证（Phase 14.4）。
test.describe.configure({ mode: 'serial' })

test.describe('P1-A Scoring', () => {
  test('前置：UI 建招标供评分卡关联', async ({ page }) => {
    await establishAuthorizedMember(page, ['tender.read', 'tender.write'], 'scoring')
    await createTenderViaUI(page, TENDER)
  })

  test('评分拆解中心渲染：标题 + 新建评分卡 + 列表表头', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '评分拆解中心').click()
    await expect(page.getByText('📊 评分拆解中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建评分卡/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '评分卡名称' })).toBeVisible()
  })

  test('新建评分卡 → 真实写库并在列表回显', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '评分拆解中心').click()

    await page.getByRole('button', { name: /新建评分卡/ }).click()
    // Modal 标题是 span.t（与按钮文本区分，避免 strict 违规）
    await expect(page.locator('.t', { hasText: '新建评分卡' })).toBeVisible()

    await fillFormInput(page, '评分卡名称', CARD)
    await selectFormOption(page, '所属招标', TENDER)
    await page.getByRole('button', { name: '创建评分卡' }).click()

    // 列表回显（真实写库后 reload）
    await expect(page.getByText(CARD)).toBeVisible()
  })

  test('评分卡展开评分项 → 新增评分项 → 加权分统计出现', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '评分拆解中心').click()

    // 新 page：先等评分卡列表加载出目标卡行（真实写库数据），再展开
    const row = page.locator('tr', { hasText: CARD })
    await expect(row).toBeVisible()
    await row.getByRole('button', { name: '评分项' }).click()
    await expect(page.getByText(/评分项（/)).toBeVisible()

    // 新增评分项
    await page.getByRole('button', { name: /＋ 评分项/ }).click()
    await expect(page.locator('.t', { hasText: '新增评分项' })).toBeVisible()
    await fillFormInput(page, '评分项名称', ITEM)
    await fillFormInput(page, '分值（0-100，如 12 / 4.5 / 22.5）', '50')
    await fillFormInput(page, '满分', '10')
    await page.getByRole('button', { name: '新增评分项' }).click()

    // 评分项回显 + 加权总分区出现
    await expect(page.getByText(ITEM)).toBeVisible()
    await expect(page.getByText('加权总分：')).toBeVisible()
  })
})
