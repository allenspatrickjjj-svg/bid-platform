/** UI-only presentation contract. Responses below are fixtures, not real executor evidence. */
import { test, expect } from './isolated'
import { loginViaUI, ADMIN } from './helpers'

test('待确认任务先展示完整来源评审和模拟，再显示人工按钮', async ({ page }) => {
  await loginViaUI(page, ADMIN)
  await page.route('**/api/tenants/1/jobs', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify([{ id: 23, job_type: 'external_task', status: 'awaiting_review',
      result: { content: '完整投标方案建议' } }]),
  }))
  await page.route('**/api/jobs/23/assessment?tenant_id=1', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ job_id: 23, job_status: 'awaiting_review', is_external: true,
      attempt_id: 1, ready_for_accept: true,
      result: { executor: 'WorkBuddy', simulated: false, summary: '建议摘要', content: '完整投标方案建议' },
      review: { id: 13, execution_mode: 'simulated', summary: '外部结果规则评审', issues: [] },
      simulation: { id: 13, execution_mode: 'simulated', expected_score: 0,
        score_range_min: -2, score_range_max: 2, risk_items: [{ item: '缺少评分项映射' }] },
    }),
  }))
  await page.goto('/ai-tasks')
  await expect(page.getByRole('button', { name: '接受', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '查看审核材料' }).click()
  await expect(page.getByText('完整投标方案建议', { exact: true }).last()).toBeVisible()
  await expect(page.getByText(/外部结果规则评审/)).toBeVisible()
  await expect(page.getByText(/预计得分为 0/)).toBeVisible()
  await expect(page.getByRole('button', { name: '审核后接受并生成 Final' })).toBeVisible()
  // Human Accept is never clicked by this test.
})
