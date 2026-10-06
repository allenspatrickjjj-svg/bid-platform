/**
 * P2-B4 — 招标文件智能解读 → 项目创建 → 评审评分 跨域闭环 E2E（主链路「分析→评分」段）
 *
 * 链路：招标文件中心（示例一键解析，规则引擎确定性返回 9 评分项/100 分 + 项目信息）
 *       ──→ 「用解析结果新建项目」（POST /projects + POST /biddoc/apply 落库评分点+任务）
 *       ──→ 评审与评分中心（评分点真实落库：target=90%·max、current=0、合计 100 分）
 *
 * 这是业务主链路（… → 商机 → 分析 → 评分 → 风险 …）中「招标解析→评分」一段的跨域
 * 闭环。解析端点（POST /biddoc/analyze）无文件时走确定性规则模拟（_simulate_analysis），
 * 返回固定 9 项评分（技术 5 / 商务 3 / 价格 1，合计 100 分）——本用例断言这些真实
 * 派生结构，全程真实 UI + 真实 HTTP，不直接构造 ScoreItem/Project 最终态。
 *
 * 落库契约（crud.apply_analysis）：评分项 → ScoreItem(target_score=90%·max, current=0,
 * status=未开始)，仅写新名（幂等）；合计 max=100。ScoreCenter 读侧按 project dashboard
 * scores 渲染并按类别过滤。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, MANAGER, establishAuthorizedMember } from './helpers'

const PROJECT = '某市智慧城市政务云平台建设项目'   // 规则模拟解析的固定项目名

test.describe.configure({ mode: 'serial' })

/** 在「当前项目」下拉中切到本项目。 */
async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B4 招标解析 → 评分闭环', () => {
  test('步骤1：招标文件中心一键解析 — 项目信息 + 9 评分项/100 分真实返回', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'biddoc-score', MANAGER, 2)
    await page.goto('/biddoc')

    // 上传区 + 一键解析（无文件 → 规则引擎确定性示例解析）
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()

    // 项目基本信息面板：规则模拟的固定项目名 / 招标单位
    await expect(page.locator('.panel', { hasText: '项目基本信息' })).toBeVisible()
    await expect(page.getByText(PROJECT)).toBeVisible()

    // 评审评分项解读：共 9 项 · 合计 100 分
    await expect(page.getByText(/共 9 项 · 合计 100 分/)).toBeVisible()
    // 代表性评分项（技术方案 15 分）。「技术方案」也命中任务清单的「技术方案编制」行，
    // 故把行定位收敛到「评审评分项解读」面板内。
    const scorePanel = page.locator('.panel', { hasText: '评审评分项解读' })
    const row = scorePanel.locator('tr', { hasText: '技术方案' })
    await expect(row).toBeVisible()
    await expect(row.getByText('15 分')).toBeVisible()

    // 落库面板出现（写入到已有项目 / 用解析结果新建项目）
    await expect(page.getByText('➡️ 落库到项目')).toBeVisible()
  })

  test('步骤2：用解析结果新建项目 → 评分点+任务落库并跳转作战台', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/biddoc')
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()
    await expect(page.getByText(/共 9 项 · 合计 100 分/)).toBeVisible()

    // 用解析结果新建项目（真实 create project + applyAnalysis）
    await page.getByRole('button', { name: /用解析结果新建项目/ }).click()

    // 落库完成提示：评分点 9 项、任务 7 条
    await expect(page.locator('.toast.show')).toContainText('评分点 9 项', { timeout: 20000 })

    // 跳转到项目作战台（/project/{id}），项目名真实渲染
    await expect(page.locator('.p-title')).toHaveText(PROJECT, { timeout: 20000 })
  })

  test('步骤3：评审与评分中心贯通 — 9 评分点真实落库、合计 100 分', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/scores')
    await selectProject(page)

    // 预计总分 0.0 / 100（9 项 current=0、max 合计 100）。
    // 「预计总分」也命中副标题文案，取工具栏容器 .sc-ml4 精确断言。
    await expect(page.locator('.sc-ml4')).toContainText('预计总分')
    await expect(page.locator('.sc-txt5')).toHaveText('0.0')
    await expect(page.locator('.sc-ml4')).toContainText('/ 100')

    // 评分点真实落库：技术方案 15 分、目标 13.5（90%）、当前 0、未开始可标记达标
    const row = page.locator('tr', { hasText: '技术方案' })
    await expect(row).toBeVisible()
    await expect(row.locator('td').nth(2)).toHaveText('15')      // 满分
    await expect(row.locator('td').nth(3)).toHaveText('13.5')    // 目标分 = 90%·15
    await expect(row.locator('td').nth(4)).toHaveText('0')       // 当前分
    // 类别 Tag 技术
    await expect(row.locator('.tag')).toHaveText('技术')

    // 投标报价（价格类 25 分）也在库
    const price = page.locator('tr', { hasText: '投标报价' })
    await expect(price.locator('.tag')).toHaveText('价格')
    await expect(price.locator('td').nth(2)).toHaveText('25')
  })

  test('步骤4：类别过滤 + 标记达标 → 预计总分真实重算', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/scores')
    await selectProject(page)

    // 「价格」类别过滤：只剩投标报价一行（1 项价格类）
    await page.locator('.panel-h').getByRole('button', { name: '价格', exact: true }).click()
    await expect(page.locator('tr', { hasText: '投标报价' })).toBeVisible()
    await expect(page.locator('tr', { hasText: '技术方案' })).toHaveCount(0)

    // 回「全部」，标记技术方案达标 → current=target=13.5，预计总分重算为 13.5
    await page.locator('.panel-h').getByRole('button', { name: '全部', exact: true }).click()
    const row = page.locator('tr', { hasText: '技术方案' })
    await row.getByText('标记达标').click()
    await expect(page.locator('.toast.show')).toContainText('已标记为达标')

    // 当前分变为 13.5、预计总分重算 13.5 / 100
    await expect(page.locator('tr', { hasText: '技术方案' }).locator('td').nth(4)).toHaveText('13.5')
    await expect(page.locator('.sc-txt5')).toHaveText('13.5')
  })
})
