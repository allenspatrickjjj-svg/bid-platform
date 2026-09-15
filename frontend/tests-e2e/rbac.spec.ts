/**
 * Phase 14.2 P0 — 权限（RBAC 菜单可见性）
 *
 * 事实：侧边栏 MODULES「平台管理」组按 user.role === 'admin' 过滤
 * （App.jsx adminOnly）。断言真实 UI 差异，不绕过 RBAC。
 */
import { test, expect } from '@playwright/test'
import { loginViaUI, navItem, ADMIN, MEMBER } from './helpers'

test.describe('权限（菜单可见性）', () => {
  test('admin 可见「平台管理」组菜单（AI 平台配置台 / 用户管理）', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await expect(navItem(page, 'AI 平台配置台')).toBeVisible()
    await expect(navItem(page, '用户管理')).toBeVisible()
  })

  test('member 不可见「平台管理」组菜单，但可见业务菜单', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    // adminOnly 组对 member 隐藏
    await expect(navItem(page, 'AI 平台配置台')).toHaveCount(0)
    await expect(navItem(page, '用户管理')).toHaveCount(0)
    // 业务菜单正常可见
    await expect(navItem(page, '项目作战中心')).toBeVisible()
    await expect(navItem(page, '招标作战中心')).toBeVisible()
  })
})
