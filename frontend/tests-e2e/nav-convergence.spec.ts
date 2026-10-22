/**
 * Phase 32 导航收敛（AM-4 阶段 B）— 关键导航 E2E。
 *
 * 契约（以 e42daa4 交付口径 2026-10-20 为准，覆盖原「管理员双显」旧策略）：
 *  - legacy 入口对【所有角色】默认隐藏：canonical 交付库里 legacy 页读 legacy 表
 *    （对 canonical 数据为空/降级），常驻主导航会被误认为功能故障；
 *  - 路由与页面全部保留，deep-link 任何角色可用（非破坏性）；
 *  - 管理员专属「legacy」诊断开关（侧边栏底部 .legacy-nav-toggle，localStorage
 *    bid.legacyNav）开启后 legacy + canonical 双显（diagnostic / rollback）；
 *  - 普通用户恒定隐藏 legacy，仅 canonical。
 *
 * 隔离：每 spec 独享 backend（见 isolated.ts）。标签明确、无文件名/顺序依赖。
 */
import { test, expect } from './isolated'
import { loginViaUI, reLogin, navItem, ADMIN, MEMBER } from './helpers'

test.describe('Phase 32 导航收敛', () => {
  test('管理员默认：仅 canonical 可见，legacy 一律隐藏（诊断默认关闭）', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // canonical 入口可见且为 SPEC 指定写权威
    await expect(navItem(page, '作战项目')).toBeVisible()
    await expect(navItem(page, '招标作战中心')).toBeVisible()
    await expect(navItem(page, '评分拆解中心')).toBeVisible()
    await expect(navItem(page, '方案工作台')).toBeVisible()

    // legacy 入口默认一律隐藏（e42daa4：管理员也不再默认双显）
    await expect(navItem(page, '项目作战中心')).toHaveCount(0)
    await expect(navItem(page, '招标文件中心')).toHaveCount(0)
    await expect(navItem(page, '评审与评分中心')).toHaveCount(0)
    await expect(navItem(page, '模块化方案编制')).toHaveCount(0)
    await expect(navItem(page, '投标策略中心')).toHaveCount(0)

    // legacy 路由仍注册 → 深链直达（非破坏性）。
    // 注意：'项目作战中心' 同时出现在侧边栏按钮与 legacy 页面标题，
    // 故断言必须限定到主内容区 .content，避免 strict-mode 歧义。
    await page.goto('/projects')
    await expect(page.locator('.content').getByText('项目作战中心')).toBeVisible()
  })

  test('管理员开启 legacy 诊断开关后：legacy + canonical 双显（diagnostic / rollback）', async ({ page }) => {
    await loginViaUI(page, ADMIN)

    // 管理员专用诊断开关（侧边栏底部按钮，状态持久化 localStorage bid.legacyNav）
    await page.locator('.legacy-nav-toggle').click()

    // canonical 入口不受影响
    await expect(navItem(page, '作战项目')).toBeVisible()
    await expect(navItem(page, '招标作战中心')).toBeVisible()

    // legacy 入口对管理员可见（diagnostic / rollback）
    await expect(navItem(page, '项目作战中心')).toBeVisible()
    await expect(navItem(page, '招标文件中心')).toBeVisible()
    await expect(navItem(page, '评审与评分中心')).toBeVisible()
    await expect(navItem(page, '模块化方案编制')).toBeVisible()
    await expect(navItem(page, '投标策略中心')).toBeVisible()

    // 再次点击可关闭（开关语义可逆，避免一次性状态污染后续导航）
    await page.locator('.legacy-nav-toggle').click()
    await expect(navItem(page, '项目作战中心')).toHaveCount(0)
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

    // 普通用户无诊断开关（非管理员恒定隐藏）
    await expect(page.locator('.legacy-nav-toggle')).toHaveCount(0)

    // 但 legacy 深链直达仍可用（路由保留，页面/表未删）
    await page.goto('/projects')
    await expect(page.locator('.content').getByText('项目作战中心')).toBeVisible()
  })

  test('Phase 34.8：/cost 由 /pricing 取代（普通用户隐藏 /cost、深链可达；管理员默认隐藏，开开关可见）', async ({ page }) => {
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

    // 管理员：/cost 诊断入口默认也隐藏（e42daa4），开启诊断开关后与 /pricing 并存
    await reLogin(page, ADMIN)
    await expect(navItem(page, '成本与报价中心')).toHaveCount(0)
    await page.locator('.legacy-nav-toggle').click()
    await expect(navItem(page, '成本与报价中心')).toHaveCount(1)
    await expect(navItem(page, '定价与报价工作区')).toHaveCount(1)
  })

  test('Phase 35.8：普通用户仅见 canonical 选型，寻源保留；管理员默认隐藏 legacy，开开关可见', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await expect(navItem(page, '产品选型工作台')).toHaveCount(1)
    await expect(navItem(page, '产品选型中心')).toHaveCount(0)
    await expect(navItem(page, '产品寻源中心')).toHaveCount(1)

    await page.goto('/selection')
    await expect(page).toHaveURL(/\/selection$/)
    await expect(page.locator('.content')).toBeVisible()

    await reLogin(page, ADMIN)
    await expect(navItem(page, '产品选型工作台')).toHaveCount(1)
    await expect(navItem(page, '产品选型中心')).toHaveCount(0)
    await page.locator('.legacy-nav-toggle').click()
    await expect(navItem(page, '产品选型工作台')).toHaveCount(1)
    await expect(navItem(page, '产品选型中心')).toHaveCount(1)
    await expect(navItem(page, '产品寻源中心')).toHaveCount(1)
  })
})
