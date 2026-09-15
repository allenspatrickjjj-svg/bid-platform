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
  await expect(page.locator('.content')).toBeVisible()
}

/** 侧边栏菜单按钮（button.nav-item，文本=label）。 */
export function navItem(page: Page, label: string) {
  return page.locator('.sidebar').getByRole('button', { name: label })
}
