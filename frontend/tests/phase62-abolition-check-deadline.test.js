// Phase 62 — 投标截止倒计时 × 自查核对临期风险投影 前端契约测试。
//
// 本文件为 .js（与 design-system.test.js 同）：需用 node:fs 实读 styles.css，
// 校验 Phase 62 新增语义类「引用必先有定义」（动态 className 走辅助函数，
// design-system 守卫的 className=["'`] 收集正则不会收录，故此处直接补验）。
// .tsx 测试严禁 import node:*（npm ci 无 @types/node，tsc 必须干净）——
// 这正是本文件用 .js 的原因；checkJs:false 下 .js 不做类型检查。
//
// 2026-10-30（Phase 63）：截止倒计时纯函数（窗口常量 / abolishDeadlineUrgent /
// abolishDeadlinePending / abolishDeadlineChip / abolishDeadlineText）已自本页
// 抽取至共享模块 src/abolition.ts，行为等价单测见 src/abolition.test.ts（直调
// 函数，全分支）；本文件只保留下列页面级锚点 + 抽取接线证明，防回归。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const PAGE = readFileSync(join(HERE, '..', 'src', 'pages', 'TenderCenter.tsx'), 'utf8')
const CSS = readFileSync(join(HERE, '..', 'src', 'styles.css'), 'utf8')
const DTS = readFileSync(join(HERE, '..', 'src', 'api.d.ts'), 'utf8')

describe('Phase 62 — 截止倒计时 × 自查核对临期风险投影前端契约', () => {
  it('纯函数已抽取至共享模块 ../abolition（单一真相，防两页各写一份漂移）', () => {
    // 页面改为 import 引用，不再页内定义（行为零变化；行为单测在 abolition.test.ts）
    expect(PAGE).toMatch(
      /import \{\s*ABOLISH_DEADLINE_WINDOW_DAYS, abolishDeadlineChip, abolishDeadlinePending,\s*abolishDeadlineText, abolishDeadlineUrgent,\s*\} from '\.\.\/abolition'/,
    )
    expect(PAGE).not.toContain('const ABOLISH_DEADLINE_WINDOW_DAYS = 7')
    expect(PAGE).not.toMatch(/const abolishDeadlineUrgent = /)
    expect(PAGE).not.toMatch(/const abolishDeadlinePending = /)
    expect(PAGE).not.toMatch(/const abolishDeadlineChip = /)
    expect(PAGE).not.toMatch(/const abolishDeadlineText = /)
  })

  it('临期预警条：列表级派生；有已过 → is-risk；仅临期 → is-pending', () => {
    expect(PAGE).toContain('abolishDeadlineBanner')
    // 条件：临期（含已过）× 仍有待办
    expect(PAGE).toMatch(
      /return days != null && days <= ABOLISH_DEADLINE_WINDOW_DAYS\s*&& abolishDeadlinePending\(s\) > 0/,
    )
    // 严重度：有已过截止 → is-risk；否则 is-pending
    expect(PAGE).toMatch(/const overdue = urgent\.filter\(\(s\) => \(s\.days_left \?\? 0\) < 0\)/)
    expect(PAGE).toMatch(/cls: 'is-risk',/)
    expect(PAGE).toMatch(/cls: 'is-pending',/)
    // 文案重申红线（句末全角括号，正则勿要求引号紧贴）
    expect(PAGE).toMatch(/is-risk',\s*\n\s*text: `[^`]*系统仅提示，不自动判定废标/s)
    expect(PAGE).toMatch(/is-pending',\s*\n\s*text: `[^`]*系统仅提示，不自动判定废标/s)
  })

  it('倒计时数据单一真相在后端：前端只消费 summary，不自行解析日期', () => {
    // days_left / bid_deadline / pressure 均由 abolition_check_overview 计算
    expect(PAGE).toContain('abolishSummaryOf(detail.tender.id)')
    // 页面不得用 new Date() 自行推算 days_left（避免双真相）
    expect(PAGE).not.toMatch(/new Date\(\)/)
    // 展示派生均经由 summary 行（芯片/预警/明细三处入口）
    expect(PAGE).toMatch(/const dlChip = abolishDeadlineChip\(abol\)/)
  })

  it('渲染接线：预警条 / 芯片 / 明细行三处到位，Phase 60 徽标不破坏', () => {
    // 预警条在汇总条之后、筛选条之前（Panel 内）
    expect(PAGE).toMatch(
      /\{abolishDeadlineBanner && \(\s*<div className=\{abolishDeadlineBannerCls\(abolishDeadlineBanner\.cls\)\}>/,
    )
    // 芯片挂在徽标按钮旁（同一 td 内，<>…</> 包裹）
    expect(PAGE).toMatch(
      /\{dlChip && \(\s*<span className=\{abolishDeadlineChipCls\(dlChip\.cls\)\}/,
    )
    // 明细行挂在核对进度行之后（自查面板内）
    expect(PAGE).toMatch(
      /\{abolishDeadlineRow && \(\s*<div className=\{abolishDeadlineRowCls\(abolishDeadlineRow\.urgent\)\}>/,
    )
    // Phase 60 徽标按钮原样保留（additive，不破坏既有 E2E 契约）
    expect(PAGE).toContain('className={`tc-abol-badge ${abolishBadgeTone(abol)}`}')
    expect(PAGE).toMatch(/核 \{abol\.satisfied\}\/\{abol\.total\}/)
  })

  it('403 降级：汇总不可用时三处均不渲染（列表/明细功能不受影响）', () => {
    // 预警条 gated on abolishOverview（无汇总 → 不渲染）
    expect(PAGE).toMatch(
      /if \(abolishOverview\) \{\s*const urgent = abolishOverview\.tenders\.filter/,
    )
    expect(PAGE).toMatch(/abolishDeadlineBanner = \{\s*cls: 'is-risk'/)
    // 芯片与明细行经 abolishSummaryOf（overview=null → undefined → null）
    expect(PAGE).toMatch(/const abolishDeadlineRow = \(\(\) => \{[\s\S]{0,200}?if \(!s\) return null/)
  })

  it('类名收集安全：Phase 62 动态 className 全走辅助函数', () => {
    expect(PAGE).toMatch(
      /const abolishDeadlineBannerCls = \(cls: string\) => `tc-abol-deadline \$\{cls\}`/,
    )
    expect(PAGE).toMatch(
      /const abolishDeadlineChipCls = \(cls: string\) => `tc-abol-dl \$\{cls\}`/,
    )
    expect(PAGE).toMatch(
      /const abolishDeadlineRowCls = \(urgent: boolean\) => `tc-abol-deadline-row\$\{urgent \? ' is-urgent' : ''\}`/,
    )
    // 三处 JSX 均以 className={fn(...)} 形式出现（`{` 开头，收集正则不命中）
    expect(PAGE).not.toMatch(/className=\{`tc-abol-dl /)
    expect(PAGE).not.toMatch(/className=\{`tc-abol-deadline /)
    expect(PAGE).not.toMatch(/className=\{`tc-abol-deadline-row/)
  })

  it('新增语义类在 styles.css 中均有定义（含修饰类）', () => {
    const defined = new Set([...CSS.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]))
    for (const name of [
      'tc-abol-deadline', 'tc-abol-dl', 'tc-abol-deadline-row',
      'is-risk', 'is-pending', 'is-overdue', 'is-critical', 'is-soon', 'is-urgent',
    ]) {
      expect(defined.has(name), `styles.css 缺少 .${name} 定义`).toBe(true)
    }
    // 修饰类必须是「基类.修饰」组合定义（不能只定义孤立的 .is-*）
    expect(CSS).toMatch(/\.tc-abol-deadline\.is-risk\s*\{/)
    expect(CSS).toMatch(/\.tc-abol-deadline\.is-pending\s*\{/)
    expect(CSS).toMatch(/\.tc-abol-dl\.is-overdue\s*\{/)
    expect(CSS).toMatch(/\.tc-abol-dl\.is-critical\s*\{/)
    expect(CSS).toMatch(/\.tc-abol-dl\.is-soon\s*\{/)
    expect(CSS).toMatch(/\.tc-abol-deadline-row\.is-urgent\s*\{/)
  })

  it('api.d.ts additive 字段与压力档联合类型', () => {
    expect(DTS).toContain(
      "export type AbolitionDeadlinePressure = 'overdue' | 'critical' | 'soon' | 'normal' | 'none'",
    )
    // summary 上新字段（additive：存量字段不动）
    expect(DTS).toMatch(/bid_deadline: string \| null/)
    expect(DTS).toMatch(/days_left: number \| null/)
    expect(DTS).toMatch(/pressure: AbolitionDeadlinePressure/)
    // Phase 60 存量字段仍在（零破坏）
    expect(DTS).toMatch(/last_checked_at: string \| null/)
    expect(DTS).toMatch(/unchecked: number/)
  })

  it('Phase 61 筛选/排序契约不回归 + 页面零内联', () => {
    // Phase 61 锚点仍在
    expect(PAGE).toContain('type AbolitionFilter')
    expect(PAGE).toContain('ABOLISH_FILTER_OPTIONS')
    expect(PAGE).toContain('sortTendersByAbolitionRisk')
    expect(PAGE).toContain('visibleTenders')
    // 零内联 style（design-system 守卫对 TenderCenter 的硬约束）
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
    // .tsx 不 import node:*
    expect(PAGE).not.toMatch(/from 'node:/)
  })
})
