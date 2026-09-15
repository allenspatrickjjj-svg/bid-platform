/**
 * Phase 14.2 P0 — 项目基本链路（ProjectCenter /projects）
 *
 * 干净库（lifespan 仅 ensure_default_users + RBAC，不跑 seed() 业务数据），
 * 故验证真实空态 + 新建项目真实写库 + 列表回显。
 * 真实 CRUD：POST /api/crud/project，不绕过任何后端校验。
 */
import { test, expect } from '@playwright/test'
import { loginViaUI, navItem, ADMIN } from './helpers'

const PROJECT_NAME = `E2E 测试项目 ${Date.now()}`

test.describe('项目基本链路', () => {
  test('项目作战中心渲染：标题 + 新建按钮 + 空态或表格', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '项目作战中心').click()

    // 页面标题与新建入口
    await expect(page.getByText('📁 项目作战中心')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建项目/ })).toBeVisible()
    // 表头（语义表格）
    await expect(page.getByRole('columnheader', { name: '项目名称' })).toBeVisible()
  })

  test('新建项目 → 真实写库并在列表回显', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '项目作战中心').click()

    await page.getByRole('button', { name: /新建项目/ }).click()
    // FormModal 对话框
    await expect(page.getByText('新建投标项目')).toBeVisible()

    // 必填项：项目名称（FormModal 用 label 关联，尝试 label → 失败回退 placeholder）
    const nameField = page.getByPlaceholder('如：某市智慧城市政务云平台建设项目')
    await nameField.fill(PROJECT_NAME)

    // 提交（对话框内「创建项目」按钮）
    await page.getByRole('button', { name: '创建项目' }).click()

    // 列表回显新项目名（真实写库后 useReload 重拉）
    await expect(page.getByText(PROJECT_NAME)).toBeVisible()
  })

  test('项目空态在无匹配搜索时给出提示', async ({ page }) => {
    await loginViaUI(page, ADMIN)
    await navItem(page, '项目作战中心').click()
    await page.getByPlaceholder('搜索项目 / 招标单位 / 负责人').fill('zzz-绝不存在-zzz')
    await expect(page.getByText('没有符合条件的项目')).toBeVisible()
  })
})
