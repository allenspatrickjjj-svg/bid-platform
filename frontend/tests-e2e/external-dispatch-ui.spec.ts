import { test, expect } from './isolated'

test('External Dispatch management surface is reachable after real login', async ({ page }) => {
  await page.goto('/')
  await page.getByPlaceholder('请输入用户名').fill('admin')
  await page.getByPlaceholder('请输入密码').fill('123456')
  await page.getByRole('button', { name: /登\s*录|登录中/ }).click()
  await expect(page.locator('.content')).toBeVisible()
  await page.goto('/ai-tasks')
  await expect(page.getByText('External Dispatch 执行契约')).toBeVisible()
  await expect(page.getByText(/External Result 仍须经过 AI Review/)).toBeVisible()
})
