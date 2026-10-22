/**
 * 006E-R — Project Commander Workspace E2E（CI / Linux）。
 *
 * 本地 NOT EXECUTED：Windows 实测 Playwright worker 内经 globalSetup 起的 backend 进程
 * 收尾后无法退出 → 等满 300s 被强杀 → 整轮 exit 1（详见 isolated.ts 顶部说明）。
 * 故本地跳过，本 spec 仅作为 Linux CI 覆盖提交；执行结果以 CI 真实 runner 为准。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts），与文件名/顺序/workers 无关。
 *
 * 覆盖范围（006D-R → 006E-R）：
 * - canonical 路由 /projects/{projectId}/commander（动态当前项目）
 * - HOME 默认四板块 + 诚实披露
 * - HOME → INTAKE → ANALYSIS 视图切换，projectId 作用域不变
 * - INTAKE / ANALYSIS 仅导航到既有权威工作台（不建第二权威）
 * - advisory 仍仅经 advisory-runs（请求分析建议按钮可见）
 *
 * 【i18n 对齐（ef4cbd2 等，2026-10）】面板标题已去掉开发态英文后缀
 * （作战态势（SITUATION）→ 作战态势），诚实披露文案重写为「不虚构 AI 进度 /
 * 不会伪装成可用 / 不虚构评分或资料就绪状态」。本 spec 按交付文案断言；
 * 面板标题统一用 .panel .t 作用域定位，避免与同名切换按钮 strict 冲突。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN } from './helpers'

/** 面板标题（.panel .t 作用域，避免与视图切换按钮等同名文本 strict 冲突）。 */
function panelTitle(page: import('@playwright/test').Page, title: string) {
  return page.locator('.panel .t', { hasText: title })
}

test.describe('006E-R 项目作战指挥台（HOME / INTAKE / ANALYSIS）', () => {
  test('侧边栏入口可达：HOME 默认四板块 + 诚实披露', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // 006D-R-C1 / 006E-R：导航为 canonical /projects/:projectId/commander（动态当前项目）。
    await expect(navItem(page, '作战指挥台')).toBeVisible()
    await navItem(page, '作战指挥台').click()
    await expect(page).toHaveURL(/\/projects\/\d+\/commander/)

    // HOME 默认四板块齐全（面板标题，i18n 后无英文后缀）。
    await expect(panelTitle(page, '作战态势')).toBeVisible()
    await expect(panelTitle(page, '关注事项')).toBeVisible()
    await expect(panelTitle(page, '下一步行动')).toBeVisible()
    await expect(panelTitle(page, '分析建议')).toBeVisible()

    // 诚实披露（只读投影 / 不建第二 AI 权威 / 不伪造成 ready / 不伪造完整度）。
    await expect(page.getByText(/项目.*只读作战投影/).first()).toBeVisible()
    await expect(page.getByText(/不虚构 AI 进度/)).toBeVisible()
    await expect(page.getByText(/不会伪装成可用/)).toBeVisible()
    await expect(page.getByText(/不虚构评分或资料就绪状态/)).toBeVisible()

    // ADVISORY 存在提交控制。
    await expect(page.getByRole('button', { name: '请求分析建议' })).toBeVisible()
  })

  test('HOME → INTAKE → ANALYSIS 视图切换，projectId 作用域不变', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '作战指挥台').click()
    await expect(page).toHaveURL(/\/projects\/\d+\/commander/)

    // HOME：项目头字段（投标截止 / 里程碑）。
    await expect(page.getByText('投标截止')).toBeVisible()
    await expect(page.getByText('里程碑')).toBeVisible()

    // → INTAKE：仅导航到既有权威工作台，不建第二资料权威。
    await page.getByRole('button', { name: '资料入口' }).click()
    await expect(panelTitle(page, '资料入口')).toBeVisible()
    await expect(page.getByText('招标中心')).toBeVisible()
    await expect(page.getByText('资料中心')).toBeVisible()
    await expect(page.getByText('标书解析')).toBeVisible()
    await expect(page).toHaveURL(/\/projects\/\d+\/commander/)
    await expect(page.getByText(/不判定资料就绪度/)).toBeVisible()

    // → ANALYSIS：连接既有 Tender Analysis 权威，不持有分析确认/评分权威。
    await page.getByRole('button', { name: '分析中心', exact: true }).click()
    await expect(panelTitle(page, '分析中心')).toBeVisible()
    await expect(page.getByRole('link', { name: /商务分析/ })).toBeVisible()
    await expect(page.getByRole('link', { name: /技术分析/ })).toBeVisible()
    await expect(page.getByRole('link', { name: /价格分析/ })).toBeVisible()
    // ANALYSIS 仍 surfaced advisory（仅经 advisory-runs，映射 analysis.suggest）。
    await expect(page.getByText('analysis.suggest')).toBeVisible()
    await expect(page).toHaveURL(/\/projects\/\d+\/commander/)
  })
})
