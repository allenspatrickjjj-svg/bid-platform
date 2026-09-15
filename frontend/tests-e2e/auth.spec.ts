/**
 * Phase 14.2 P0 — 登录 + 未登录保护
 *
 * 真实路径：渲染级守卫（无 /login 路由）→ LoginPage → POST /api/auth/login
 * → token 存 localStorage → authStore.validate() → 进入 .content。
 * 不绕过 Identity；无效凭证走真实后端校验。
 */
import { test, expect } from '@playwright/test'

const VALID = { username: 'admin', password: '123456' }

// 语义选择器（label 与 input 无 htmlFor 关联，用 placeholder 锚定）
const usernameInput = (page: import('@playwright/test').Page) =>
  page.getByPlaceholder('请输入用户名')
const passwordInput = (page: import('@playwright/test').Page) =>
  page.getByPlaceholder('请输入密码')
const loginButton = (page: import('@playwright/test').Page) =>
  page.getByRole('button', { name: /登\s*录|登录中/ })

test.describe('未登录保护', () => {
  test('未登录访问根路径 → 渲染登录页而非主内容区', async ({ page }) => {
    await page.goto('/')
    // 渲染级守卫：authState !== 'ready' → 出 LoginPage，.content 不渲染
    await expect(page.getByText('投标作战管控大数据一张图平台')).toBeVisible()
    await expect(usernameInput(page)).toBeVisible()
    await expect(passwordInput(page)).toBeVisible()
    // 主内容区与侧边栏不应对未登录用户可见
    await expect(page.locator('.content')).toHaveCount(0)
    await expect(page.locator('.sidebar')).toHaveCount(0)
  })

  test('未登录深链接子路径 → 仍回登录页（无 /login 路由）', async ({ page }) => {
    await page.goto('/projects')
    await expect(usernameInput(page)).toBeVisible()
    await expect(page.locator('.content')).toHaveCount(0)
  })
})

test.describe('登录', () => {
  test('无效凭证 → 不进入主界面（真实行为：401 后前端回登录页）', async ({ page }) => {
    await page.goto('/')
    await usernameInput(page).fill('admin')
    await passwordInput(page).fill('wrong-password-999')
    await loginButton(page).click()
    // 真实产品行为：request() 遇 401 调 gotoLogin()（window.location.href='/'）整页回登录页，
    // reload 后错误态被重置、表单清空；始终不进入主内容区。
    await expect(page.locator('.content')).toHaveCount(0)
    await expect(usernameInput(page)).toBeVisible()
    // 仍在登录页（登录品牌文案可见），未泄漏任何受保护内容
    await expect(page.getByText('投标作战管控大数据一张图平台')).toBeVisible()
    await expect(page.locator('.sidebar')).toHaveCount(0)
  })

  test('空表单提交 → 前端校验提示', async ({ page }) => {
    await page.goto('/')
    await loginButton(page).click()
    await expect(page.locator('.login-err')).toContainText('请输入用户名和密码')
  })

  test('有效凭证 → 进入主内容区，token 写入 localStorage', async ({ page }) => {
    await page.goto('/')
    await usernameInput(page).fill(VALID.username)
    await passwordInput(page).fill(VALID.password)
    await loginButton(page).click()

    // 真实登录成功：.content 出现、侧边栏可见
    await expect(page.locator('.content')).toBeVisible()
    await expect(page.locator('.sidebar')).toBeVisible()

    // token 写入 localStorage（key = token）
    const token = await page.evaluate(() => localStorage.getItem('token'))
    expect(token).toBeTruthy()
  })
})
