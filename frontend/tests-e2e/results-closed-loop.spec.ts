/**
 * P2-B3 — 投标结果录入 → 结果中心 → 复盘 跨域闭环 E2E（主链路「结果」段）
 *
 * 链路：项目中心（建项目）──→ 项目作战台（🏁 录入开标结果，真实 PUT /projects/{id}/result）
 *       ──→ 项目状态同步为「中标」──→ 项目结果中心（汇总中标 / 中标率 / 中标金额）
 *
 * 这是业务主链路（… → 投标 → 结果 → 复盘 → 知识反馈）中「投标结果」一段唯一未覆盖的
 * 跨域闭环。结果中心本身纯只读（GET /api/results 从 Project + BidResult 汇总），
 * 结果数据只能由 ProjectDashboard 的「录入开标结果」真实写入产生——本用例不直接
 * 构造 BidResult 最终态，全程走真实 UI + 真实 HTTP。
 *
 * 复盘段（RetrospectiveCenter 的飞轮编排 / 人工确认沉淀）已由 P2-B1 覆盖，本用例聚焦
 * 「结果如何产生并流入结果中心」，不重复验证沉淀逻辑。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B3 中标项目 ${STAMP}`
const PURCHASE_UNIT = `采购单位-${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P2-B3 投标结果 → 结果中心闭环', () => {
  test('步骤1：项目中心新建投标项目（结果录入的真实载体）', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'results', MANAGER, 2)
    await page.goto('/projects')

    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新建投标项目' })).toBeVisible()
    await fillFormInput(page, '项目名称', PROJECT)
    await fillFormInput(page, '项目编号', `CODE-${STAMP}`)
    await fillFormInput(page, '招标单位', `招标单位-${STAMP}`)
    await fillFormInput(page, '项目预算（万元）', '500')
    await page.getByRole('button', { name: '创建项目' }).click()

    // 项目出现在列表，初始状态为「进行中」（结果未录入前不得为中标）
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.locator('td').nth(7)).toHaveText('进行中')
  })

  test('步骤2：项目作战台录入开标结果 → 状态同步为「中标」', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/projects')

    // 点项目名进入作战台（真实路由 /project/{id}）
    await page.locator('tr', { hasText: PROJECT }).locator('.proj-name').click()
    await expect(page.locator('.p-title')).toHaveText(PROJECT)

    // 录入开标结果前：不应有「开标结果」结果卡（仅 d.result 存在才渲染）
    await expect(page.locator('.panel .t', { hasText: '🏁 开标结果' })).toHaveCount(0)

    // 打开录入表单
    await page.getByRole('button', { name: /录入开标结果/ }).click()
    await expect(page.locator('.modal .t', { hasText: '录入 / 编辑开标结果' })).toBeVisible()

    // 真实填表：结果=中标、名次、金额、得分、采购单位
    await selectFormOption(page, '投标结果', '中标')
    await fillFormInput(page, '名次', '1')
    await fillFormInput(page, '中标金额（万元）', '486')
    await fillFormInput(page, '最终得分', '92')
    await fillFormInput(page, '采购单位', PURCHASE_UNIT)
    await page.getByRole('button', { name: '保存结果' }).click()

    // 保存提示：开标结果已录入，项目状态同步更新
    await expect(page.locator('.toast.show')).toContainText('开标结果已录入')

    // 结果卡真实渲染：中标 Tag + 名次 + 金额 + 得分 + 采购单位
    const panel = page.locator('.panel', { hasText: '🏁 开标结果' })
    await expect(panel).toBeVisible()
    await expect(panel.locator('.tag')).toHaveText('中标')
    await expect(panel.getByText('第 1 名')).toBeVisible()
    await expect(panel.getByText('¥ 486 万元')).toBeVisible()
    await expect(panel.getByText(`采购单位：${PURCHASE_UNIT}`)).toBeVisible()

    // 项目状态 Tag 同步为「中标」（后端 saveResult 同步 p.status）
    await expect(page.locator('.p-tags .tag').first()).toHaveText('中标')
  })

  test('步骤3：结果中心汇总中标 — 中标计数 / 中标金额 / 中标率正确', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '项目结果中心').click()

    // 统计卡：本 spec 独享临时库仅 1 个项目且已中标。
    // 「中标」label 是「未中标」「中标金额」的子串，hasText 子串匹配会误中三张卡，
    // 故用 .k-label 精确文本定位卡片（StatCard 的 label 容器）。
    const kpiByLabel = (label: string) =>
      page.locator('.kpi', { has: page.locator('.k-label', { hasText: new RegExp(`^${label}$`) }) }).locator('.k-value')
    await expect(kpiByLabel('全部项目')).toHaveText('1')
    await expect(kpiByLabel('中标')).toHaveText('1')
    await expect(kpiByLabel('未中标')).toHaveText('0')
    await expect(kpiByLabel('中标金额')).toContainText('486')

    // 中标率 100%（panel 头部 more 文案）
    await expect(page.locator('.panel .more')).toContainText('中标率 100%')

    // 结果行：中标 Tag、第 1 名、金额、得分、采购单位
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.locator('.tag')).toHaveText('中标')
    await expect(row.getByText('第 1 名')).toBeVisible()
    await expect(row.getByText(PURCHASE_UNIT)).toBeVisible()
  })

  test('步骤4：结果中心「中标」筛选只列中标项目（结果数据贯通的读侧验证）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '项目结果中心').click()

    // 切到「中标」筛选：本 spec 唯一项目应仍可见
    await page.locator('.re-chip', { hasText: '中标' }).first().click()
    await expect(page.locator('tr', { hasText: PROJECT })).toBeVisible()

    // 切到「未中标」筛选：中标项目被过滤，列表为空
    await page.locator('.re-chip', { hasText: '未中标' }).first().click()
    await expect(page.locator('tr', { hasText: PROJECT })).toHaveCount(0)
  })
})
