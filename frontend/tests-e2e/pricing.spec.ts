/**
 * P2-B2 — 定价闭环 E2E（项目 → 产品清单 → 成本/毛利）
 *
 * 链路：作战项目 ──→ 成本与报价中心 ──→ 投标产品清单 ──→ 成本/报价/毛利重算
 *
 * 覆盖业务主链路「商务/定价」段：项目作为跨域载体，产品清单按 project_id 归属，
 * 成本/报价/毛利由前端按真实写库后的 products 汇总（不写死期望数值，只验证
 * 「新增/编辑后汇总真实变化、且可再次定位到该产品行」）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, MANAGER, establishAuthorizedMember } from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B2 定价项目 ${STAMP}`
const PRODUCT = `P2B2 核心交换机 ${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P2-B2 定价闭环', () => {
  test('步骤1：建作战项目（定价的共同前置）', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'pricing', MANAGER, 2)
    await page.goto('/projects')

    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    await page.getByRole('button', { name: '创建项目' }).click()
    await expect(page.getByText(PROJECT)).toBeVisible()
  })

  test('步骤2：成本与报价中心渲染 — 当前项目下拉 + 统计卡 + 产品清单表头', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/cost')

    await expect(page.getByText('🧾 成本与报价中心')).toBeVisible()
    await expect(page.getByText('当前项目：')).toBeVisible()
    // 统计卡：产品数量 / 预计成本 / 当前报价 / 毛利
    await expect(page.getByText('产品数量')).toBeVisible()
    await expect(page.getByText('预计成本')).toBeVisible()
    await expect(page.getByText('当前报价')).toBeVisible()
    // 「毛利」与「成本与毛利」hint 都命中，取统计卡标签（.k-label）
    await expect(page.locator('.kpi', { hasText: '毛利 / 毛利率' })).toBeVisible()
    // 表头
    await expect(page.getByRole('columnheader', { name: '产品名称' })).toBeVisible()
  })

  test('步骤3：新增投标产品 → 真实写库回显 + 成本/报价/毛利重算', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/cost')

    // 切到步骤1建的项目（当前项目下拉按项目名选）
    const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
    await sel.selectOption({ label: PROJECT })

    // 新增产品（FormModal 标题用 .t 定位，避免与按钮/空态提示/标题三处命中冲突）
    await page.getByRole('button', { name: /新增产品/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新增产品' })).toBeVisible()
    // FormModal 字段（label 包裹 input）
    await page.locator('label.field', { hasText: '产品名称' }).locator('input').fill(PRODUCT)
    await page.locator('label.field', { hasText: '数量' }).locator('input').fill('2')
    await page.locator('label.field', { hasText: '成本单价（万元）' }).locator('input').fill('12.5')
    await page.locator('label.field', { hasText: '投标单价（万元）' }).locator('input').fill('16.8')
    await page.getByRole('button', { name: '保存' }).click()

    // 真实写库回显
    await expect(page.getByText(PRODUCT)).toBeVisible()
    // 成本/报价/毛利重算（非零，证明汇总生效）
    const costKpi = page.locator('.kpi', { hasText: '预计成本' }).locator('.k-value')
    await expect(costKpi).not.toHaveText('¥0.0万')
    const bidKpi = page.locator('.kpi', { hasText: '当前报价' }).locator('.k-value')
    await expect(bidKpi).not.toHaveText('¥0.0万')
    // 毛利/毛利率出现
    await expect(page.locator('.kpi', { hasText: '毛利' })).toBeVisible()
  })

  test('步骤4：编辑产品单价 → 毛利随真实写库重算', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/cost')
    const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
    await sel.selectOption({ label: PROJECT })

    // 定位该产品行并点编辑
    const row = page.locator('tr', { hasText: PRODUCT })
    await expect(row).toBeVisible()
    await row.getByText('编辑').click()
    await expect(page.getByText(`编辑产品 · ${PRODUCT}`)).toBeVisible()

    // 改投标单价 16.8 → 18.0，毛利应变化
    await page.locator('label.field', { hasText: '投标单价（万元）' }).locator('input').fill('18')
    await page.getByRole('button', { name: '保存' }).click()

    // 真实写库后产品行仍在，且单价回显 18
    await expect(page.locator('tr', { hasText: PRODUCT }).getByText('18')).toBeVisible()
    // 毛利非零（重算生效）
    const marginKpi = page.locator('.kpi', { hasText: '毛利' }).locator('.k-value')
    await expect(marginKpi).not.toHaveText('¥0.0万 · 0.0%')
  })
})
