/**
 * Phase 14.4 之后 · P2-A — 跨作战域业务闭环 E2E
 *
 * 与 P1（单域）不同，本 spec 验证**域与域之间的真实契约**，这条链路单域用例覆盖不到：
 *
 *   招标 ─┬─ 评分卡 + 评分项 ──→ 策略「⚡ 从评分项生成 SWOT」（Scoring → Strategy）
 *        │                            └─ submit → approve（人工批准，红线）
 *        └─ 方案 ← 只能关联**已批准**策略（Strategy → Solution）
 *                 └─ AI 评审 + 评分模拟 → strategy_impact（已批准策略执行预估）
 *
 * 红线校验点：
 *  - 方案的「关联策略」只列已批准策略；本用例先真实走完 submit→approve 才去关联，
 *    不直接构造 approved 最终态。
 *  - 评分模拟页明示「不是最终评分；最终结果仍需人工确认」，不把模拟分当最终分。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件内顺序无关，但用例之间是同一条业务流，故仍用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, navItemExact, createTenderViaUI, fillFormInput, selectFormOption, MEMBER,
  establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const TENDER = `P2A 闭环招标 ${STAMP}`
const CARD = `P2A 评分卡 ${STAMP}`
// 权重 0.5 > HIGH_WEIGHT_THRESHOLD(0.2)，且 UI 不设置 target/current → gap=0 视为已达标
// → 确定性规则落到 strengths（见 backend/strategy.py generate_swot_from_score_card）
const ITEM = `P2A 技术方案 ${STAMP}`
const STRATEGY = `P2A 投标策略 ${STAMP}`
const SOLUTION = `P2A 投标方案 ${STAMP}`
const CHAPTER = `P2A 总体方案 ${STAMP}`
const SECTION = `P2A 架构设计 ${STAMP}`
const CONTENT = `本方案基于既有能力沉淀，覆盖架构、实施与运维全过程。${STAMP}`
const OPERATOR = 'e2e-approver-1'

test.describe.configure({ mode: 'serial' })

test.describe('P2-A 业务闭环', () => {
  test('步骤1：建招标（全链路的共同前置）', async ({ page }) => {
    await establishAuthorizedMember(
      page,
      ['project.read', 'tender.read', 'tender.write', 'strategy.write', 'review.accept', 'solution.write'],
      'closedloop',
    )
    await createTenderViaUI(page, TENDER)
  })

  test('步骤2：评分卡 + 评分项（Scoring 域落库）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '评分拆解中心').click()

    await page.getByRole('button', { name: /新建评分卡/ }).click()
    await expect(page.locator('.t', { hasText: '新建评分卡' })).toBeVisible()
    await fillFormInput(page, '评分卡名称', CARD)
    await selectFormOption(page, '所属招标', TENDER)
    await page.getByRole('button', { name: '创建评分卡' }).click()
    await expect(page.getByText(CARD)).toBeVisible()

    const row = page.locator('tr', { hasText: CARD })
    await expect(row).toBeVisible()
    await row.getByRole('button', { name: '评分项' }).click()
    await expect(page.getByText(/评分项（/)).toBeVisible()

    await page.getByRole('button', { name: /＋ 评分项/ }).click()
    await expect(page.locator('.t', { hasText: '新增评分项' })).toBeVisible()
    await fillFormInput(page, '评分项名称', ITEM)
    await fillFormInput(page, '分值（0-100，如 12 / 4.5 / 22.5）', '50')
    await fillFormInput(page, '满分', '10')
    await page.getByRole('button', { name: '新增评分项' }).click()

    await expect(page.getByText(ITEM)).toBeVisible()
    await expect(page.getByText('加权总分：')).toBeVisible()
  })

  test('步骤3：策略「从评分项生成 SWOT」→ 跨 Scoring/Strategy 契约生效', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItemExact(page, '🧭 投标策略').click()

    await page.getByRole('button', { name: /新建策略/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标策略' })).toBeVisible()
    await fillFormInput(page, '策略名称', STRATEGY)
    await selectFormOption(page, '所属招标', TENDER)
    await page.getByRole('button', { name: '创建策略' }).click()
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('草稿')).toBeVisible()

    // 展开 SWOT → 选步骤2 建的评分卡 → 一键生成
    await page.locator('tr', { hasText: STRATEGY }).getByRole('button', { name: 'SWOT' }).click()
    await expect(page.getByText('SWOT 分析')).toBeVisible()

    // 评分来源下拉：定位「含有该评分卡 option」的 select，避免与页面其他 select 混淆
    const cardSelect = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: CARD }) })
    await cardSelect.selectOption({ label: CARD })
    await page.getByRole('button', { name: /从评分项生成 SWOT/ }).click()

    // 确定性规则：1 个高权重已达标评分项 → 生成 1 条优势
    await expect(page.getByText(/已生成 1 条/)).toBeVisible()
    await expect(page.getByText(ITEM)).toBeVisible()
  })

  test('步骤4：状态机 submit → approve（人工批准，AI 推荐 ≠ 已批准）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItemExact(page, '🧭 投标策略').click()
    await page.locator('tr', { hasText: STRATEGY }).getByRole('button', { name: 'SWOT' }).click()
    await expect(page.getByText('SWOT 分析')).toBeVisible()

    // submit：真实 window.prompt 应答（非绕过）
    page.once('dialog', (d) => { void d.accept(OPERATOR) })
    await page.getByRole('button', { name: /提交评审/ }).click()
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('待评审')).toBeVisible()

    // submit 后面板保持展开，直接 approve
    page.once('dialog', (d) => { void d.accept(OPERATOR) })
    await page.getByRole('button', { name: /人工批准/ }).click()
    await expect(page.locator('tr', { hasText: STRATEGY }).getByText('已批准')).toBeVisible()
  })

  test('步骤5：方案只能关联**已批准**策略 → 跨 Strategy/Solution 契约生效', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()

    await page.getByRole('button', { name: /新建方案/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标方案' })).toBeVisible()
    await fillFormInput(page, '方案名称', SOLUTION)
    await selectFormOption(page, '所属招标', TENDER)
    // 关键：该下拉只列已批准策略；步骤4 已真实批准，故这里能选到 STRATEGY
    await selectFormOption(page, '关联策略（仅已批准）', STRATEGY)
    await page.getByRole('button', { name: '创建方案' }).click()

    await expect(page.getByText(SOLUTION)).toBeVisible()
    // 列表「关联策略」列回显策略名（真实写库 + 真实关联）
    await expect(page.locator('tr', { hasText: SOLUTION }).getByText(STRATEGY)).toBeVisible()
  })

  test('步骤6：方案内容 → AI 评审 → 评分模拟（含已批准策略执行预估，明示非最终分）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()
    await page.locator('tr', { hasText: SOLUTION }).getByRole('button', { name: '进入' }).click()

    // 章节 → 小节 → 内容（ai_draft 版本化）
    await page.getByRole('button', { name: /＋ 章节/ }).click()
    await expect(page.locator('.t', { hasText: '新增章节' })).toBeVisible()
    await fillFormInput(page, '章节标题', CHAPTER)
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText(CHAPTER)).toBeVisible()

    await page.getByRole('button', { name: /＋ 小节/ }).first().click()
    await expect(page.locator('.t', { hasText: '新增小节' })).toBeVisible()
    await fillFormInput(page, '小节标题', SECTION)
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText(SECTION)).toBeVisible()

    await page.getByRole('button', { name: '写内容' }).first().click()
    await expect(page.locator('.t', { hasText: `写内容：${SECTION}` })).toBeVisible()
    await fillFormInput(page, '正文', CONTENT)
    await page.getByRole('button', { name: '写入' }).click()
    await expect(page.getByText('内容已写入（新版本）')).toBeVisible()

    // AI 评审（simulated）
    await page.getByRole('button', { name: /运行评审/ }).click()
    await expect(page.getByText(/mode:simulated/)).toBeVisible()
    await expect(page.getByText('AI 评审完成')).toBeVisible()

    // 评分模拟：因方案关联了已批准策略，应给出 strategy_impact 预估
    await page.getByRole('button', { name: /运行模拟/ }).click()
    await expect(page.getByText('预计得分')).toBeVisible()
    await expect(page.getByText('评分模拟完成')).toBeVisible()

    // 闭环终点：已批准策略执行预估 + 非最终分明示（红线）
    await expect(page.getByText('已批准策略执行预估')).toBeVisible()
    await expect(page.getByText(/不是最终评分/)).toBeVisible()
  })
})
