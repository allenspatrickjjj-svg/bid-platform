/**
 * Phase 14.3 P1-B — Strategy 作战域（StrategyWorkspace /tender-strategies）
 *
 * 真实链路：UI 建招标（前置）→ 投标策略中心新建策略 → 展开 SWOT → 新增 SWOT 条目
 * → 状态机 submit（提交评审）→ approve（人工批准，带操作者 created_by）。
 * 红线：AI 推荐 ≠ 已批准——approve 必须经真实 window.prompt 输入操作者，
 * 不得把 Recommendation 当 Approved、不得直接构造 approved 最终态。
 * window.prompt 用 Playwright dialog 事件真实应答（非绕过）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, createTenderViaUI, fillFormInput, selectFormOption, MEMBER,
  establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const TENDER = `P1B 策略招标 ${STAMP}`
const STRATEGY = `P1B 投标策略 ${STAMP}`
const SWOT_CONTENT = `P1B 优势：本地化服务团队 ${STAMP}`
const OPERATOR = 'e2e-boss-1'

// 仅约束本文件内用例顺序（建策略 → SWOT → 状态机），与跨 spec 隔离无关：
// 跨 spec 隔离由 per-spec 独立 backend + 独立临时 SQLite 保证（Phase 14.4）。
test.describe.configure({ mode: 'serial' })

test.describe('P1-B Strategy', () => {
  test('前置：UI 建招标供策略关联', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'tender.read', 'tender.write', 'strategy.write'], 'strategy')
    await createTenderViaUI(page, TENDER)
  })

  test('投标策略中心渲染：标题 + 新建策略 + 列表表头', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    // 侧边栏有「投标策略」（/tender-strategies）与「投标策略中心」（/strategy）两个相似项，精确匹配前者
    await page.locator('.sidebar').getByRole('button', { name: '🧭 投标策略', exact: true }).click()
    await expect(page.getByText('🧭 投标策略中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建策略/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '策略名称' })).toBeVisible()
  })

  test('新建策略 → 真实写库并在列表回显（初始 draft）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await page.locator('.sidebar').getByRole('button', { name: '🧭 投标策略', exact: true }).click()

    await page.getByRole('button', { name: /新建策略/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标策略' })).toBeVisible()

    await fillFormInput(page, '策略名称', STRATEGY)
    await selectFormOption(page, '所属招标', TENDER)
    await page.getByRole('button', { name: '创建策略' }).click()

    // 列表回显，初始状态 draft（草稿）
    await expect(page.getByText(STRATEGY)).toBeVisible()
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('草稿')).toBeVisible()
  })

  test('展开 SWOT → 新增优势条目 → 面板计数更新', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await page.locator('.sidebar').getByRole('button', { name: '🧭 投标策略', exact: true }).click()

    // 展开目标策略 SWOT
    await page.locator('tr', { hasText: STRATEGY }).getByRole('button', { name: 'SWOT' }).click()
    await expect(page.getByText('SWOT 分析')).toBeVisible()

    // 新增优势条目（SWOT 区「优势」行的＋新增）
    const strengthRow = page.locator('div', { hasText: /^优势/ }).filter({ has: page.getByRole('button', { name: /＋ 新增/ }) }).first()
    await strengthRow.getByRole('button', { name: /＋ 新增/ }).click()
    await expect(page.locator('.t', { hasText: '新增优势' })).toBeVisible()
    await fillFormInput(page, '描述', SWOT_CONTENT)
    await page.getByRole('button', { name: '保存' }).click()

    await expect(page.getByText(SWOT_CONTENT)).toBeVisible()
  })

  test('状态机：submit 提交评审 → approve 人工批准（真实 prompt 操作者）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await page.locator('.sidebar').getByRole('button', { name: '🧭 投标策略', exact: true }).click()
    // 展开目标策略 SWOT（按钮文本：未展开=SWOT，展开=收起）
    await page.locator('tr', { hasText: STRATEGY }).getByRole('button', { name: 'SWOT' }).click()
    await expect(page.getByText('SWOT 分析')).toBeVisible()

    // submit：window.prompt 输入操作者（真实 dialog 应答，非绕过）
    page.once('dialog', (d) => { void d.accept(OPERATOR) })
    await page.getByRole('button', { name: /提交评审/ }).click()
    // 提交后状态变「待评审」（真实状态机，版本快照 append-only）
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('待评审')).toBeVisible()

    // submit 后 SWOT 面板保持展开（按钮已变「收起」），无需重新展开，直接 approve。
    // approve：window.prompt 输入操作者 created_by（红线：AI 推荐 ≠ 已批准）。
    page.once('dialog', (d) => { void d.accept(OPERATOR) })
    await page.getByRole('button', { name: /人工批准/ }).click()

    // 批准后状态变「已批准」（created_by 真实落库，AI 推荐 ≠ 已批准）
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('已批准')).toBeVisible()
  })

  // Phase 16.2 项5 — 能力匹配（Phase 12.4 企业能力 → 策略消费面）
  // 真实 HTTP 加载企业能力并展示「事实 / AI 推断」计数；空库边界下两计数均为 0，
  // 「从企业能力生成优势」按钮可见（真实消费入口）。不构造能力数据（创建属管理入口，
  // 已由后端 test_capability_api 覆盖）；红线：AI 推断不作为企业事实被采纳。
  test('能力匹配：SWOT 面板加载企业能力计数 + 生成优势入口可见', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await page.locator('.sidebar').getByRole('button', { name: '🧭 投标策略', exact: true }).click()
    await page.locator('tr', { hasText: STRATEGY }).getByRole('button', { name: 'SWOT' }).click()
    await expect(page.getByText('SWOT 分析')).toBeVisible()

    // 能力匹配消费入口（真实按钮）
    await expect(page.getByRole('button', { name: /从企业能力生成优势/ })).toBeVisible()
    // 「企业能力：事实 X / AI 推断 Y（推断不作为企业事实）」计数行（真实 HTTP 加载；
    // 本 spec 空库边界 → 事实 0 / 推断 0，证明加载链路真实而非硬编码文案）
    await expect(page.getByText(/企业能力：事实\s*0\s*\/\s*AI 推断\s*0/)).toBeVisible()
  })
})
