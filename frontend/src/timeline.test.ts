import { describe, expect, it } from 'vitest'
import type { Milestone, MilestoneStatus, MilestoneType } from './api'
import {
  MILESTONE_ORDER,
  chainSummary,
  deviationMinutes,
  formatDeviation,
  milestoneLabel,
  milestoneTone,
  minutesToPlanned,
  parseLocal,
  sortMilestones,
} from './timeline'

/** Phase 38.5 — 时间控制台展示层纯函数测试（不渲染 DOM、不访问网络）。 */

const NOW = new Date(2026, 10, 5, 9, 0) // 2026-11-05 09:00

function m(over: Partial<Milestone> = {}): Milestone {
  return {
    id: 1,
    tenant_id: 3,
    milestone_type: 'submit' as MilestoneType,
    title: '递交投标文件',
    planned_at: '2026-11-05 09:00',
    actual_at: null,
    buffer_minutes: 0,
    status: 'pending' as MilestoneStatus,
    ...over,
  }
}

describe('parseLocal', () => {
  it('接受 "YYYY-MM-DD HH:MM" 与日期前缀格式', () => {
    expect(parseLocal('2026-11-05 09:30')?.getMinutes()).toBe(30)
    expect(parseLocal('2026-11-05')?.getHours()).toBe(0)
    expect(parseLocal('2026-11-05T09:00')?.getDate()).toBe(5)
  })

  it('空值与非法文本一律 null（不抛异常）', () => {
    expect(parseLocal(null)).toBeNull()
    expect(parseLocal('')).toBeNull()
    expect(parseLocal('下周三')).toBeNull()
    expect(parseLocal('2026/11/05')).toBeNull()
  })
})

describe('minutesToPlanned / deviation', () => {
  it('按分钟计算与计划的差值', () => {
    expect(minutesToPlanned(m({ planned_at: '2026-11-05 10:00' }), NOW)).toBe(60)
    expect(minutesToPlanned(m({ planned_at: '2026-11-05 08:00' }), NOW)).toBe(-60)
    expect(minutesToPlanned(m({ planned_at: null }), NOW)).toBeNull()
  })

  it('已完成节点用 actual 计算偏差，未完成用 now', () => {
    expect(deviationMinutes(
      m({ status: 'done', actual_at: '2026-11-05 09:30' }), NOW)).toBe(30)
    expect(deviationMinutes(
      m({ status: 'done', actual_at: '2026-11-05 08:30' }), NOW)).toBe(-30)
    // 未完成且计划时间已过 → 正偏差（逾期 60 分钟）
    expect(deviationMinutes(m({ planned_at: '2026-11-05 08:00' }), NOW)).toBe(60)
    expect(deviationMinutes(m({ status: 'done', actual_at: null }), NOW)).toBeNull()
  })

  it('偏差文案区分提前 / 逾期 / 准时', () => {
    expect(formatDeviation(m({ status: 'done', actual_at: '2026-11-05 09:00' }), NOW))
      .toBe('准时')
    expect(formatDeviation(m({ status: 'done', actual_at: '2026-11-05 09:45' }), NOW))
      .toBe('逾期 45 分钟')
    expect(formatDeviation(m({ status: 'done', actual_at: '2026-11-05 07:30' }), NOW))
      .toBe('提前 1 小时 30 分')
    expect(formatDeviation(m({ planned_at: null }), NOW)).toBe('—')
  })
})

describe('milestoneTone', () => {
  it('done / cancelled / missed 直接映射', () => {
    expect(milestoneTone(m({ status: 'done' }), NOW)).toBe('done')
    expect(milestoneTone(m({ status: 'cancelled' }), NOW)).toBe('cancelled')
    expect(milestoneTone(m({ status: 'missed' }), NOW)).toBe('missed')
  })

  it('pending 且计划时间已过 → missed（逾期红）', () => {
    expect(milestoneTone(m({ planned_at: '2026-11-05 08:00' }), NOW)).toBe('missed')
  })

  it('pending 且剩余在阈值内 → due（临期黄），超出 → pending', () => {
    expect(milestoneTone(m({ planned_at: '2026-11-05 10:00' }), NOW)).toBe('due')
    expect(milestoneTone(m({ planned_at: '2026-11-05 10:00' }), NOW, 30)).toBe('pending')
    expect(milestoneTone(m({ planned_at: '2026-11-06 09:00' }), NOW)).toBe('pending')
  })

  it('缺少计划时间不做猜测', () => {
    expect(milestoneTone(m({ planned_at: null }), NOW)).toBe('pending')
  })
})

describe('sortMilestones 与展示名', () => {
  it('按链路顺序排序，而非字典序', () => {
    const list = [
      m({ id: 7, milestone_type: 'submit' }),
      m({ id: 1, milestone_type: 'finalize' }),
      m({ id: 4, milestone_type: 'depart' }),
    ]
    expect(sortMilestones(list).map((x) => x.milestone_type)).toEqual(
      ['finalize', 'depart', 'submit'])
    expect(MILESTONE_ORDER[0]).toBe('finalize')
    expect(MILESTONE_ORDER[MILESTONE_ORDER.length - 1]).toBe('submit')
  })

  it('title 为空时按类型回退中文名', () => {
    expect(milestoneLabel(m({ title: '' }))).toBe('递交投标文件')
    expect(milestoneLabel(m({ milestone_type: 'print', title: '' }))).toBe('打印装订')
    expect(milestoneLabel(m({ title: '自定义节点' }))).toBe('自定义节点')
  })
})

describe('chainSummary', () => {
  it('按状态计数并给出下一个未完成的未来节点', () => {
    const list = [
      m({ id: 1, milestone_type: 'finalize', status: 'done',
          planned_at: '2026-11-01 09:00', actual_at: '2026-11-01 10:00' }),
      m({ id: 2, milestone_type: 'print', status: 'missed',
          planned_at: '2026-11-03 09:00' }),
      m({ id: 3, milestone_type: 'depart', status: 'pending',
          planned_at: '2026-11-05 12:00' }),
      m({ id: 4, milestone_type: 'submit', status: 'pending',
          planned_at: '2026-11-05 18:00' }),
      m({ id: 5, milestone_type: 'upload', status: 'cancelled',
          planned_at: '2026-11-05 17:00' }),
    ]
    const s = chainSummary(list, NOW)
    expect(s.total).toBe(5)
    expect(s.done).toBe(1)
    expect(s.missed).toBe(1)
    expect(s.pending).toBe(2)
    expect(s.cancelled).toBe(1)
    expect(s.nextPlannedAt).toBe('2026-11-05 12:00')
    expect(s.nextTitle).toBe('递交投标文件')
  })

  it('空链与全过期时 next 为空', () => {
    expect(chainSummary([], NOW).nextPlannedAt).toBeNull()
    const allPast = chainSummary(
      [m({ planned_at: '2026-11-01 09:00' })], NOW)
    expect(allPast.nextPlannedAt).toBeNull()
  })
})
