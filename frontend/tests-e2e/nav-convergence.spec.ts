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
import { loginViaUI, reLogin, navItem, ADMIN, MEMBER } from './helpers'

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

  test('Phase 34.8：/cost 由 /pricing 取代（普通用户隐藏 /cost、深链可达；管理员保留 /cost）', async ({ page }) => {
    // 普通用户：canonical /pricing 可见，legacy /cost 从主导航隐藏
    await loginViaUI(page, MEMBER)
    await expect(navItem(page, '定价与报价工作区')).toHaveCount(1)
    await expect(navItem(page, '成本与报价中心')).toHaveCount(0)

    // 但 /cost 深链直达仍可用：路由已注册、页面已挂载（非 404、未重定向）。
    // 说明：CostCenter 依赖 legacy 项目上下文，无项目时显示加载态；本断言仅验证
    // 路由/页面/legacy 代码/legacy API/legacy 表均保留（deep-link 未被破坏）。
    await page.goto('/cost')
    await expect(page).toHaveURL(/\/cost/)
    await expect(page.locator('.content')).toBeVisible()

    // 管理员：/cost 诊断入口仍保留，与 /pricing 并存
    await reLogin(page, ADMIN)
    await expect(navItem(page, '成本与报价中心')).toHaveCount(1)
    await expect(navItem(page, '定价与报价工作区')).toHaveCount(1)
  })

  test('Phase 35.8：普通用户仅见 canonical 选型，寻源保留；管理员与深链保留 legacy', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await expect(navItem(page, '产品选型工作台')).toHaveCount(1)
    await expect(navItem(page, '产品选型中心')).toHaveCount(0)
    await expect(navItem(page, '产品寻源中心')).toHaveCount(1)

    await page.goto('/selection')
    await expect(page).toHaveURL(/\/selection$/)
    await expect(page.locator('.content')).toBeVisible()

    await reLogin(page, ADMIN)
    await expect(navItem(page, '产品选型工作台')).toHaveCount(1)
    await expect(navItem(page, '产品选型中心')).toHaveCount(1)
    await expect(navItem(page, '产品寻源中心')).toHaveCount(1)
  })
})
