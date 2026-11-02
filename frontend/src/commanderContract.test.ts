/**
 * 006D-R — commanderContract 纯函数助手单测（无前端权威、无副作用）。
 * 覆盖：源状态映射、命令可用性视图、advisory 判定、SITUATION/ATTENTION/NEXT ACTIONS 视图构建、
 * advisory 请求体白名单（禁服务端权威键）、API 表面常量（恰好 3、无 /commands/{id}/execute）。
 */
import { describe, it, expect } from 'vitest'
import {
  sourceAvailabilityMeta,
  commandAvailabilityView,
  isAdvisoryCommand,
  buildSituationView,
  buildAttentionView,
  buildNextActionsView,
  buildAdvisoryPayload,
  ADVISORY_COMMAND_ID,
  COMMANDER_API_COUNT,
  COMMANDER_API_PATHS,
  COMMANDER_FORBIDDEN_CLIENT_KEYS,
  type NextAction,
  type SituationResponse,
} from './commanderContract'

describe('源状态语义（诚实透传，DEGRADED 不翻写为 ready）', () => {
  it('AVAILABLE → 可用 / ok', () => {
    expect(sourceAvailabilityMeta('AVAILABLE')).toEqual({ label: '可用', tone: 'ok' })
  })
  it('EMPTY → 空数据 / warn', () => {
    expect(sourceAvailabilityMeta('EMPTY')).toEqual({ label: '空数据（尚无权威记录）', tone: 'warn' })
  })
  it('DEGRADED → 降级（源未接线）/ warn（绝不 ready）', () => {
    expect(sourceAvailabilityMeta('DEGRADED')).toEqual({ label: '降级（源未接线）', tone: 'warn' })
  })
  it('UNAVAILABLE → 不可用 / error', () => {
    expect(sourceAvailabilityMeta('UNAVAILABLE')).toEqual({ label: '不可用', tone: 'error' })
  })
})

describe('命令可用性视图', () => {
  it('AVAILABLE → available', () => {
    expect(commandAvailabilityView({ availability: 'AVAILABLE' } as NextAction).state).toBe('available')
  })
  it('PARTIAL → partial 且带走 fail_closed_reason', () => {
    const v = commandAvailabilityView({ availability: 'PARTIAL', fail_closed_reason: 'source-capability-unavailable' } as NextAction)
    expect(v).toMatchObject({ state: 'partial', note: 'source-capability-unavailable' })
  })
  it('UNAVAILABLE → unavailable 且带走 fail_closed_reason', () => {
    const v = commandAvailabilityView({ availability: 'UNAVAILABLE', fail_closed_reason: 'no_automated_bid_runtime' } as NextAction)
    expect(v).toMatchObject({ state: 'unavailable', note: 'no_automated_bid_runtime' })
  })
})

describe('isAdvisoryCommand', () => {
  it('仅 advisory.reanalyze.v1 为真', () => {
    expect(isAdvisoryCommand(ADVISORY_COMMAND_ID)).toBe(true)
    expect(isAdvisoryCommand('automated-bid.observe.v1')).toBe(false)
  })
})

describe('buildSituationView（12 维度，保留顺序与语义）', () => {
  const situation: SituationResponse = {
    project_scope: { name: '示例项目' },
    dimensions: {
      project: { source: 'projects', availability: 'AVAILABLE', reason: null, payload: {} },
      tender_analysis: { source: 'tenders', availability: 'DEGRADED', reason: 'source-not-wired', payload: null },
      scoring: { source: 'score_cards', availability: 'EMPTY', reason: 'authoritative source returned no data yet', payload: null },
      strategy: { source: 'strategies', availability: 'UNAVAILABLE', reason: 'x', payload: null },
    },
  }
  const rows = buildSituationView(situation)
  it('行数 = 维度数', () => {
    expect(rows).toHaveLength(4)
  })
  it('DEGRADED 不翻写为 ready（保留 warn 语义）', () => {
    const deg = rows.find((r) => r.key === 'tender_analysis')!
    expect(deg.availability).toBe('DEGRADED')
    expect(deg.meta.tone).toBe('warn')
  })
  it('标签映射生效', () => {
    expect(rows[0]!.label).toBe('项目基础')
    expect(rows[1]!.label).toBe('招标分析')
  })
})

describe('buildAttentionView', () => {
  it('携带 source_availability 元信息', () => {
    const rows = buildAttentionView([
      { source: 'tenders', reason: 'r', evidence: 'e', related_object: null, related_command_id: 'advisory.reanalyze.v1', related_next_action: null, source_availability: 'DEGRADED', severity: 'info' },
    ])
    expect(rows[0]!.source_meta?.tone).toBe('warn')
    expect(rows[0]!.related_command_id).toBe('advisory.reanalyze.v1')
  })
})

describe('buildNextActionsView（仅 advisory+AVAILABLE 可交互）', () => {
  const nextActions: NextAction[] = [
    { command_id: ADVISORY_COMMAND_ID, reason: '建议', affected_reference: null, evidence: null, execution_owner: 'business_ai', availability: 'AVAILABLE', human_gate: 'ai_advisory', result_authority: 'business_ai (advisory)', fail_closed_reason: null },
    { command_id: 'inquiry.candidate.materialize.request.v1', reason: 'x', affected_reference: null, evidence: null, execution_owner: null, availability: 'PARTIAL', human_gate: null, result_authority: null, fail_closed_reason: 'source-capability-unavailable' },
    { command_id: 'automated-bid.observe.v1', reason: 'x', affected_reference: null, evidence: null, execution_owner: null, availability: 'UNAVAILABLE', human_gate: null, result_authority: null, fail_closed_reason: 'no_automated_bid_runtime' },
    { command_id: 'automated-bid.retry.request.v1', reason: 'x', affected_reference: null, evidence: null, execution_owner: null, availability: 'UNAVAILABLE', human_gate: null, result_authority: null, fail_closed_reason: 'no_governed_retry_owner' },
    // D-18（2026-11-02）解冻：CMD-10 提醒权威已接入 → AVAILABLE。
    { command_id: 'reminder.create.request.v1', reason: 'x', affected_reference: null, evidence: null, execution_owner: 'reminder (reminder_service.py)', availability: 'AVAILABLE', human_gate: null, result_authority: 'Reminder', fail_closed_reason: null },
  ]
  const rows = buildNextActionsView(nextActions)
  it('advisory + AVAILABLE → interactive', () => {
    const adv = rows.find((r) => r.is_advisory)!
    expect(adv.interactive).toBe(true)
  })
  it('PARTIAL（CMD-06）不可交互，带走 fail_closed_reason', () => {
    const cmd06 = rows.find((r) => r.command_id === 'inquiry.candidate.materialize.request.v1')!
    expect(cmd06.interactive).toBe(false)
    expect(cmd06.availability_view.state).toBe('partial')
    expect(cmd06.availability_view.note).toBe('source-capability-unavailable')
  })
  it('UNAVAILABLE（CMD-07/08）不可交互', () => {
    // D-18：CMD-10 已解冻为 AVAILABLE，移出本组（其 display-only 断言见下一条）。
    for (const id of ['automated-bid.observe.v1', 'automated-bid.retry.request.v1']) {
      const r = rows.find((x) => x.command_id === id)!
      expect(r.interactive).toBe(false)
      expect(r.availability_view.state).toBe('unavailable')
    }
  })
  it('CMD-10 解冻后 AVAILABLE，但非 advisory → 仍 display-only', () => {
    // 守红线：interactive 仅授予「advisory + AVAILABLE」；ORCHESTRATION 命令
    // 即使可用也不得经 advisory-runs 提交。
    const cmd10 = rows.find((r) => r.command_id === 'reminder.create.request.v1')!
    expect(cmd10.availability_view.state).toBe('available')
    expect(cmd10.is_advisory).toBe(false)
    expect(cmd10.interactive).toBe(false)
  })
})

describe('buildAdvisoryPayload（白名单，绝不含服务端权威键）', () => {
  it('仅保留允许字段', () => {
    const p = buildAdvisoryPayload({ execution_mode: 'WORKBUDDY', instruction: '  请给建议  ', idempotency_key: 'k1' })
    expect(p).toEqual({ execution_mode: 'WORKBUDDY', instruction: '请给建议', idempotency_key: 'k1' })
  })
  it('可选字段缺省不出现', () => {
    const p = buildAdvisoryPayload({ execution_mode: 'PLATFORM_AI' })
    expect(p).not.toHaveProperty('instruction')
    expect(p).not.toHaveProperty('idempotency_key')
  })
  it('若存在禁用键则抛错（fail closed 守卫）', () => {
    // 构造一个带禁用键的对象以触发守卫（正常路径从不传入）。
    const bad = { execution_mode: 'WORKBUDDY' as const }
    ;(bad as Record<string, unknown>).task_type = 'analysis.suggest'
    expect(() => buildAdvisoryPayload(bad as never)).toThrow(/服务端权威键/)
  })
})

describe('Commander API 表面常量（恰好 3，无通用执行端点）', () => {
  it('COMMANDER_API_COUNT = 3', () => {
    expect(COMMANDER_API_COUNT).toBe(3)
  })
  it('路径恰好 3 且不含 /commands/{id}/execute', () => {
    expect(COMMANDER_API_PATHS).toHaveLength(3)
    expect(COMMANDER_API_PATHS.some((p) => p.includes('/commands/'))).toBe(false)
  })
  it('COMMANDER_FORBIDDEN_CLIENT_KEYS 含全部 9 个权威键', () => {
    for (const k of ['task_type', 'business_refs', 'requested_by', 'tenant_id', 'actor', 'formal_target', 'provider', 'model', 'context_builder']) {
      expect(COMMANDER_FORBIDDEN_CLIENT_KEYS).toContain(k)
    }
  })
})
