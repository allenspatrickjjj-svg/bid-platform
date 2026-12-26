/**
 * P2-B2 — 定价闭环 E2E（项目 → 产品清单 → 成本/毛利）
 *
 * 链路：作战项目 ──→ 成本与报价中心 ──→ 投标产品清单 ──→ 成本/报价/毛利重算
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威已收敛为 canonical BizProject（/projects 建项即 canonical），
 * 而 legacy 产品集合表（products）外键锁死 legacy projects.id：
 * - 步骤1/2 不变：canonical 建项目可用；成本中心读侧真实渲染（读收敛）；
 * - 步骤3 由「产品真实落库」改写为「写闸」断言：canonical 项目下新增产品
 *   被 409 LEGACY_PROJECT_CANONICAL 闸拦截（#561），前端 toast 给出
 *   「作战项目」页指引（#563），弹窗保持打开可重试——原 legacy 直写路径
 *   对 canonical 项目已按设计关闭，不再断言落库回显；
 * - 步骤4 由「编辑产品 → 毛利重算」改写为「空态不伪造」断言：产品清单与
 *   KPI 呈现真实空态（0 条 / ¥0.0万），不得出现伪造行或伪造汇总；
 *   成本/报价/毛利重算逻辑本身由前端单测（cost 汇总纯函数）覆盖。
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

  test('步骤3：canonical 项目下新增产品 → 409 写闸 + toast 指引 + 弹窗可重试', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/cost')

    // 切到步骤1建的项目（当前项目下拉按项目名选）
    const sel = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: PROJECT }) })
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

    // 写闸（#561 + #563）：legacy 产品集合不可挂 canonical 项目 → 409，
    // 前端 toast 可见地给出失败原因与「作战项目」页指引（不再静默失败）。
    // toast 仅展示 2.6s，故点击后立即断言（Playwright expect 自动重试）。
    const toast = page.locator('.toast.show')
    await expect(toast).toContainText('新增产品失败')
    await expect(toast).toContainText('409')
    await expect(toast).toContainText('canonical BizProject')
    await expect(toast).toContainText('作战项目')

    // 失败后弹窗保持打开（#563 契约：不关弹窗，便于修正后重试）；产品未落库
    await expect(page.locator('.modal .t', { hasText: '新增产品' })).toBeVisible()
    await expect(page.getByText(PRODUCT)).toHaveCount(0)

    // 关闭弹窗，进入步骤4 的空态断言
    await page.getByRole('button', { name: '取消' }).click()
  })

  test('步骤4：canonical 项目下产品清单真实空态 — 无伪造行、KPI 全零、读入口仍在', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/cost')
    const sel = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: PROJECT }) })
    await sel.selectOption({ label: PROJECT })

    // 真实空态提示行（产品写被闸拦截，未落库 → 空态必须如实呈现）
    await expect(page.getByText('暂无产品记录，可点击「＋ 新增产品」或「导入标准表格」')).toBeVisible()
    // 无任何产品数据行（EmptyRow 是 colSpan 提示行，不含产品名）
    await expect(page.locator('tbody tr', { hasText: PRODUCT })).toHaveCount(0)
    // KPI 真实为空态零值（汇总逻辑生效但无数据 → 0，绝不伪造非零）
    await expect(page.locator('.kpi', { hasText: '产品数量' }).locator('.k-value')).toHaveText('0')
    await expect(page.locator('.kpi', { hasText: '预计成本' }).locator('.k-value')).toHaveText('¥0.0万')
    await expect(page.locator('.kpi', { hasText: '当前报价' }).locator('.k-value')).toHaveText('¥0.0万')
    await expect(page.locator('.kpi', { hasText: '毛利 / 毛利率' }).locator('.k-value')).toHaveText('¥0.0万 · 0.0%')
    // 读侧入口仍在（导出/导入按钮可点，项目下拉可切——读收敛不受写闸影响）
    await expect(page.getByRole('button', { name: /导出清单/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /导入标准表格/ })).toBeVisible()
  })
})
