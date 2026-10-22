/**
 * Phase 16.2 项5 — 风险闭环（ProjectCenter → Home 风险雷达）
 *
 * 真实链路：项目作战中心新建项目并设风险等级=高 → 项目列表「风险」列回显「高」
 * → 首页总指挥台「投标风险雷达」真实回显该高风险项目（跨页数据回流）。
 *
 * 覆盖业务主链路「风险」段：风险是项目的属性（Project.risk_level），
 * 首页风险雷达由后端按 risk_level ∈ {高,中} 聚合，此前首页零独立浏览器 E2E。
 *
 * 真实 UI 写、真实 HTTP，临时 SQLite，不构造最终态。per-spec 隔离（Phase 14.4）。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, selectFormOption, ADMIN } from './helpers'

const STAMP = Date.now()
const PROJECT = `P16 高风险项目 ${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P16 风险闭环', () => {
  test('前置：项目中心新建项目并设风险等级=高', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    // 「项目作战中心」为 REPLACED legacy 入口，侧边栏默认隐藏（e42daa4）；
    // 本 spec 测试 ProjectCenter 页面本身（路由保留，非破坏性）→ 深链直达。
    await page.goto('/projects')

    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    // 风险等级下拉（FormModal select，默认「低」→ 改「高」）
    await selectFormOption(page, '风险等级', '高')
    await page.getByRole('button', { name: '创建项目' }).click()

    // 列表回显 + 风险列显示「高」（项目名含「高」，
    // 用 exact 精确命中 <span class="tag red">高</span>，避免与项目名两处命中）
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.getByText('高', { exact: true })).toBeVisible()
  })

  test('项目中心风险列真实回显「高」', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await page.goto('/projects')
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.getByText('高', { exact: true })).toBeVisible()
  })

  test('首页总指挥台「投标风险雷达」回显该高风险项目', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '首页总指挥台').click()

    // 风险雷达面板标题 + 高风险项目名真实回显（后端按 risk_level 聚合）
    await expect(page.getByText('投标风险雷达')).toBeVisible()
    // 雷达项 .risk-item 内含项目名（区别于左侧项目作战列表行）
    await expect(page.locator('.risk-item', { hasText: PROJECT })).toBeVisible()
  })
})
