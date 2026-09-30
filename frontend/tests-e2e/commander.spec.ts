/**
 * 006D-R — Project Commander Workspace E2E（CI / Linux）。
 *
 * 本地 NOT EXECUTED：Windows 实测 Playwright worker 内经 globalSetup 起的 backend 进程
 * 收尾后无法退出 → 等满 300s 被强杀 → 整轮 exit 1（详见 isolated.ts 顶部说明）。
 * 故本地跳过，本 spec 仅作为 Linux CI 覆盖提交；执行结果以 CI 真实 runner 为准。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts），与文件名/顺序/workers 无关。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN } from './helpers'

test.describe('006D-R 项目作战指挥台', () => {
  test('侧边栏「作战指挥台」入口可达，四板块 + 诚实披露渲染', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // 006D-R-C1 §4/§5：导航为 canonical /projects/:projectId/commander（动态当前项目），不再用 legacy /project/:id/commander。
    await expect(navItem(page, '作战指挥台')).toBeVisible()
    await navItem(page, '作战指挥台').click()
    await expect(page).toHaveURL(/\/projects\/\d+\/commander/)

    // §7：四板块齐全。
    await expect(page.getByText('作战态势（SITUATION）')).toBeVisible()
    await expect(page.getByText('关注事项（ATTENTION）')).toBeVisible()
    await expect(page.getByText('下一步行动（NEXT ACTIONS）')).toBeVisible()
    await expect(page.getByText('分析建议（ADVISORY）')).toBeVisible()

    // §6/§9：诚实披露（只读投影 / 不建第二 AI 权威 / 不伪造成 ready）。
    await expect(page.getByText('只读作战投影')).toBeVisible()
    await expect(page.getByText('不建第二 AI 权威')).toBeVisible()
    await expect(page.getByText('不伪造成 ready')).toBeVisible()

    // §14：ADVISORY 存在提交控制（无通用执行按钮由单元/E2E 共同守护）。
    await expect(page.getByRole('button', { name: '请求分析建议' })).toBeVisible()
  })
})
