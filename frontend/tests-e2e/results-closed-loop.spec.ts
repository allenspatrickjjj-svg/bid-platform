/**
 * P2-B3 — 投标结果录入 → 结果中心 → 复盘 跨域闭环 E2E（主链路「结果」段）
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威 = canonical BizProject；结果唯一事实源 = canonical
 * SubmissionEvidence（由 V11 提交证据链写入），legacy「录入开标结果」
 * （PUT /projects/{id}/result）对 canonical 项目不再可达：
 * - 步骤1 改写为 canonical 字段集建项（表单已裁剪：招标单位/预算等 legacy
 *   字段无 canonical 对应概念，改在「招标作战中心」维护），仍断言项目真实
 *   出现在列表且初始状态「进行中」；
 * - 步骤2 由「作战台录入开标结果 → 中标」改写为「canonical 身份视图」断言：
 *   /project/{id} 对 canonical 项目渲染身份卡 + 迁移说明（canonical_note），
 *   legacy 集合面板/录入入口不渲染（不伪造空数据、不给不可达写入口）；
 * - 步骤3/4 改写为「结果中心 canonical 读收敛」断言：项目真实出现在结果
 *   中心（读侧贯通仍在），但无 SubmissionEvidence → 结果 Tag 为「进行中」、
 *   中标计数 0、中标率 0%——不伪造中标；「中标/未中标」筛选下不出现该
 *   项目（无结果证据即无战绩，符合「只统计人工登记的真实结果」口径）。
 *
 * 复盘段（RetrospectiveCenter 的飞轮编排 / 人工确认沉淀）已由 P2-B1 覆盖，
 * 本用例聚焦「项目与结果如何经 canonical 读侧呈现」，不重复验证沉淀逻辑。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, fillFormInput, MANAGER, establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const PROJECT = `P2B3 中标项目 ${STAMP}`
const CODE = `CODE-${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P2-B3 投标结果 → 结果中心闭环', () => {
  test('步骤1：项目中心新建 canonical 投标项目（结果读侧的真实载体）', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'project.write'], 'results', MANAGER, 2)
    await page.goto('/projects')

    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.locator('.modal .t', { hasText: '新建投标项目' })).toBeVisible()
    // canonical 字段集：表单已裁剪为 项目名称 / 项目编号 / 建设内容概况
    // （招标单位/预算等 legacy 专属字段无 canonical 对应概念，不再填入）
    await fillFormInput(page, '项目名称', PROJECT)
    await fillFormInput(page, '项目编号', CODE)
    await page.getByRole('button', { name: '创建项目' }).click()

    // 项目出现在列表（canonical 读投影），初始状态为「进行中」（无结果证据）
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.locator('td').nth(7)).toHaveText('进行中')
  })

  test('步骤2：项目作战台 canonical 身份视图 — 迁移说明可见、legacy 录入入口不渲染', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/projects')

    // 点项目名进入作战台（真实路由 /project/{id}）
    await page.locator('tr', { hasText: PROJECT }).locator('.proj-name').click()

    // canonical 身份视图：Panel 标题 + 项目名称/编号/状态 KPI 真实回显
    await expect(page.locator('.panel .t', { hasText: '项目驾驶舱' })).toBeVisible()
    const kpiByLabel = (label: string) =>
      page.locator('.kpi', { has: page.locator('.k-label', { hasText: new RegExp(`^${label}$`) }) }).locator('.k-value')
    await expect(kpiByLabel('项目名称')).toHaveText(PROJECT)
    await expect(kpiByLabel('项目编号')).toHaveText(CODE)
    await expect(kpiByLabel('状态')).toHaveText('进行中')

    // 迁移说明（canonical_note）可见：明细为空是「迁移中」而非故障，且明示不得虚构
    await expect(page.getByText(/正在向新数据体系迁移/)).toBeVisible()
    await expect(page.getByText(/绝不虚构数据/)).toBeVisible()

    // legacy 结果录入链路对 canonical 项目不可达 → 不渲染面板/按钮（无伪造空态）
    await expect(page.locator('.panel .t', { hasText: '🏁 开标结果' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /录入开标结果/ })).toHaveCount(0)
  })

  test('步骤3：结果中心 canonical 读收敛 — 项目在册、无结果证据即无中标（不伪造）', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '项目结果中心').click()

    // 统计卡：本 spec 独享临时库仅 1 个 canonical 项目且无结果证据。
    // 「中标」label 是「未中标」「中标金额」的子串，hasText 子串匹配会误中三张卡，
    // 故用 .k-label 精确文本定位卡片（StatCard 的 label 容器）。
    const kpiByLabel = (label: string) =>
      page.locator('.kpi', { has: page.locator('.k-label', { hasText: new RegExp(`^${label}$`) }) }).locator('.k-value')
    await expect(kpiByLabel('全部项目')).toHaveText('1')
    await expect(kpiByLabel('中标')).toHaveText('0')
    await expect(kpiByLabel('未中标')).toHaveText('0')

    // 无结果证据 → 中标率 0%（panel 头部 more 文案）
    await expect(page.locator('.panel .more')).toContainText('中标率 0%')

    // 结果行真实存在（canonical 读投影），结果 Tag 为「进行中」而非伪造「中标」
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    await expect(row.locator('.tag')).toHaveText('进行中')
  })

  test('步骤4：结果中心筛选口径 — 无结果证据的项目不属于「中标/未中标」', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '项目结果中心').click()

    // 切到「中标」筛选：无结果证据 → 项目被过滤（战绩只来自真实登记的结果）
    await page.locator('.re-chip', { hasText: '中标' }).first().click()
    await expect(page.locator('tr', { hasText: PROJECT })).toHaveCount(0)

    // 切到「未中标」筛选：同样不出现
    await page.locator('.re-chip', { hasText: '未中标' }).first().click()
    await expect(page.locator('tr', { hasText: PROJECT })).toHaveCount(0)

    // 切回「进行中」筛选：项目在册（结果未录入前不得为中标）
    await page.locator('.re-chip', { hasText: '进行中' }).first().click()
    await expect(page.locator('tr', { hasText: PROJECT })).toBeVisible()
  })
})
