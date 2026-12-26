/**
 * Phase 16.2 项5 — 商机发现闭环（EnterpriseCenter → BidProjectCenter）
 *
 * 真实链路：投标企业中心新建企业（真实写库回显）→ 展开企业行查看其作战项目子面板
 * → 作战项目页新建作战项目（归属企业下拉关联）→ 回到企业中心该企业「作战项目」计数
 * 由 0 → 1（跨页真实数据回流）。
 *
 * 覆盖业务主链路「商机发现」段：企业主体档案 + 挂载其下的作战项目，
 * 是投标作战域（区别于 legacy 项目中心）的商机/投标入口，此前两页面无独立浏览器 E2E。
 *
 * 真实 UI 写、真实 HTTP、Identity/Tenant/RBAC，临时 SQLite，不构造最终态。
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, fillFormInput, selectFormOption, ADMIN,
} from './helpers'

const STAMP = Date.now()
const ENTERPRISE = `P16 商机企业 ${STAMP}`
const BID_PROJECT = `P16 作战项目 ${STAMP}`

// 文件内业务流有先后依赖（先建企业再建关联作战项目）；跨 spec 隔离与顺序无关。
test.describe.configure({ mode: 'serial' })

test.describe('P16 商机发现闭环', () => {
  test('投标企业中心渲染：标题 + 新建企业 + 表头', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '投标企业中心').click()
    await expect(page.getByText('🏢 投标企业中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建企业/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '企业名称' })).toBeVisible()
  })

  test('新建企业 → 真实写库回显，初始作战项目 0 个', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '投标企业中心').click()

    await page.getByRole('button', { name: /新建企业/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标企业' })).toBeVisible()
    await fillFormInput(page, '企业名称', ENTERPRISE)
    // 后端硬校验「企业编码与名称不能为空」（400）：编码必填，与名称同级
    await fillFormInput(page, '企业编码', `ENT-${STAMP}`)
    await fillFormInput(page, '所属行业', '软件')
    await page.getByRole('button', { name: '创建企业' }).click()

    // 真实写库回显 + 初始计数 0 个
    const row = page.locator('tr', { hasText: ENTERPRISE })
    await expect(row).toBeVisible()
    await expect(row.getByText('0 个')).toBeVisible()
  })

  test('作战项目页新建作战项目 → 归属企业下拉关联 → 回显', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '作战项目').click()

    await expect(page.getByText('🎯 投标作战项目')).toBeVisible()
    await page.getByRole('button', { name: /新建作战项目/ }).click()
    await expect(page.locator('.t', { hasText: '新建作战项目' })).toBeVisible()

    await fillFormInput(page, '作战项目名称', BID_PROJECT)
    // 归属企业下拉按企业名选（真实加载上一步创建的企业）
    await selectFormOption(page, '归属企业', ENTERPRISE)
    await page.getByRole('button', { name: '创建项目' }).click()

    // 列表回显 + 归属企业列显示该企业名
    const row = page.locator('tr', { hasText: BID_PROJECT })
    await expect(row).toBeVisible()
    await expect(row.getByText(ENTERPRISE)).toBeVisible()
  })

  test('跨页回流：企业中心该企业作战项目计数 0 → 1', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '投标企业中心').click()

    const row = page.locator('tr', { hasText: ENTERPRISE })
    await expect(row).toBeVisible()
    // 真实数据回流：计数由 0 个 → 1 个
    await expect(row.getByText('1 个')).toBeVisible()

    // 展开该企业行 → 子面板列出挂载的作战项目
    await row.click()
    await expect(page.getByText('企业下的作战项目')).toBeVisible()
    await expect(page.getByRole('cell', { name: BID_PROJECT })).toBeVisible()
  })
})
