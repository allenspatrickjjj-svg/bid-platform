import { describe, expect, it } from 'vitest'
import type { AbolitionCheckTenderSummary } from './api'
import {
  ABOLISH_DEADLINE_WINDOW_DAYS, abolishDeadlineChip, abolishDeadlinePending,
  abolishDeadlineText, abolishDeadlineUrgent, abolitionGatePromptNotice,
  abolitionGateView,
} from './abolition'

/** Phase 58–63 — 废标/否决自查「人工把关」投影纯函数测试（无 DOM / 无网络）。
 *
 * 本文件是共享模块 abolition.ts 的行为契约（2026-10-30 自 TenderCenter.tsx
 * 抽取时的等价迁移 + Phase 63 新增投影）：所有断言直调函数，不读页面源码——
 * 页面接线断言在 tests/phase62-*.test.js 与 tests/phase63-*.test.js。 */

function summary(over: Partial<AbolitionCheckTenderSummary> = {}): AbolitionCheckTenderSummary {
  return {
    tender_id: 1,
    tender_title: '测试招标',
    total: 3,
    satisfied: 0,
    unsatisfied: 0,
    unchecked: 3,
    last_checked_at: null,
    bid_deadline: '2026-11-30 09:30',
    days_left: 10,
    pressure: 'normal',
    ...over,
  }
}

describe('Phase 62 迁移 — 临期窗口口径', () => {
  it('窗口常量为 7 天（含已过截止）', () => {
    expect(ABOLISH_DEADLINE_WINDOW_DAYS).toBe(7)
  })

  it('abolishDeadlineUrgent：无 summary / days_left 为 None → 恒 false（不预警、不编造天数）', () => {
    expect(abolishDeadlineUrgent(undefined)).toBe(false)
    expect(abolishDeadlineUrgent(summary({ days_left: null }))).toBe(false)
  })

  it('abolishDeadlineUrgent：≤7 天（含 0 与负数）为临期；>7 天不是', () => {
    expect(abolishDeadlineUrgent(summary({ days_left: 8 }))).toBe(false)
    expect(abolishDeadlineUrgent(summary({ days_left: 7 }))).toBe(true)
    expect(abolishDeadlineUrgent(summary({ days_left: 3 }))).toBe(true)
    expect(abolishDeadlineUrgent(summary({ days_left: 0 }))).toBe(true)
    expect(abolishDeadlineUrgent(summary({ days_left: -2 }))).toBe(true)
  })

  it('abolishDeadlinePending = 未核 + 不满足（已全清即无待办）', () => {
    expect(abolishDeadlinePending(summary({ unchecked: 2, unsatisfied: 1 }))).toBe(3)
    expect(abolishDeadlinePending(summary({ unchecked: 0, unsatisfied: 0, satisfied: 3 }))).toBe(0)
  })
})

describe('Phase 62 迁移 — 倒计时芯片', () => {
  it('无 summary / 无截止 / 非临期 / 无待办 → null（不出现，不打扰）', () => {
    expect(abolishDeadlineChip(undefined)).toBeNull()
    expect(abolishDeadlineChip(summary({ days_left: null }))).toBeNull()
    expect(abolishDeadlineChip(summary({ days_left: 10 }))).toBeNull()
    expect(abolishDeadlineChip(summary({ days_left: 2, unchecked: 0, unsatisfied: 0, satisfied: 3 }))).toBeNull()
  })

  it('已过截止 → is-overdue + 「⏰ 已截止」', () => {
    const chip = abolishDeadlineChip(summary({ days_left: -1, unchecked: 2, unsatisfied: 1 }))
    expect(chip).not.toBeNull()
    expect(chip?.cls).toBe('is-overdue')
    expect(chip?.text).toBe('⏰ 已截止')
  })

  it('今天截止 / ≤3 天 → is-critical；4–7 天 → is-soon', () => {
    expect(abolishDeadlineChip(summary({ days_left: 0, unchecked: 1 }))?.cls).toBe('is-critical')
    expect(abolishDeadlineChip(summary({ days_left: 0, unchecked: 1 }))?.text).toBe('⏰ 今天')
    expect(abolishDeadlineChip(summary({ days_left: 3, unchecked: 1 }))?.cls).toBe('is-critical')
    expect(abolishDeadlineChip(summary({ days_left: 3, unchecked: 1 }))?.text).toBe('⏰ T-3')
    expect(abolishDeadlineChip(summary({ days_left: 5, unchecked: 1 }))?.cls).toBe('is-soon')
    expect(abolishDeadlineChip(summary({ days_left: 5, unchecked: 1 }))?.text).toBe('⏰ T-5')
  })

  it('title 含截止原文 + 未核/不满足计数 + 红线声明', () => {
    const chip = abolishDeadlineChip(summary({ days_left: 4, unchecked: 2, unsatisfied: 1 }))
    expect(chip?.title).toContain('投标截止：2026-11-30 09:30；')
    expect(chip?.title).toContain('还有 4 天')
    expect(chip?.title).toContain('未核 2 · 不满足 1')
    expect(chip?.title).toContain('（系统仅提示，不自动判定废标）')
  })

  it('bid_deadline 缺失时 title 明示「未设置」（不编造）', () => {
    const chip = abolishDeadlineChip(summary({ days_left: 1, bid_deadline: null, unchecked: 1 }))
    expect(chip?.title).toContain('投标截止：未设置；')
  })
})

describe('Phase 62 迁移 — 明细倒计时行文案', () => {
  it('无截止 → 明示未设置；有原文不可解析 → 明示无法解析', () => {
    expect(abolishDeadlineText(summary({ days_left: null, bid_deadline: null })))
      .toBe('⏰ 未设置投标截止时间')
    expect(abolishDeadlineText(summary({ days_left: null, bid_deadline: '尽快' })))
      .toBe('⏰ 投标截止时间「尽快」无法解析，未纳入倒计时')
  })

  it('已过 N 天 / 今天 / 还有 N 天', () => {
    expect(abolishDeadlineText(summary({ days_left: -3 }))).toBe('⏰ 投标截止时间已过 3 天')
    expect(abolishDeadlineText(summary({ days_left: 0 }))).toBe('⏰ 今天投标截止')
    expect(abolishDeadlineText(summary({ days_left: 6 }))).toBe('⏰ 距投标截止还有 6 天')
  })
})

describe('Phase 63 — 递交前人工把关投影 abolitionGateView', () => {
  it('无 summary 或无自查项 → null（零打扰；「没有自查项」≠「核对已清」）', () => {
    expect(abolitionGateView(undefined)).toBeNull()
    expect(abolitionGateView(null)).toBeNull()
    expect(abolitionGateView(summary({ total: 0, unchecked: 0, satisfied: 0 }))).toBeNull()
  })

  it('有「不满足」→ risk：⛔ 文案 + is-risk + 红线「不阻断递交」', () => {
    const v = abolitionGateView(summary({ total: 4, unsatisfied: 2, unchecked: 2 }))
    expect(v?.tone).toBe('risk')
    expect(v?.cls).toBe('is-risk')
    expect(v?.text).toContain('⛔ 递交前人工把关')
    expect(v?.text).toContain('共 4 条，其中 2 条核对为「不满足」')
    expect(v?.text).toContain('（系统仅提示，不自动判定废标，不阻断递交）')
  })

  it('仅剩「未核」→ pending：⚠️ 文案 + is-pending', () => {
    const v = abolitionGateView(summary({ total: 3, unsatisfied: 0, unchecked: 2, satisfied: 1 }))
    expect(v?.tone).toBe('pending')
    expect(v?.cls).toBe('is-pending')
    expect(v?.text).toContain('⚠️ 递交前人工把关')
    expect(v?.text).toContain('还有 2 条尚未核对')
  })

  it('全部核对且满足 → clear：✅ 文案 + is-clear', () => {
    const v = abolitionGateView(summary({ total: 3, unsatisfied: 0, unchecked: 0, satisfied: 3 }))
    expect(v?.tone).toBe('clear')
    expect(v?.cls).toBe('is-clear')
    expect(v?.text).toContain('✅ 递交前人工把关')
    expect(v?.text).toContain('均已人工核对且满足')
  })

  it('截止后缀四态：仅临期（≤7 含已过）追加；非临期 / 无截止 / 不可解析 → null', () => {
    expect(abolitionGateView(summary({ days_left: 2, unchecked: 1 }))?.deadline)
      .toBe('⏰ 距投标截止还有 2 天')
    expect(abolitionGateView(summary({ days_left: 0, unchecked: 1 }))?.deadline)
      .toBe('⏰ 今天投标截止')
    expect(abolitionGateView(summary({ days_left: -2, unchecked: 1 }))?.deadline)
      .toBe('⏰ 投标截止时间已过 2 天')
    expect(abolitionGateView(summary({ days_left: 10, unchecked: 1 }))?.deadline).toBeNull()
    expect(abolitionGateView(summary({ days_left: null, bid_deadline: null, unchecked: 1 }))?.deadline).toBeNull()
    expect(abolitionGateView(summary({ days_left: null, bid_deadline: '尽快', unchecked: 1 }))?.deadline).toBeNull()
  })

  it('已全清但已过截止：tone 仍为 clear（核对态不受时间影响），后缀仍提示', () => {
    const v = abolitionGateView(summary({ total: 2, satisfied: 2, unchecked: 0, unsatisfied: 0, days_left: -1 }))
    expect(v?.tone).toBe('clear')
    expect(v?.deadline).toBe('⏰ 投标截止时间已过 1 天')
  })
})

describe('Phase 63 — 递交动作 prompt 前置提示 abolitionGatePromptNotice', () => {
  it('无 summary / 无自查项 / 已全清 → null（不打扰）', () => {
    expect(abolitionGatePromptNotice(undefined)).toBeNull()
    expect(abolitionGatePromptNotice(summary({ total: 0, unchecked: 0, satisfied: 0 }))).toBeNull()
    expect(abolitionGatePromptNotice(summary({ total: 2, satisfied: 2, unchecked: 0, unsatisfied: 0 }))).toBeNull()
  })

  it('risk → ⛔「请确认已知悉并处置后再递交」+ 红线', () => {
    const n = abolitionGatePromptNotice(summary({ total: 4, unsatisfied: 1, unchecked: 3, days_left: 10 }))
    expect(n).toContain('⛔ 递交前人工把关')
    expect(n).toContain('共 4 条，其中 1 条核对为「不满足」')
    expect(n).toContain('请确认已知悉并处置后再递交')
    expect(n).toContain('（系统仅提示，不自动判定废标，不阻断递交）')
    // 非临期不追加截止后缀
    expect(n).not.toContain('⏰')
  })

  it('pending → ⚠️「还有 N 条尚未核对」', () => {
    const n = abolitionGatePromptNotice(summary({ total: 3, unsatisfied: 0, unchecked: 2, satisfied: 1 }))
    expect(n).toContain('⚠️ 递交前人工把关')
    expect(n).toContain('还有 2 条尚未核对')
  })

  it('临期时 prompt 提示内嵌截止后缀（与把关条同口径）', () => {
    expect(abolitionGatePromptNotice(summary({ total: 3, unchecked: 3, days_left: 1 })))
      .toContain('；⏰ 距投标截止还有 1 天')
    expect(abolitionGatePromptNotice(summary({ total: 3, unsatisfied: 3, days_left: -1 })))
      .toContain('；⏰ 投标截止时间已过 1 天')
  })
})
