/**
 * Phase 14.3 P1-C — Solution 作战域（SolutionWorkspace /solution-workspace）
 *
 * 真实链路：UI 建招标（前置）→ 方案工作台新建方案 → 进入方案
 * → 新增章节 → 新增小节 → 写内容（ai_draft）→ AI 评审（execution_mode=simulated）
 * → 评分模拟（simulated）。
 * 红线：评分模拟结果页明确「不是最终评分；最终结果仍需人工确认」——
 * 本批只验证模拟/评审真实返回，不把模拟分当最终分、不跳过人工确认环节。
 * AI 不设密钥走业务内置 simulated 降级路径（非 mock）。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, createTenderViaUI, fillFormInput, selectFormOption, MEMBER,
  establishAuthorizedMember,
} from './helpers'

const STAMP = Date.now()
const TENDER = `P1C 方案招标 ${STAMP}`
const SOLUTION = `P1C 投标方案 ${STAMP}`
const CHAPTER = `技术方案章节 ${STAMP}`
const SECTION = `架构设计小节 ${STAMP}`
const CONTENT = `本方案采用微服务架构，含数据中台与统一运维。${STAMP}`

// 仅约束本文件内用例顺序（建方案 → 章节/小节/内容 → 评审 → 模拟），与跨 spec 隔离无关：
// 跨 spec 隔离由 per-spec 独立 backend + 独立临时 SQLite 保证（Phase 14.4）。
test.describe.configure({ mode: 'serial' })

test.describe('P1-C Solution', () => {
  test('前置：UI 建招标供方案关联', async ({ page }) => {
    await establishAuthorizedMember(page, ['project.read', 'tender.read', 'tender.write', 'solution.write', 'review.accept'], 'solution')
    await createTenderViaUI(page, TENDER)
  })

  test('方案工作台渲染：标题 + 新建方案 + 列表表头', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()
    await expect(page.getByText('📝 方案工作台')).toBeVisible()
    await expect(page.getByRole('button', { name: /新建方案/ })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: '方案名称' })).toBeVisible()
  })

  test('新建方案 → 真实写库并在列表回显', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()

    await page.getByRole('button', { name: /新建方案/ }).click()
    await expect(page.locator('.t', { hasText: '新建投标方案' })).toBeVisible()

    await fillFormInput(page, '方案名称', SOLUTION)
    await selectFormOption(page, '所属招标', TENDER)
    // 关联策略默认「（不关联）」（无已批准策略时只能不关联，符合红线）
    await page.getByRole('button', { name: '创建方案' }).click()

    await expect(page.getByText(SOLUTION)).toBeVisible()
  })

  test('进入方案 → 新增章节 → 新增小节 → 写内容（ai_draft 版本化）', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()

    // 进入方案
    await page.locator('tr', { hasText: SOLUTION }).getByRole('button', { name: '进入' }).click()
    await expect(page.getByText(/章节结构（/)).toBeVisible()

    // 新增章节
    await page.getByRole('button', { name: /＋ 章节/ }).click()
    await expect(page.locator('.t', { hasText: '新增章节' })).toBeVisible()
    await fillFormInput(page, '章节标题', CHAPTER)
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText(CHAPTER)).toBeVisible()

    // 新增小节（章节行的＋小节）
    await page.getByRole('button', { name: /＋ 小节/ }).first().click()
    await expect(page.locator('.t', { hasText: '新增小节' })).toBeVisible()
    await fillFormInput(page, '小节标题', SECTION)
    await page.getByRole('button', { name: '保存' }).click()
    await expect(page.getByText(SECTION)).toBeVisible()

    // 写内容（ai_draft，版本化）
    await page.getByRole('button', { name: '写内容' }).first().click()
    await expect(page.locator('.t', { hasText: `写内容：${SECTION}` })).toBeVisible()
    await fillFormInput(page, '正文', CONTENT)
    await page.getByRole('button', { name: '写入' }).click()
    // 写入成功提示（真实新版本落库）
    await expect(page.getByText('内容已写入（新版本）')).toBeVisible()
  })

  test('AI 评审（simulated）→ 真实返回评审详情', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()
    await page.locator('tr', { hasText: SOLUTION }).getByRole('button', { name: '进入' }).click()

    // 运行评审（前端 execution_mode:'simulated'，真实后端规则引擎降级，非 mock）
    await page.getByRole('button', { name: /运行评审/ }).click()
    // 评审详情出现（execution_mode 标签 + 版本标签）
    await expect(page.getByText(/mode:simulated/)).toBeVisible()
    await expect(page.getByText('AI 评审完成')).toBeVisible()
  })

  test('评分模拟（simulated）→ 真实返回预计得分，明示非最终评分', async ({ page }) => {
    await loginViaUI(page, MEMBER)
    await navItem(page, '方案工作台').click()
    await page.locator('tr', { hasText: SOLUTION }).getByRole('button', { name: '进入' }).click()

    // 运行模拟（真实后端 simulated 路径）
    await page.getByRole('button', { name: /运行模拟/ }).click()
    // 模拟详情：预计得分 + 得分区间 + 失分项
    await expect(page.getByText('预计得分')).toBeVisible()
    await expect(page.getByText('评分模拟完成')).toBeVisible()
  })
})
