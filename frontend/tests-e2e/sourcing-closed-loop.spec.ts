/**
 * P2-B5 — 产品寻源 → 产品选型 跨域闭环 E2E（主链路「能力匹配→寻源→选型」段）
 *
 * 链路：项目作战中心（建项目）──→ 成本与报价中心（建产品，初始「待寻源」）
 *       ──→ 产品寻源中心（新增指标核对「满足」+ 寻源状态推进 待寻源→寻源中→已选型）
 *       ──→ 产品选型中心（状态贯通：已选型 + 选型评分 + 选择理由）
 *
 * 这是业务主链路（… → 能力匹配 → 产品寻源 → 产品选型 → 成本报价 …）中「寻源→选型」
 * 一段此前零覆盖的跨域闭环。三个页面共享同一份 project dashboard products 数据
 * （GET /projects/{id}/dashboard），寻源中心写入（spec / sourcing_status）真实驱动
 * 选型中心读侧——本用例全程真实 UI + 真实 HTTP，不直接构造 Product/Spec 最终态。
 *
 * Phase 29 RC：选型中心评分数据源未接入 → 评分/理由按状态派生为「待评估 / 已确认选型（评分待接入）」
 * 占位，绝不展示伪造数字。断言其随寻源状态推进而变化，不写死数值来源。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember } from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B5 寻源项目 ${STAMP}`
const PRODUCT = `P2B5 核心交换机 ${STAMP}`
const SPEC = `交换容量 ${STAMP}`

test.describe.configure({ mode: 'serial' })

/** 在「当前项目」下拉中切到本项目（成本/寻源/选型三页同一交互）。 */
async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B5 产品寻源 → 选型闭环', () => {
  test('步骤1：建项目 + 建产品（寻源/选型的共同前置，初始待寻源）', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'sourcing', MANAGER, 2)
    // 建项目
    await page.goto('/projects')
    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    await page.getByRole('button', { name: '创建项目' }).click()
    await expect(page.getByText(PROJECT)).toBeVisible()

    // 成本与报价中心建产品（默认 sourcing_status=待寻源）
    await page.goto('/cost')
    await selectProject(page)
    await page.getByRole('button', { name: /新增产品/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新增产品' })).toBeVisible()
    await fillFormInput(page, '产品名称', PRODUCT)
    await fillFormInput(page, '数量', '2')
    await fillFormInput(page, '成本单价（万元）', '18')
    await fillFormInput(page, '投标单价（万元）', '23.5')
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText(PRODUCT)).toBeVisible()
  })

  test('步骤2：寻源中心渲染 — 产品初始「待寻源」、无指标核对记录', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '产品寻源中心').click()
    await selectProject(page)

    // 产品 Panel 存在，初始状态「待寻源」
    const panel = page.locator('.panel', { hasText: PRODUCT })
    await expect(panel).toBeVisible()
    await expect(panel.locator('.tag.click')).toHaveText(/待寻源/)
    // 无指标 → 提示「暂无指标核对记录」，进度 0%
    await expect(panel.getByText('暂无指标核对记录')).toBeVisible()
    // 已寻源计数 0 / 1
    await expect(page.getByText('已寻源 0 / 1')).toBeVisible()
  })

  test('步骤3：新增指标核对「满足」→ 进度条真实重算', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '产品寻源中心').click()
    await selectProject(page)

    const panel = page.locator('.panel', { hasText: PRODUCT })
    await panel.getByRole('button', { name: /新增指标/ }).click()
    await expect(page.locator('.modal .t', { hasText: `新增指标 · ${PRODUCT}` })).toBeVisible()
    await selectFormOption(page, '指标类型', '技术')
    await fillFormInput(page, '指标名称', SPEC)
    await fillFormInput(page, '招标要求', '≥ 128Tbps')
    await fillFormInput(page, '我方产品参数', '153.6Tbps')
    await selectFormOption(page, '核对结论', '满足')
    await page.getByRole('button', { name: '保存' }).click()

    // 指标真实写库回显：满足 Tag + 进度 100%（1/1 满足）
    await expect(panel.getByText(SPEC)).toBeVisible()
    await expect(panel.locator('td').filter({ hasText: SPEC })).toBeVisible()
    await expect(panel.getByText(/1 项指标 · 满足\/优于 1 · 偏差 0/)).toBeVisible()
    await expect(panel.locator('.pct')).toHaveText('100%')
  })

  test('步骤4：寻源状态推进 待寻源→寻源中→已选型（点击状态 Tag 真实循环）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '产品寻源中心').click()
    await selectProject(page)

    const panel = page.locator('.panel', { hasText: PRODUCT })
    // 待寻源 → 寻源中
    await panel.locator('.tag.click').click()
    await expect(page.locator('.toast.show')).toContainText('寻源中')
    await expect(panel.locator('.tag.click')).toHaveText(/寻源中/)
    // 寻源中 → 已选型
    await panel.locator('.tag.click').click()
    await expect(page.locator('.toast.show')).toContainText('已选型')
    await expect(panel.locator('.tag.click')).toHaveText(/已选型/)
    // 已寻源计数 1 / 1
    await expect(page.getByText('已寻源 1 / 1')).toBeVisible()
  })

  test('步骤5：选型中心贯通 — 已选型 + 评分待接入占位 + 选择理由（跨域读侧验证）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/selection')
    await selectProject(page)

    // 已选型 1 / 1
    await expect(page.getByText('已选型 1 / 1')).toBeVisible()

    // 选型清单：该产品状态「已选型」（行内状态 Tag + 评分占位 Tag 各一）
    const row = page.locator('tr', { hasText: PRODUCT })
    await expect(row).toBeVisible()
    await expect(row.locator('.tag').first()).toHaveText('已选型')
    // Phase 29 RC：无正式评分数据源 → 评分列展示「待评估」，绝不展示伪造数字
    await expect(row.locator('td').nth(4)).toHaveText('待评估')
    // 已选型的选择理由（区别于寻源中「对比中（评分待接入）」/待寻源「待启动」）
    await expect(row.getByText('已确认选型（评分待接入）')).toBeVisible()

    // 评分面板：显式标注数据源未接入（V1.2 候选），无写死权重模型
    await expect(page.getByText(/正式选型评分数据源尚未接入/)).toBeVisible()
  })
})
