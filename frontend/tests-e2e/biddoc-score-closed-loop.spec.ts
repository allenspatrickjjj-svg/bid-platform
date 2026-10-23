/**
 * P2-B4 — 招标文件智能解读 → 项目创建 → 评审评分 跨域闭环 E2E（主链路「分析→评分」段）
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威 = canonical BizProject；招标权威 = canonical Tender；评分权威 =
 * canonical ScoreCard（评分拆解中心 /score-cards）。legacy「解析结果一键写入」
 * （apply_analysis 写 score_items / bid_tasks）对 canonical 项目不可达——集合表
 * 外键锁死 legacy projects.id：
 * - 步骤1 不变：解析预览真实渲染（无文件时规则引擎确定性返回 9 评分项/100 分，
 *   纯读操作，与 canonical 收敛无关）；
 * - 步骤2 由「legacy 一键写入评分点+任务后跳转」改写为「canonical 落库」：
 *   新建 BizProject + Tender（真实 POST /api/tenants/{tid}/projects|tenders），
 *   toast 明示，跳转 /project/{id} 呈现 canonical 身份视图；同时断言 legacy
 *   一键写入入口已停用并给出「评分拆解中心」指引（不静默失败、不写 legacy 集合）；
 * - 步骤3 由「9 评分点落库回显 + 合计 100 分」改写为「/scores legacy 页诚实
 *   空态」：canonical 项目无 legacy score_items（解析结果不再自动落库）→
 *   预计总分 0.0 / 0、暂无评分点提示、无伪造行（绝不把解析预览伪装成落库数据）；
 * - 步骤4 由「legacy 类别过滤 + 标记达标重算」改写为「canonical 评分链路
 *   贯通」：在评分拆解中心基于步骤2 由解析结果创建的招标真实建评分卡并回显
 *   ——canonical 评分生命周期（评分项/加权分/达标标记）由 scoring.spec.ts
 *   覆盖，此处证明「解析 → canonical 招标 → 评分卡」链路真实可达。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember,
} from './helpers'

const PROJECT = '某市智慧城市政务云平台建设项目'   // 规则模拟解析的固定项目名
const STAMP = Date.now()
const CARD = `P2B4 解析评分卡 ${STAMP}`

test.describe.configure({ mode: 'serial' })

/** 在「当前项目」下拉中切到本项目。 */
async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B4 招标解析 → canonical 评分闭环', () => {
  test('步骤1：招标文件中心一键解析 — 项目信息 + 9 评分项/100 分真实返回', async ({ page }) => {
    // 权限面覆盖两步写路径：project.*（canonical 建项目）+ tender.*（canonical 建招标/评分卡）
    await establishAuthorizedMember(
      page, ['project.read', 'project.write', 'tender.read', 'tender.write'],
      'biddoc-score', MANAGER, 2,
    )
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

    // 落库面板出现，且明示 canonical 收敛口径（legacy 一键写入停用）
    const applyPanel = page.locator('.panel', { hasText: '➡️ 落库到项目' })
    await expect(applyPanel).toBeVisible()
    await expect(applyPanel).toContainText('评分落库已收敛至「评分拆解中心」')
  })

  test('步骤2：用解析结果新建 canonical 项目+招标 → 真实落库并跳转身份视图', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/biddoc')
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()
    await expect(page.getByText(/共 9 项 · 合计 100 分/)).toBeVisible()

    // legacy 一键写入入口（apply_analysis 写 score_items/bid_tasks）已停用：
    // 点击后 toast 明示停用原因与 canonical 指引（不静默失败、不写 legacy 集合）
    await page.getByRole('button', { name: /一键写入该项目/ }).click()
    const toast = page.locator('.toast.show')
    await expect(toast).toContainText('评分落库已收敛至「评分拆解中心」')
    await expect(toast).toContainText('本页不再直写项目')

    // canonical 落库：BizProject + Tender（真实 POST，非 inject）
    await page.getByRole('button', { name: /用解析结果新建项目/ }).click()
    await expect(page.locator('.toast.show')).toContainText('已用解析结果创建项目与招标（canonical）')

    // 跳转 /project/{id} → canonical 身份视图（复用 results-closed-loop 实证范式）
    await expect(page.locator('.panel .t', { hasText: '项目驾驶舱' })).toBeVisible()
    const kpiByLabel = (label: string) =>
      page.locator('.kpi', { has: page.locator('.k-label', { hasText: new RegExp(`^${label}$`) }) }).locator('.k-value')
    await expect(kpiByLabel('项目名称')).toHaveText(PROJECT)
    await expect(kpiByLabel('状态')).toHaveText('进行中')
    // 迁移说明可见：legacy 集合明细为空是「迁移中」而非故障，且明示不得虚构
    await expect(page.getByText(/正在向新数据体系迁移/)).toBeVisible()
    // legacy 结果录入面板不渲染（canonical 项目无 legacy 写入口）
    await expect(page.locator('.panel .t', { hasText: '🏁 开标结果' })).toHaveCount(0)
  })

  test('步骤3：/scores 对 canonical 项目诚实空态 — 无 legacy 评分点、不伪造', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/scores')
    await selectProject(page)

    // canonical 项目无 legacy score_items（解析结果不再自动落库）→ 诚实空态
    await expect(page.locator('.sc-ml4')).toContainText('预计总分')
    await expect(page.locator('.sc-txt5')).toHaveText('0.0')
    await expect(page.locator('.sc-ml4')).toContainText('/ 0')
    await expect(page.getByText('该类别下暂无评分点，点击「＋ 新增评分点」添加')).toBeVisible()
    // 解析预览的 9 项不得伪装成落库数据（无任何评分行）
    await expect(page.locator('tbody tr', { hasText: '技术方案' })).toHaveCount(0)
    await expect(page.locator('tbody tr', { hasText: '投标报价' })).toHaveCount(0)
  })

  test('步骤4：canonical 评分链路贯通 — 基于解析创建的招标建评分卡并回显', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '评分拆解中心').click()
    await expect(page.getByText('📊 评分拆解中心')).toBeVisible()

    await page.getByRole('button', { name: /新建评分卡/ }).click()
    // Modal 标题是 span.t（与按钮文本区分，避免 strict 违规）
    await expect(page.locator('.t', { hasText: '新建评分卡' })).toBeVisible()
    await fillFormInput(page, '评分卡名称', CARD)
    // 所属招标下拉含步骤2 由解析结果创建的 canonical 招标（链路贯通证明）
    await selectFormOption(page, '所属招标', PROJECT)
    await page.getByRole('button', { name: '创建评分卡' }).click()

    // 列表回显（真实写库后 reload）
    await expect(page.getByText(CARD)).toBeVisible()
  })
})
