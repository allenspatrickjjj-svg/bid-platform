import { describe, expect, it } from 'vitest'

import ProjectDashboardSrc from '../src/pages/ProjectDashboard.tsx?raw'

const SRC = ProjectDashboardSrc as unknown as string

describe('REPAIR-25 / REPAIR-41 — 项目驾驶舱统一指标与风险信号展示', () => {
  it('展示服务端计算的 metrics（完成度 / 预计得分 / 风险等级），null 显示 — 不伪造 0', () => {
    expect(SRC).toContain('metrics?: Record<string, { value: unknown; null_reason?: string | null }>')
    expect(SRC).toContain("if (!item || item.value === null || item.value === undefined) return '—'")
    for (const label of ['完成度', '预计得分（目标分合计）', '风险等级']) {
      expect(SRC, `缺少指标标签 ${label}`).toContain(label)
    }
    for (const key of ['mval(\'completion\')', 'mval(\'expected_score\')', 'mval(\'risk_level\')']) {
      expect(SRC, `指标未走 mval: ${key}`).toContain(key)
    }
    // 风险等级不得再写死静态文案（如「未建模」），必须取服务端值（null → —）
    expect(SRC).not.toContain('未建模')
  })

  it('展示 risk_signals 事实值（非等级），空值 —、空列表有明确占位', () => {
    expect(SRC).toContain('risk_signals?: Array<{ key: string; label: string; value: unknown; note?: string }>')
    expect(SRC).toContain('pd-risk-signals')
    expect(SRC).toContain('风险信号（事实值，非等级）')
    expect(SRC).toContain("sig.value === null || sig.value === undefined ? '—' : String(sig.value)")
    expect(SRC).toContain('title={sig.note || \'\'}')
    expect(SRC).toContain('暂无信号')
  })

  it('口径随响应展示：null_reason 保留、time_window 与 scores_source 不臆造', () => {
    expect(SRC).toContain('口径：完成度=已完成工作台任务/总任务；预计得分=评分卡目标分合计；')
    expect(SRC).toContain("mwhy('risk_level') || '—'")
    expect(SRC).toContain("mval('time_window')")
    expect(SRC).toContain(".scores_source || '—'")
  })

  it('样式：走 pd-* 语义类，不新增内联块（设计系统守卫要求 ≤ 3 处动态内联）', () => {
    for (const cls of ['pd-risk-signals', 'pd-risk-signals-h', 'pd-risk-signals-list',
                       'pd-risk-signal', 'pd-metrics-note']) {
      expect(SRC, `页面未使用 ${cls}`).toContain(cls)
    }
    const hits = SRC.match(/style=\{\{/g) || []
    expect(hits.length).toBeLessThanOrEqual(3)
  })
})
