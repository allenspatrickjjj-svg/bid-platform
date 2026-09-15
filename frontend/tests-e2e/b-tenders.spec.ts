/**
 * Phase 14.2 P0 — 招标基本链路（TenderCenter /tenders）
 *
 * 干净库下验证真实空态 + 新建招标真实写库 + 列表回显 + 查看详情。
 * 真实 CRUD：POST /api/tenants/1/tenders（租户隔离，单租户自动推断）。
 *
 * 【执行顺序约定 — 勿破坏】workers=1 共享单库，「空库空态」用例要求执行时库中尚无招标。
 * 同 worker 内 Playwright 按 spec 文件名字母序执行；本文件命名 `b-tenders` 使其排在
 * 所有「前置建招标」的业务 spec（scoring/strategy/solution…，s 开头）之前。
 * 新增任何会写招标数据的 spec 时，文件名首字母必须晚于 'b'（建议用 s- 业务前缀），
 * 严禁用 a-/b- 开头，否则空态前提被破坏（CI 曾因此 tenders 空态 1 failed）。
 */
import { test, expect } from '@playwright/test'
import { loginViaUI, navItem, ADMIN } from './helpers'

const TENDER_TITLE = `E2E 测试招标 ${Date.now()}`

// workers=1 下整个 run 共享单后端实例 + 单库，故招标空态必须在「新建」之前验证，
// 否则新建用例写入的数据会使空态失效（顺序依赖）。用 serial 显式保证执行顺序。
test.describe.configure({ mode: 'serial' })

test.describe('招标基本链路', () => {
  test('空库时招标列表给出空态提示', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '招标作战中心').click()

    await expect(page.getByText('📄 招标作战中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建招标/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '招标名称' })).toBeVisible()
    // 干净库（每 worker 独立临时 SQLite）→ 空态
    await expect(page.getByText('暂无招标项目，点击右上角「新建招标」开始')).toBeVisible()
  })

  test('新建招标 → 真实写库并在列表回显，可展开详情', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '招标作战中心').click()

    await page.getByRole('button', { name: /新建招标/ }).click()
    await expect(page.getByText('新建招标项目')).toBeVisible()

    // 必填：招标项目名称
    await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(TENDER_TITLE)
    await page.getByRole('button', { name: '创建招标' }).click()

    // 列表回显
    await expect(page.getByText(TENDER_TITLE)).toBeVisible()

    // 展开详情（查看 → 章节/要求/文档面板出现）
    // 面板标题带计数（章节结构（0）/招标要求（0）/招标文档（0）），用精确前缀避免与副标题 strict 冲突
    await page.getByRole('button', { name: '查看' }).first().click()
    await expect(page.getByText(/章节结构（/)).toBeVisible()
    await expect(page.getByText(/招标要求（/)).toBeVisible()
    await expect(page.getByText(/招标文档（/)).toBeVisible()
  })
})
