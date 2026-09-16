/**
 * Phase 14.2 P0 — 招标基本链路（TenderCenter /tenders）
 *
 * 干净库下验证真实空态 + 新建招标真实写库 + 列表回显 + 查看详情。
 * 真实 CRUD：POST /api/tenants/1/tenders（租户隔离，单租户自动推断）。
 *
 * 【空态前提如何保证 — Phase 14.4】本 spec 独享一个 backend + 独立临时 SQLite
 * （见 isolated.ts / backend-registry.ts），因此「空库空态」不依赖任何执行顺序或
 * 文件命名：无论 scoring/strategy/solution 是否已跑、无论字母序如何，本文件看到的
 * 永远是一个全新的库。
 *
 * 历史：本文件曾被迫改名为 `b-tenders.spec.ts`，靠「首字母早于所有写招标的 spec」
 * 来抢先执行（Phase 14.3 的 CI 失败即由此脆弱约定引起）。该命名 hack 已随
 * Phase 14.4 的 per-spec 隔离移除 —— 请勿再引入任何文件名/顺序约定。
 */
import { test, expect } from './isolated'
import { loginViaUI, navItem, ADMIN } from './helpers'

const TENDER_TITLE = `E2E 测试招标 ${Date.now()}`

// 仅约束本文件内两个用例的顺序（先空态、后新建），与跨 spec 隔离无关：
// 跨 spec 隔离由 per-spec 独立 backend 保证。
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
