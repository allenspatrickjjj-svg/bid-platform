/**
 * P2-B1 — 飞轮复盘 → 知识回流闭环 E2E（主链路末段）
 *
 * 链路：招标 ──→ 方案 ──→ 飞轮编排（Ops Loop → AI Review → Score Simulation）
 *       ──→ 【人工 Accept】复盘沉淀 ──→ 企业投标经验库（RAG）
 *
 * 这是业务主链路（知识库 → 商机 → 分析 → 评分 → 风险 → 能力 → 策略 → 方案 → 商务
 * → 定价 → AI 评审 → 仿真 → 人工复核 → 投标 → 结果 → 复盘 → 知识反馈）唯一能验证
 * 「知识反馈闭环」的一段，P1 单域与 P2-A 跨域用例均未覆盖。
 *
 * 红线校验点（Knowledge Gate）：
 *  - 飞轮编排 run() **绝不沉淀知识**：编排后经验库必须仍是「尚未生成」。
 *  - 沉淀只能由「✓ 人工确认并沉淀」显式触发（真实 window.confirm，非 inject）；
 *    后端对 confirmed!=true 一律 400。本用例不直接构造知识文档最终态。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, createTenderViaUI, fillFormInput, selectFormOption, MEMBER,
  establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const TENDER = `P2B 复盘招标 ${STAMP}`
const SOLUTION = `P2B 复盘方案 ${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P2-B1 飞轮复盘 → 知识回流闭环', () => {
  test('步骤1：建招标 + 建方案（飞轮编排需挂方案才会跑 AI Review / 仿真）', async ({ page }) => {
    await establishAuthorizedMember(
      page,
      ['project.read', 'tender.read', 'tender.write', 'solution.write', 'review.accept', 'knowledge.deposit'],
      'retrospective',
    )
    await createTenderViaUI(page, TENDER)

    await navItem(page, '方案工作台').click()
    await page.getByRole('button', { name: /新建方案/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标方案' })).toBeVisible()
    await fillFormInput(page, '方案名称', SOLUTION)
    await selectFormOption(page, '所属招标', TENDER)
    await page.getByRole('button', { name: '创建方案' }).click()
    await expect(page.getByText(SOLUTION)).toBeVisible()
  })

  test('步骤2：飞轮复盘页渲染 — 招标在库、经验库初始为空、Knowledge Gate 明示', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '飞轮复盘回流').click()

    // 招标在库（真实 listTenders）
    await expect(page.locator('tr', { hasText: TENDER })).toBeVisible()
    // 经验库尚未生成（本 spec 独享临时库，此前无任何沉淀动作）
    await expect(page.getByText('投标经验库尚未生成')).toBeVisible()
    // Knowledge Gate 明示
    await expect(page.getByText(/飞轮编排只做分析\/评审\/模拟/)).toBeVisible()
    await expect(page.getByText(/不沉淀知识/)).toBeVisible()
  })

  test('步骤3：飞轮编排完成且【未沉淀知识】— Knowledge Gate 红线', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '飞轮复盘回流').click()

    const row = page.locator('tr', { hasText: TENDER })
    await expect(row).toBeVisible()
    await row.getByText('▶ 飞轮编排').click()

    // 编排成功提示；文案本身即声明「未沉淀知识（待人工确认）」
    await expect(page.locator('.toast.show')).toContainText('飞轮编排完成')
    await expect(page.locator('.toast.show')).toContainText('未沉淀知识（待人工确认）')

    // 红线：编排后经验库仍不存在，知识未被写入
    await expect(page.getByText('投标经验库尚未生成')).toBeVisible()
    await expect(page.locator('.rc-card')).toHaveCount(0)
  })

  test('步骤4：人工确认并沉淀 → 复盘文档进入企业投标经验库（闭环合拢）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '飞轮复盘回流').click()

    const row = page.locator('tr', { hasText: TENDER })
    await expect(row).toBeVisible()

    // 真实 window.confirm 应答（人工 Accept，非绕过）
    page.once('dialog', (d) => { void d.accept() })
    await row.getByText('✓ 人工确认并沉淀').click()

    await expect(page.locator('.toast.show')).toContainText('复盘已沉淀到投标经验库')

    // 复盘文档出现在经验库面板：标题为「复盘-{招标名}」，来源 flywheel-retrospective
    const doc = page.locator('.rc-card', { hasText: `复盘-${TENDER}` })
    await expect(doc).toBeVisible()
    // Tag「复盘」需精确取 .tag（标题文本也含「复盘」，直接 getByText 会 strict violation）
    await expect(doc.locator('.tag')).toHaveText('复盘')
    await expect(doc.getByText(/flywheel-retrospective/)).toBeVisible()

    // 统计卡：复盘沉淀文档 ≥ 1
    const kpi = page.locator('.kpi', { hasText: '复盘沉淀文档' }).locator('.k-value')
    await expect(kpi).not.toHaveText('0')
  })
})
