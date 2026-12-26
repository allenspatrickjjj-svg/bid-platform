/**
 * P2-B5 — 产品寻源 → 产品选型 跨域闭环 E2E（主链路「能力匹配→寻源→选型」段）
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威 = canonical BizProject；legacy 产品集合表（products）外键
 * 锁死 legacy projects.id，寻源/选型三页共享的 project dashboard products
 * 数据对 canonical 项目返回空集合（后端 canonical_note 明示、不伪造行）：
 * - 步骤1 由「建项目 + 建产品」改写为「建项目 + 产品写闸」：新增产品被
 *   409 LEGACY_PROJECT_CANONICAL 闸拦截（#561），前端 toast 给出
 *   「作战项目」页指引（#563），弹窗保持打开可重试，无产品行；
 * - 步骤2 由「产品初始待寻源 + 指标核对」改写为「寻源中心空态契约」：
 *   产品写被闸拦截 → 寻源中心如实呈现「该项目暂无产品」与「已寻源 0 / 0」，
 *   不伪造产品 Panel / 指标 / 进度；
 * - 原步骤3-5（新增指标 / 寻源状态推进 / 选型中心贯通）的 legacy 寻源
 *   生命周期对 canonical 项目不可达（无产品可寻源），合并为步骤3
 *   「选型中心空态 + 评分占位契约」：已选型 0 / 0、无产品行、评分面板
 *   明示数据源未接入（Phase 29 RC 口径：不展示伪造评分）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, MANAGER, establishAuthorizedMember } from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B5 寻源项目 ${STAMP}`
const PRODUCT = `P2B5 核心交换机 ${STAMP}`

test.describe.configure({ mode: 'serial' })

/** 在「当前项目」下拉中切到本项目（成本/寻源/选型三页同一交互）。 */
async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B5 产品寻源 → 选型闭环', () => {
  test('步骤1：建项目 + 产品写闸 — canonical 项目下新增产品被 409 拦截并 toast 指引', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'sourcing', MANAGER, 2)
    // 建项目（canonical BizProject）
    await page.goto('/projects')
    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    await page.getByRole('button', { name: '创建项目' }).click()
    await expect(page.getByText(PROJECT)).toBeVisible()

    // 成本与报价中心新增产品（默认 sourcing_status=待寻源）→ 被写闸拦截
    await page.goto('/cost')
    await selectProject(page)
    await page.getByRole('button', { name: /新增产品/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新增产品' })).toBeVisible()
    await fillFormInput(page, '产品名称', PRODUCT)
    await fillFormInput(page, '数量', '2')
    await fillFormInput(page, '成本单价（万元）', '18')
    await fillFormInput(page, '投标单价（万元）', '23.5')
    await page.getByRole('button', { name: '保存' }).click()

    // 写闸（#561 + #563）：legacy 产品集合不可挂 canonical 项目 → 409，
    // 前端 toast 可见地给出失败原因与「作战项目」页指引（不再静默失败）
    const toast = page.locator('.toast.show')
    await expect(toast).toContainText('新增产品失败')
    await expect(toast).toContainText('409')
    await expect(toast).toContainText('canonical BizProject')
    await expect(toast).toContainText('作战项目')

    // 失败后弹窗保持打开（#563 契约：不关弹窗，便于修正后重试）；产品未落库
    await expect(page.locator('.modal .t', { hasText: '新增产品' })).toBeVisible()
    await expect(page.getByText(PRODUCT)).toHaveCount(0)
    await page.getByRole('button', { name: '取消' }).click()
  })

  test('步骤2：寻源中心空态契约 — 无产品 Panel、如实提示先建产品、已寻源 0 / 0', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '产品寻源中心').click()
    await selectProject(page)

    // 真实空态提示（产品写被闸拦截，未落库 → 空态必须如实呈现）
    await expect(page.getByText('该项目暂无产品，请先在「成本与报价中心」新增或导入产品')).toBeVisible()
    // 无任何产品 Panel（原步骤2-4 的产品/指标寻源生命周期对 canonical 项目不可达）
    await expect(page.locator('.grid-2 .panel', { hasText: PRODUCT })).toHaveCount(0)
    // 已寻源计数 0 / 0（无产品 → 0，不伪造）
    await expect(page.getByText('已寻源 0 / 0')).toBeVisible()
  })

  test('步骤3：选型中心空态 + 评分占位契约 — 已选型 0 / 0、无产品行、不展示伪造评分', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/selection')
    await selectProject(page)

    // 已选型 0 / 0
    await expect(page.getByText('已选型 0 / 0')).toBeVisible()
    // 选型清单无产品行
    await expect(page.locator('tr', { hasText: PRODUCT })).toHaveCount(0)

    // Phase 29 RC 口径：无正式评分数据源 → 明示未接入，绝不展示伪造评分
    await expect(page.getByText(/正式选型评分数据源尚未接入/)).toBeVisible()
  })
})
