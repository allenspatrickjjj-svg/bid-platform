/**
 * Phase 32 导航收敛（AM-4 阶段 B）— 关键导航 E2E。
 *
 * 验证：
 *  - 管理员：legacy + canonical 双显（diagnostic / rollback），legacy 路由深链直达仍可用；
 *  - 普通用户：legacy 入口从主导航隐藏，仅 canonical；且 legacy 深链直达不破坏（非破坏性）。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts）。标签明确、无文件名/顺序依赖。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN, MEMBER } from './helpers'

test.describe('Phase 32 导航收敛', () => {
  test('管理员：legacy + canonical 双显，legacy 深链直达仍可用', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // canonical 入口可见且为 SPEC 指定写权威
    await expect(navItem(page, '作战项目')).toBeVisible()
    await expect(navItem(page, '招标作战中心')).toBeVisible()
    await expect(navItem(page, '评分拆解中心')).toBeVisible()
    await expect(navItem(page, '方案工作台')).toBeVisible()

    // legacy 入口对管理员仍可见（diagnostic / rollback）
    await expect(navItem(page, '项目作战中心')).toBeVisible()
    await expect(navItem(page, '招标文件中心')).toBeVisible()
    await expect(navItem(page, '评审与评分中心')).toBeVisible()
    await expect(navItem(page, '模块化方案编制')).toBeVisible()
    await expect(navItem(page, '投标策略中心')).toBeVisible()

    // legacy 路由仍注册 → 深链直达（非破坏性）。
    // 注意：'项目作战中心' 同时出现在侧边栏按钮与 legacy 页面标题，
    // 故断言必须限定到主内容区 .content，避免 strict-mode 歧义。
    await page.goto('/projects')
    await expect(page.locator('.content').getByText('项目作战中心')).toBeVisible()
  })

  test('普通用户：legacy 入口隐藏，仅 canonical；legacy 深链直达不破坏', async ({ page }) => {
    await loginViaUI(page, MEMBER)

    // canonical 入口可见且可达
    await expect(navItem(page, '作战项目')).toBeVisible()
    await navItem(page, '作战项目').click()
    await expect(page.getByText('🎯 投标作战项目')).toBeVisible()

    // legacy 入口从普通用户主导航隐藏（0 重复入口）
    await expect(navItem(page, '项目作战中心')).toHaveCount(0)
    await expect(navItem(page, '招标文件中心')).toHaveCount(0)
    await expect(navItem(page, '评审与评分中心')).toHaveCount(0)
    await expect(navItem(page, '模块化方案编制')).toHaveCount(0)
    await expect(navItem(page, '投标策略中心')).toHaveCount(0)

    // 但 legacy 深链直达仍可用（路由保留，页面/表未删）
    await page.goto('/projects')
    await expect(page.locator('.content').getByText('项目作战中心')).toBeVisible()
  })
})
