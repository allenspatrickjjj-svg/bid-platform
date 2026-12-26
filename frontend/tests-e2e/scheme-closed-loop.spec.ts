/**
 * P2-B9 — 模块化方案编制闭环 E2E（主链路「方案编制」段）
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威 = canonical BizProject；legacy 方案模块集合表
 * （scheme_modules）外键锁死 legacy projects.id：
 * - 步骤1 不变：canonical 建项目可用；编制中心初始空态真实呈现；
 * - 步骤2 由「模块真实落库」改写为「写闸」断言：canonical 项目下新增模块
 *   被 409 LEGACY_PROJECT_CANONICAL 闸拦截（#561），前端 toast 给出
 *   「作战项目」页指引（#563），弹窗保持打开可重试，平均进度保持 0%；
 * - 原步骤3-5（套用模板重写 / 标记完成 / +25% 进度 / 平均进度重算）的
 *   legacy 模块生命周期对 canonical 项目已不可达（模块无法落库），
 *   合并为步骤3「空态契约」断言：无模块 Panel、批量重写禁用、计数与
 *   平均进度如实为 0——不伪造模块、不伪造进度。模块生命周期本身的
 *   回归由后端套件与方案重写单测覆盖（不依赖 canonical 项目直写）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember } from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B9 方案项目 ${STAMP}`
const MODULE = `技术方案 ${STAMP}`

test.describe.configure({ mode: 'serial' })

async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B9 模块化方案编制闭环', () => {
  test('步骤1：建项目（方案模块归属载体）+ 编制中心初始空态', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'scheme', MANAGER, 2)
    await page.goto('/projects')
    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    await page.getByRole('button', { name: '创建项目' }).click()
    await expect(page.getByText(PROJECT)).toBeVisible()

    // 编制中心：切到本项目，初始「暂无方案模块」
    await page.goto('/schemes')
    await selectProject(page)
    await expect(page.getByText('暂无方案模块')).toBeVisible()
    // 平均进度 0%
    await expect(page.locator('.sch-link')).toHaveText('0%')
  })

  test('步骤2：canonical 项目下新增方案模块 → 409 写闸 + toast 指引 + 弹窗可重试', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    await page.getByRole('button', { name: /新增模块/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新增方案模块' })).toBeVisible()
    await fillFormInput(page, '模块名称', MODULE)
    await selectFormOption(page, '模块类别', '技术')
    await fillFormInput(page, '编制进度（%）', '0')
    await page.getByRole('button', { name: '保存' }).click()

    // 写闸（#561 + #563）：legacy 方案模块不可挂 canonical 项目 → 409，
    // 前端 toast 可见地给出失败原因与「作战项目」页指引（不再静默失败）
    const toast = page.locator('.toast.show')
    await expect(toast).toContainText('新增方案模块失败')
    await expect(toast).toContainText('409')
    await expect(toast).toContainText('canonical BizProject')
    await expect(toast).toContainText('作战项目')

    // 失败后弹窗保持打开（#563 契约：不关弹窗，便于修正后重试）；模块未落库
    await expect(page.locator('.modal .t', { hasText: '新增方案模块' })).toBeVisible()
    await expect(page.locator('.panel', { hasText: MODULE })).toHaveCount(0)
    // 平均进度保持 0%（无模块 → 0，不伪造）
    await expect(page.locator('.sch-link')).toHaveText('0%')

    // 关闭弹窗，进入步骤3 的空态契约断言
    await page.getByRole('button', { name: '取消' }).click()
  })

  test('步骤3：canonical 项目下编制中心空态契约 — 无模块、批量重写禁用、计数为 0', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    // 真实空态提示（步骤2 的写被闸拦截，未落库 → 空态必须如实呈现）
    await expect(page.getByText('暂无方案模块，点击「＋ 新增模块」按评审标准拆分')).toBeVisible()
    // 无任何模块 Panel（原步骤3-5 的模块生命周期对 canonical 项目不可达，不伪造）
    await expect(page.locator('.panel', { hasText: MODULE })).toHaveCount(0)
    await expect(page.locator('.grid-3 .panel')).toHaveCount(0)
    // 模块计数与平均进度如实为 0
    await expect(page.getByText('0 个模块 · 平均进度')).toBeVisible()
    await expect(page.locator('.sch-link')).toHaveText('0%')
    // 无模块 → 批量重写按钮禁用（无可重写对象，不进入不可达的 AI 重写链）
    await expect(page.getByRole('button', { name: /套用模板批量重写/ })).toBeDisabled()
  })
})
