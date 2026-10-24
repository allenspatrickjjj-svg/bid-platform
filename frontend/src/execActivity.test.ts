import { describe, expect, it } from 'vitest'
import {
  POLL_INTERVAL_MS, attemptLabel, attemptTone, describeAttempt,
  formatSyncedAt, hasActiveWork, isTerminalStatus, pollStatusText, sortAttempts,
} from './execActivity'

/** Phase 41 — AI 执行可观测性纯函数测试（无 DOM / 无网络）。 */

describe('轮询判定', () => {
  it('终态集合', () => {
    expect(isTerminalStatus('completed')).toBe(true)
    expect(isTerminalStatus('failed')).toBe(true)
    expect(isTerminalStatus('cancelled')).toBe(true)
    expect(isTerminalStatus('running')).toBe(false)
    expect(isTerminalStatus('awaiting_review')).toBe(false)
    expect(isTerminalStatus(null)).toBe(false)
  })

  it('存在非终态任务即继续轮询', () => {
    expect(hasActiveWork([{ status: 'running' }], [])).toBe(true)
    expect(hasActiveWork([{ status: 'pending' }], [])).toBe(true)
  })

  it('派发或其尝试非终态也算活跃', () => {
    expect(hasActiveWork([{ status: 'completed' }], [{ status: 'READY' }])).toBe(true)
    expect(hasActiveWork([{ status: 'completed' }], [
      { status: 'RUNNING', attempts: [{ status: 'LEASED' }] },
    ])).toBe(true)
  })

  it('全部终态则停止轮询', () => {
    expect(hasActiveWork([{ status: 'completed' }, { status: 'failed' }], [
      { status: 'PROCESSED', attempts: [{ status: 'PROCESSED' }] },
    ])).toBe(false)
    expect(hasActiveWork([], [])).toBe(false)
  })

  it('轮询间隔为 10s（与后端投影读代价匹配）', () => {
    expect(POLL_INTERVAL_MS).toBe(10_000)
  })
})

describe('同步时间与状态文案', () => {
  it('时间格式化为 HH:MM:SS', () => {
    expect(formatSyncedAt(new Date(2026, 9, 24, 15, 6, 45))).toBe('15:06:45')
    expect(formatSyncedAt(null)).toBe('—')
    expect(formatSyncedAt(new Date('invalid'))).toBe('—')
  })

  it('三种同步态文案', () => {
    const at = new Date(2026, 9, 24, 15, 6, 45)
    expect(pollStatusText({ polling: false, active: true, lastSyncedAt: at }))
      .toBe('自动刷新已关闭 · 最后更新 15:06:45')
    expect(pollStatusText({ polling: true, active: false, lastSyncedAt: at }))
      .toBe('无进行中任务，自动刷新暂停 · 最后更新 15:06:45')
    expect(pollStatusText({ polling: true, active: true, lastSyncedAt: at }))
      .toBe('自动刷新中（10s）· 最后更新 15:06:45')
  })
})

describe('尝试日志派生', () => {
  it('状态标签与色调（未知不猜）', () => {
    expect(attemptLabel('RUNNING')).toBe('执行中')
    expect(attemptLabel('EXPIRED')).toBe('租约过期')
    expect(attemptLabel('WEIRD')).toBe('WEIRD')
    expect(attemptLabel(null)).toBe('未知')
    expect(attemptTone('PROCESSED')).toBe('green')
    expect(attemptTone('FAILED')).toBe('red')
    expect(attemptTone('WEIRD')).toBe('gray')
  })

  it('日志行只拼接真实存在的字段', () => {
    expect(describeAttempt({})).toBe('')
    expect(describeAttempt({
      executor: 'WorkBuddy', heartbeat_at: '2026-10-24 15:00',
      lease_expires_at: '2026-10-24 15:10',
    })).toBe('执行器 WorkBuddy · 心跳 2026-10-24 15:00 · 租约至 2026-10-24 15:10')
    expect(describeAttempt({ executor: 'X', error: '超时' })).toBe('执行器 X · 超时')
    expect(describeAttempt({ note: '人工补录' })).toBe('人工补录')
  })

  it('按 attempt_no 升序兜底排序', () => {
    const rows = [{ attempt_no: 2 }, { attempt_no: 1 }, { attempt_no: null }]
    expect(sortAttempts(rows).map((r) => r.attempt_no)).toEqual([null, 1, 2])
  })
})
