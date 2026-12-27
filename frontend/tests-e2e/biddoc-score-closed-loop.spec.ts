/**
 * P2-B4 — 招标文件智能解读 → 一键分发自动填充 → 评审评分 跨域闭环 E2E
 *        （主链路「分析 → 分发回填 → 评分」段，Phase 55）
 *
 * 【Phase 55 一键分发自动填充口径（本 spec 按交付契约重写，逐条注释、无暗改）】
 * 项目唯一权威 = canonical BizProject；招标权威 = canonical Tender；评分权威 =
 * canonical ScoreCard（评分拆解中心 /score-cards）。Phase 55 在既有解析之上新增
 * `POST /api/v11/doc-autofill` 分发编排层（不新造解析器、不新增表）：
 * - 步骤1：解析预览真实渲染（无文件时规则引擎确定性返回 9 评分项/100 分），
 *   且「➡️ 一键分发自动填充」面板出现，明示草稿/待办、不自动批准/不发函/不递交，
 *   simulated 时显示琥珀色「规则化模拟（示例）」标签（纯读，与落库分离）；
 * - 步骤2：打开「一键分发自动填充（人工确认）」Modal，七区段默认全选；simulated
 *   示例未经二次勾选确认时前端拦截；勾选琥珀色确认框后真实分发——basic 新建
 *   BizProject + Tender、score 建草稿评分卡+9 项、abolishments 落 4 条废标/否决
 *   自查项（仅自查、不自动判定废标）、tasks 建 7 待办、inquiries 建
 *   2 条「待发函」问询（不自动发函）、letters 建 2 封正式澄清函空正文 DRAFT
 *   （不自动起草/不自动发函，沉淀到澄清函工作台）、milestones 倒排七节点；结果面板
 *   逐区段显示「填充完成 / 新增数量」，随后「前往作战项目核对」跳转 /project/{id}
 *   呈现 canonical 身份视图；
 * - 步骤3：/scores 经看板 V2 适配器（REPAIR-25，score_cards_v2）读 canonical
 *   ScoreCard——步骤2 自动填充已写入 9 项 / 合计 100 分（草稿评分卡），故预计总分
 *   0.0 / 100、9 行真实回显；数据来自落库评分卡而非解析预览伪造；
 * - 步骤4：canonical 评分链路贯通——在评分拆解中心基于步骤2 由解析结果创建的
 *   canonical 招标再建一张评分卡并回显（证明「解析 → canonical 招标 → 评分卡」
 *   链路真实可达；评分项/加权分/达标标记的生命周期由 scoring.spec.ts 覆盖）。
 *
 * 隔离：本 spec 独享一个 backend + 独立临时 SQLite（Phase 14.4 per-spec 隔离），
 * 与文件命名/执行顺序无关；用例之间是同一条业务流，故用 serial 约束文件内顺序。
 */
import { test, expect } from './isolated'
import {
  loginViaUI, navItem, fillFormInput, selectFormOption, MANAGER, establishAuthorizedMember,
} from './helpers'

const PROJECT = '某市智慧城市政务云平台建设项目'   // 规则模拟解析的固定项目名
const STAMP = Date.now()
const CARD = `P2B4 解析评分卡 ${STAMP}`

test.describe.configure({ mode: 'serial' })

/** 在「当前项目」下拉中切到本项目。 */
async function selectProject(page: import('@playwright/test').Page) {
  const sel = page.locator('select:not(.pctx-select)').filter({ has: page.locator('option', { hasText: PROJECT }) })
  await sel.selectOption({ label: PROJECT })
}

test.describe('P2-B4 招标解析 → canonical 评分闭环', () => {
  test('步骤1：招标文件中心一键解析 — 项目信息 + 9 评分项/100 分真实返回', async ({ page }) => {
    // 权限面覆盖七区段分发写路径：tender.write（basic+score+abolishments）、
    // task.write、inquiry.write（inquiries+letters 复用）、milestone.write；
    // 外加 project.read 供作战项目核对页读取。
    await establishAuthorizedMember(
      page, [
        'project.read', 'project.write', 'tender.read', 'tender.write',
        'task.write', 'inquiry.write', 'milestone.write',
      ],
      'biddoc-score', MANAGER, 2,
    )
    await page.goto('/biddoc')

    // 上传区 + 一键解析（无文件 → 规则引擎确定性示例解析）
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()

    // 项目基本信息面板：规则模拟的固定项目名 / 招标单位
    await expect(page.locator('.panel', { hasText: '项目基本信息' })).toBeVisible()
    await expect(page.getByText(PROJECT)).toBeVisible()

    // 评审评分项解读：共 9 项 · 合计 100 分
    await expect(page.getByText(/共 9 项 · 合计 100 分/)).toBeVisible()
    // 代表性评分项（技术方案 15 分）。「技术方案」也命中任务清单的「技术方案编制」行，
    // 故把行定位收敛到「评审评分项解读」面板内。
    const scorePanel = page.locator('.panel', { hasText: '评审评分项解读' })
    const row = scorePanel.locator('tr', { hasText: '技术方案' })
    await expect(row).toBeVisible()
    await expect(row.getByText('15 分')).toBeVisible()

    // Phase 55：一键分发自动填充面板出现，明示草稿/待办、不自动批准/不发函/不递交，
    // 并在 simulated 示例下显示琥珀色「规则化模拟（示例）」标签（解析与落库分离）。
    const fillPanel = page.locator('.panel', { hasText: '➡️ 一键分发自动填充' })
    await expect(fillPanel).toBeVisible()
    await expect(fillPanel).toContainText('不自动批准、不发函、不递交')
    await expect(fillPanel.getByText('规则化模拟（示例）')).toBeVisible()
    // 七区段计数 chip：评分项 9、废标/否决条款 4、投标任务 7、问询草稿 2、正式澄清函 2、里程碑 7
    await expect(fillPanel).toContainText('评分卡与评分项')
    await expect(fillPanel).toContainText('废标/否决条款自查')
    await expect(fillPanel).toContainText('正式澄清函草稿')
    await expect(page.getByRole('button', { name: /选择区段并一键填充/ })).toBeVisible()
  })

  test('步骤2：一键分发自动填充 Modal — simulated 二次确认 → 七区段真实回填并跳转身份视图', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/biddoc')
    await page.getByRole('button', { name: /使用示例一键解析/ }).click()
    await expect(page.getByText(/共 9 项 · 合计 100 分/)).toBeVisible()

    // 打开「一键分发自动填充（人工确认）」Modal（七区段默认全选；目标项目留空 →
    // 按解析项目名新建）。
    await page.getByRole('button', { name: /选择区段并一键填充/ }).click()
    const modal = page.locator('.mask .modal', { hasText: '一键分发自动填充（人工确认）' })
    await expect(modal).toBeVisible()
    // 警示条明示：解析为建议内容 ≠ 最终数据，仅以草稿/待办态写入
    await expect(modal.locator('.bda-fill-warn')).toContainText('不等于最终数据')
    // 七区段勾选行齐全
    await expect(modal.locator('.bda-fill-section')).toHaveCount(7)
    // 废标/否决条款自查区段就位，且明示不自动判定废标
    await expect(modal.locator('.bda-fill-section', { hasText: '废标/否决条款自查' }))
      .toContainText('不自动判定废标')
    // 正式澄清函草稿区段就位，且明示只建空正文 DRAFT、不自动起草/发函
    await expect(modal.locator('.bda-fill-section', { hasText: '正式澄清函草稿' }))
      .toContainText('不自动起草/发函')
    // simulated 示例：琥珀色二次确认勾选框出现
    const simConfirm = modal.locator('.bda-fill-sim-confirm input[type=checkbox]')
    await expect(simConfirm).toBeVisible()

    // 未勾选模拟确认前点「确认填充」→ 前端先行拦截（不发请求），toast 明示需确认演示样例
    await page.getByRole('button', { name: /确认填充所选区段/ }).click()
    await expect(page.locator('.toast.show.err')).toContainText('演示样例')

    // 显式勾选模拟确认后再次提交 → 真实 POST /api/v11/doc-autofill 六区段分发
    await simConfirm.check()
    await page.getByRole('button', { name: /确认填充所选区段/ }).click()

    // 结果面板：填充完成（七区段均 ok），逐区段显示真实新增数量
    await expect(modal.getByText('填充完成')).toBeVisible()
    await expect(modal.locator('.bda-fill-result')).toContainText('新增评分项 9')
    await expect(modal.locator('.bda-fill-result')).toContainText('新增废标/否决自查项 4 条')
    await expect(modal.locator('.bda-fill-result')).toContainText('不自动判定废标')
    await expect(modal.locator('.bda-fill-result')).toContainText('新增投标任务 7')
    await expect(modal.locator('.bda-fill-result')).toContainText('待发函问询 2')
    await expect(modal.locator('.bda-fill-result')).toContainText('正式澄清函草稿 2 封')
    await expect(modal.locator('.bda-fill-result')).toContainText('不自动发函')
    await expect(modal.locator('.bda-fill-result')).toContainText('倒排里程碑：新建 7')

    // 跳转 /project/{id} → canonical 身份视图（作用域限定在 Modal footer，避免与
    // 背后页面同名按钮产生 strict-mode 多匹配）
    await modal.getByRole('button', { name: /前往作战项目核对/ }).click()
    await expect(page.locator('.panel .t', { hasText: '项目驾驶舱' })).toBeVisible()
    const kpiByLabel = (label: string) =>
      page.locator('.kpi', { has: page.locator('.k-label', { hasText: new RegExp(`^${label}$`) }) }).locator('.k-value')
    await expect(kpiByLabel('项目名称')).toHaveText(PROJECT)
    await expect(kpiByLabel('状态')).toHaveText('进行中')
    // 迁移说明可见：legacy 集合明细为空是「迁移中」而非故障，且明示不得虚构
    await expect(page.getByText(/正在向新数据体系迁移/)).toBeVisible()
    // legacy 结果录入面板不渲染（canonical 项目无 legacy 写入口）
    await expect(page.locator('.panel .t', { hasText: '🏁 开标结果' })).toHaveCount(0)
  })

  test('步骤3：/scores 经 V2 适配器读 canonical 评分卡 — 真实 9 项 / 100 分回显', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await page.goto('/scores')
    await selectProject(page)

    // REPAIR-25：看板评分优先 V2（score_cards_v2）。步骤2 自动填充已落库 canonical
    // 草稿评分卡（9 项 / 合计 100 分），/scores 读取同一份权威评分数据，不再恒为空集。
    await expect(page.locator('.sc-ml4')).toContainText('预计总分')
    await expect(page.locator('.sc-txt5')).toHaveText('0.0')
    await expect(page.locator('.sc-ml4')).toContainText('/ 100')
    // 9 行均来自落库 ScoreCard（非解析预览伪造）：技术方案 15 / 投标报价 25 均在列
    await expect(page.locator('tbody tr', { hasText: '技术方案' })).toHaveCount(1)
    await expect(page.locator('tbody tr', { hasText: '投标报价' })).toHaveCount(1)
    await expect(page.locator('tbody tr')).toHaveCount(9)
    // 有真实评分行时不再渲染空态提示
    await expect(page.getByText('该类别下暂无评分点，点击「＋ 新增评分点」添加')).toHaveCount(0)
  })

  test('步骤4：canonical 评分链路贯通 — 基于解析创建的招标建评分卡并回显', async ({ page }) => {
    await loginViaUI(page, MANAGER)
    await navItem(page, '评分拆解中心').click()
    await expect(page.getByText('📊 评分拆解中心')).toBeVisible()

    await page.getByRole('button', { name: /新建评分卡/ }).click()
    // Modal 标题是 span.t（与按钮文本区分，避免 strict 违规）
    await expect(page.locator('.t', { hasText: '新建评分卡' })).toBeVisible()
    await fillFormInput(page, '评分卡名称', CARD)
    // 所属招标下拉含步骤2 由解析结果创建的 canonical 招标（链路贯通证明）
    await selectFormOption(page, '所属招标', PROJECT)
    await page.getByRole('button', { name: '创建评分卡' }).click()

    // 列表回显（真实写库后 reload）
    await expect(page.getByText(CARD)).toBeVisible()
  })
})
