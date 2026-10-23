/**
 * Phase 16.2 项5 — 风险闭环（ProjectCenter → Home 风险雷达）
 *
 * 【V1.0-42 canonical 收敛口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 风险等级（risk_level）是 legacy Project 专属字段，canonical BizProject
 * 无对应语义（后端已按「留空而非伪造」收敛，见 routers/home.py canonical_note）：
 * - 前置由「新建项目并设风险等级=高」改写为「新建 canonical 项目」：表单
 *   已裁剪风险等级字段（不再伪造 legacy 专属值），仍断言项目真实建库；
 * - 「项目中心风险列」由回显「高」改写为回显「—」：canonical 无风险语义，
 *   列位留空不伪造（同一行其它 canonical 空概念列同样为「—」）；
 * - 「首页风险雷达」由回显高风险项目改写为「跨页读收敛仍在 + 雷达诚实为空」：
 *   项目本身真实出现在首页作战列表（canonical 读投影跨页贯通），但风险
 *   雷达按 canonical 口径返回空列表（无风险模型 → 不伪造风险项），
 *   KPI「风险项目」诚实为 0。
 *
 * 覆盖业务主链路「风险」段的收敛后真实形态：项目跨页可见、风险概念停用不伪造。
 * 真实 UI 写、真实 HTTP，临时 SQLite，不构造最终态。per-spec 隔离（Phase 14.4）。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, fillFormInput, ADMIN } from './helpers'

const STAMP = Date.now()
const PROJECT = `P16 高风险项目 ${STAMP}`

test.describe.configure({ mode: 'serial' })

test.describe('P16 风险闭环', () => {
  test('前置：项目中心新建 canonical 项目（风险等级为 legacy 字段，表单已裁剪）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    // 「项目作战中心」为 REPLACED legacy 入口，侧边栏默认隐藏（e42daa4）；
    // 本 spec 测试 ProjectCenter 页面本身（路由保留，非破坏性）→ 深链直达。
    await page.goto('/projects')

    await page.getByRole('button', { name: /新建项目/ }).click()
    await expect(page.getByText('新建投标项目')).toBeVisible()
    await page.getByPlaceholder('如：某市智慧城市政务云平台建设项目').fill(PROJECT)
    // canonical 字段集无「风险等级」（legacy 专属概念）→ 不再设级，直接创建
    await page.getByRole('button', { name: '创建项目' }).click()

    // 列表回显：项目真实建库（canonical BizProject）
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
  })

  test('项目中心风险列真实空态「—」（canonical 无风险语义，不伪造）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await page.goto('/projects')
    const row = page.locator('tr', { hasText: PROJECT })
    await expect(row).toBeVisible()
    // 表头：项目名称/招标单位/代理机构/截止/阶段/完成度/风险/状态/操作（索引 0-8）。
    // canonical 无风险模型 → 风险列（索引 6）留空「—」，绝不渲染伪造的「高」。
    await expect(row.locator('td').nth(6)).toHaveText('—')
    await expect(row.getByText('高', { exact: true })).toHaveCount(0)
  })

  test('首页总指挥台跨页读收敛 + 风险雷达诚实为空（无风险模型不伪造）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '首页总指挥台').click()

    // 跨页读收敛：canonical 项目真实出现在首页「项目作战列表」（后端 BizProject 投影）
    await expect(page.locator('tr', { hasText: PROJECT }).locator('.proj-name')).toBeVisible()

    // 风险雷达面板在册，但 canonical 无风险等级语义 → 无风险项（不伪造）
    await expect(page.getByText('投标风险雷达')).toBeVisible()
    await expect(page.locator('.risk-item')).toHaveCount(0)
    // KPI「风险项目」诚实为 0（后端 kpis.risk_count 按 canonical 口径恒 0）
    await expect(page.locator('.kpi', { hasText: '风险项目' }).locator('.k-value')).toHaveText('0')
  })
})
