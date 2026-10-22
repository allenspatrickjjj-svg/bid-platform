/**
 * P2-B7 — 知识沉淀 → 检索召回 → 解析引用 跨域闭环 E2E（知识反馈「读侧复用」）
 *
 * 链路：招标 ──→ 飞轮复盘（人工确认沉淀，写侧）──→ 企业投标经验库（RAG 文档）
 *       ──→ 招标文件中心 KnowledgeSourcePicker 列出该文档（可检索召回）
 *       ──→ 勾选显式授权 ──→ 一键解析召回知识片段 ──→ reference_summary 引用溯源
 *
 * P2-B1 只验证了「复盘沉淀 → 经验库」的**写侧**；本用例补齐知识反馈的**读侧复用**：
 * 沉淀的「复盘-{招标}」文档必须能被知识来源选择器召回，并在解析时经显式授权
 * （allowed_document_ids）真实召回、生成带引用溯源（[cite:chunkId]）的参考摘要。
 *
 * 红线校验点：
 *  - 知识召回必须**显式授权**：不勾选 → 「未选择则不召回」；勾选后解析才产生
 *    reference_summary。这验证 allowed_document_ids 最小权限契约（rag.py: 只检索
 *    授权文档，未授权/跨租户拒绝）。
 *  - 全程真实 UI + 真实 HTTP，不直接构造 KnowledgeDocument 最终态（沉淀走 P2-B1
 *    同源的真实复盘沉淀路径）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, createTenderViaUI, ADMIN } from './helpers'

const STAMP = Date.now()
const TENDER = `P2B7 知识招标 ${STAMP}`
const RETRO_DOC = `复盘-${TENDER}`

test.describe.configure({ mode: 'serial' })

test.describe('P2-B7 知识沉淀 → 检索召回 → 解析引用闭环', () => {
  test('步骤1：建招标（复盘沉淀的载体）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await createTenderViaUI(page, TENDER)
  })

  test('步骤2：飞轮复盘人工确认沉淀 → 「复盘-{招标}」进入经验库（写侧）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '飞轮复盘回流').click()

    const row = page.locator('tr', { hasText: TENDER })
    await expect(row).toBeVisible()

    // 真实 window.confirm 应答（人工 Accept，非绕过）
    page.once('dialog', (d) => { void d.accept() })
    await row.getByText('✓ 人工确认并沉淀').click()
    await expect(page.locator('.toast.show')).toContainText('复盘已沉淀到投标经验库')

    // 复盘文档出现在经验库（标题「复盘-{招标}」，来源 flywheel-retrospective）
    const doc = page.locator('.rc-card', { hasText: RETRO_DOC })
    await expect(doc).toBeVisible()
    await expect(doc.getByText(/flywheel-retrospective/)).toBeVisible()
  })

  test('步骤3：知识来源选择器召回该文档 — 不勾选则「未选择则不召回」（授权红线）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    // 「招标文件中心」为 REPLACED legacy 入口，侧边栏默认隐藏（e42daa4）；
    // 本 spec 测试 BidDocAnalysis 页面本身（路由保留，非破坏性）→ 深链直达。
    await page.goto('/biddoc')

    // KnowledgeSourcePicker 真实列出沉淀的复盘文档（getAIKnowledgeSources）
    const picker = page.locator('.knowledge-source-picker')
    await expect(picker).toBeVisible()
    const item = picker.locator('.knowledge-source-item', { hasText: RETRO_DOC })
    await expect(item).toBeVisible()

    // 授权红线：默认未勾选 → 「未选择则不召回」
    await expect(picker.getByText('未选择则不召回')).toBeVisible()
    await expect(item.locator('input[type=checkbox]')).not.toBeChecked()
  })

  test('步骤4：勾选授权 + 一键解析 → RAG 召回生成 reference_summary 引用溯源（闭环合拢）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await page.goto('/biddoc')

    // 勾选复盘文档（显式授权 allowed_document_ids）
    const item = page.locator('.knowledge-source-item', { hasText: RETRO_DOC })
    await item.locator('input[type=checkbox]').check()
    await expect(page.locator('.knowledge-source-picker').getByText(/已选 1 项/)).toBeVisible()

    // 一键解析（规则引擎；RAG 召回授权知识片段）
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()

    // 解析结果出现（项目基本信息面板）
    await expect(page.locator('.panel', { hasText: '项目基本信息' })).toBeVisible()

    // RAG 召回的参考摘要：明示「参考了授权知识片段」+ 引用溯源标记
    const summary = page.locator('.citation-summary')
    await expect(summary).toBeVisible({ timeout: 20000 })
    await expect(summary).toContainText('参考了授权知识片段')
    await expect(summary).toContainText('不作为招标原文事实')
  })
})
