/**
 * Phase 14.2 P0 — 共享辅助
 *
 * loginViaUI：走真实登录 UI（不绕过 Identity），返回已登录 page。
 * 用于需要已登录态的用例，避免每个用例重复表单操作样板。
 */
import { expect, type Page } from '@playwright/test'

export interface Account {
  username: string
  password: string
}

export const ADMIN: Account = { username: 'admin', password: '123456' }
export const MANAGER: Account = { username: 'manager', password: '123456' }
export const MEMBER: Account = { username: 'member', password: '123456' }

/** 真实 UI 登录：填表 → 提交 → 等待进入主内容区。 */
export async function loginViaUI(page: Page, account: Account): Promise<void> {
  await page.goto('/')
  await page.getByPlaceholder('请输入用户名').fill(account.username)
  await page.getByPlaceholder('请输入密码').fill(account.password)
  await page.getByRole('button', { name: /登\s*录|登录中/ }).click()
  // 30s：登录是每用例第一个真实网络交互，多 spec 并行 + 多 backend 常驻时
  // 本机负载抖动会拖慢它（globalSetup 已预热，这里再留足余量）。
  // 放宽的是「等待时间」，断言语义不变——登录失败仍会在此 timeout 报错。
  await expect(page.locator('.content')).toBeVisible({ timeout: 30000 })
}

/** 侧边栏菜单按钮（button.nav-item，文本=label）。 */
export function navItem(page: Page, label: string) {
  return page.locator('.sidebar').getByRole('button', { name: label })
}

/**
 * 侧边栏菜单按钮（**精确**匹配）。
 * 侧边栏存在「🧭 投标策略」与「🧭 投标策略中心」这类前缀重叠的项，
 * 用 navItem() 会 strict mode violation，必须用 exact 精确匹配。
 */
export function navItemExact(page: Page, label: string) {
  return page.locator('.sidebar').getByRole('button', { name: label, exact: true })
}

/* ------------------------------------------------------------------ P1 辅助 */

/**
 * 通过 UI 创建招标（真实链路，非 inject），返回招标名称。
 * P1 各域（评分卡/策略/方案）的新建表单均需先存在招标（tender 下拉）；
 * 此处走 TenderCenter 真实 UI 建立前置依赖，不直接构造被测实体最终态。
 */
export async function createTenderViaUI(page: Page, title: string): Promise<void> {
  await navItem(page, '招标作战中心').click()
  await page.getByRole('button', { name: /新建招标/ }).click()
  await expect(page.getByText('新建招标项目')).toBeVisible()
  await page.getByPlaceholder('如：XX 信息化平台建设项目').fill(title)
  await page.getByRole('button', { name: '创建招标' }).click()
  await expect(page.getByText(title)).toBeVisible()
}

/** FormModal 字段定位：按 f-label 文本找所在 label.field，再取其中控件。 */
export function formField(page: Page, label: string) {
  return page.locator('label.field', { hasText: label })
}

/** 填 FormModal 文本/数字输入（label 包裹 input，无 htmlFor）。 */
export async function fillFormInput(page: Page, label: string, value: string): Promise<void> {
  await formField(page, label).locator('input, textarea').first().fill(value)
}

/** 选 FormModal 下拉（按 option 文本）。等待目标 option 真实渲染后再选（数据异步加载）。 */
export async function selectFormOption(page: Page, label: string, option: string): Promise<void> {
  const sel = formField(page, label).locator('select')
  await sel.locator('option', { hasText: option }).first().waitFor({ state: 'attached' })
  await sel.selectOption({ label: option })
}
