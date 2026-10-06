/**
 * P2-B9 — 模块化方案编制闭环 E2E（主链路「方案编制」段）
 *
 * 链路：项目作战中心（建项目）──→ 模块化方案编制中心（新增方案模块，未开始 0%）
 *       ──→ 「✦ 套用模板重写」（真实 POST /schemes/rewrite，返回大纲/内容/关键承诺）
 *       ──→ 重写弹窗「标记为已完成」──→ 模块进度 100% + 平均进度重算
 *
 * 覆盖业务主链路「方案编制」段。方案模块按评审标准拆分、进度真实驱动项目完成度，
 * 且重写结果带引擎标注（真实大模型 / 规则化示例）与引用溯源——本用例全程真实
 * UI + 真实 HTTP，不直接构造 SchemeModule 最终态。
 *
 * 纪律：重写走真实 API（无密钥时服务端返回 simulated 示例，属产品既定的降级行为）；
 * 断言重写产物（大纲 / 方案内容 / 引擎标注）真实渲染，而非写死模型输出。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember } from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B9 方案项目 ${STAMP}`
const MODULE = `技术方案 ${STAMP}`
const MODULE2 = `售后服务方案 ${STAMP}`

test.describe.configure({ mode: 'serial' })

async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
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

  test('步骤2：新增方案模块（技术类，初始 0% 未开始）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    await page.getByRole('button', { name: /新增模块/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新增方案模块' })).toBeVisible()
    await fillFormInput(page, '模块名称', MODULE)
    await selectFormOption(page, '模块类别', '技术')
    await fillFormInput(page, '编制进度（%）', '0')
    await page.getByRole('button', { name: '保存' }).click()

    // 模块真实落库：Panel 标题、类别 Tag、0% 未开始
    const panel = page.locator('.panel', { hasText: MODULE })
    await expect(panel).toBeVisible()
    await expect(panel.locator('.tag')).toHaveText('技术')
    await expect(panel.locator('.pct')).toHaveText('0%')
    await expect(panel.getByText('未开始')).toBeVisible()
  })

  test('步骤3：套用模板重写 → 真实返回大纲/内容/引擎标注（非硬编码）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    const panel = page.locator('.panel', { hasText: MODULE })
    await panel.getByRole('button', { name: /套用模板重写/ }).click()

    // 重写弹窗：方案内容 + 引擎标注（真实 API 返回）
    const modal = page.locator('.modal')
    await expect(modal).toBeVisible({ timeout: 30000 })
    await expect(modal.getByText('方案内容')).toBeVisible()
    // 引擎标注（真实大模型 / 规则化示例二选一，均带 note 与生成时间）
    await expect(modal.getByText(/引擎：(真实大模型|规则化示例)/)).toBeVisible()
    // 内容大纲 / 关键量化承诺至少其一真实渲染
    const outline = await modal.getByText('内容大纲').count()
    const keyPoints = await modal.getByText('关键量化承诺').count()
    expect(outline + keyPoints).toBeGreaterThan(0)
    await modal.getByRole('button', { name: '关闭' }).click()
  })

  test('步骤4：重写弹窗「标记为已完成」→ 进度 100% + 平均进度重算', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    const panel = page.locator('.panel', { hasText: MODULE })
    await panel.getByRole('button', { name: /套用模板重写/ }).click()
    const modal = page.locator('.modal')
    await expect(modal).toBeVisible({ timeout: 30000 })
    await modal.getByRole('button', { name: '标记为已完成' }).click()

    // 提示 + 进度真实写库 100%
    await expect(page.locator('.toast.show')).toContainText('已标记完成')
    await expect(page.locator('.panel', { hasText: MODULE }).locator('.pct')).toHaveText('100%')
    await expect(page.locator('.panel', { hasText: MODULE }).getByText('已完成')).toBeVisible()
    // 平均进度重算 100%（仅 1 个模块）
    await expect(page.locator('.sch-link')).toHaveText('100%')
  })

  test('步骤5：新增第二模块 +25% → 平均进度按真实写库重算（50→…）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/schemes')
    await selectProject(page)

    // 新增商务类第二模块（0%）
    await page.getByRole('button', { name: /新增模块/ }).click()
    await fillFormInput(page, '模块名称', MODULE2)
    await selectFormOption(page, '模块类别', '商务')
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.locator('.panel', { hasText: MODULE2 }).locator('.tag')).toHaveText('商务')
    // 平均 (100+0)/2 = 50%
    await expect(page.locator('.sch-link')).toHaveText('50%')

    // 第二模块 +25% → 25%，平均 (100+25)/2 = 63%（向上取整）
    const p2 = page.locator('.panel', { hasText: MODULE2 })
    await p2.getByRole('button', { name: '+25%' }).click()
    await expect(p2.locator('.pct')).toHaveText('25%')
    await expect(page.locator('.sch-link')).toHaveText('63%')
    // 2 个模块计数
    await expect(page.getByText(/2 个模块/)).toBeVisible()
  })
})
