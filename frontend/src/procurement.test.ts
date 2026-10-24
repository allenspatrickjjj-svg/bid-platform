import { describe, expect, it } from 'vitest'
import type {
  InquiryLetter, LogisticsProgress, LogisticsRecord, MatchEvaluationItem,
} from './api'
import {
  LOGISTICS_STATUS_LABELS, MATCH_STATUS_LABELS,
  inquiryNeedsAttention, logisticsProgressText, matchTone, nextInquiryAction,
  sortLogistics, summarizeMatches,
} from './procurement'

/** Phase 39 — 采购闭环展示层纯函数测试（无 DOM / 无网络）。 */

function letter(over: Partial<InquiryLetter> = {}): InquiryLetter {
  return { id: 1, tenant_id: 3, topic: 't', question: 'q', status: 'DRAFT', ...over }
}

function record(over: Partial<LogisticsRecord> = {}): LogisticsRecord {
  return {
    id: 1, tenant_id: 3, record_type: 'package', status: 'planned',
    created_at: '2026-10-24 09:00', ...over,
  }
}

function item(over: Partial<MatchEvaluationItem> = {}): MatchEvaluationItem {
  return {
    candidate_id: 1, canonical_product_id: 1, requirement_id: 1,
    spec_id: 1, compliance_status: 'COMPLIANT', suggestion: 's', linked: true, ...over,
  }
}

describe('问询函派生', () => {
  it('生命周期下一步与后端一致', () => {
    expect(nextInquiryAction('DRAFT')).toBe('draft')
    expect(nextInquiryAction('SENT')).toBe('reply')
    expect(nextInquiryAction('REPLIED')).toBe('close')
    expect(nextInquiryAction('CLOSED')).toBeNull()
    expect(nextInquiryAction('CANCELLED')).toBeNull()
  })

  it('仅草稿与已发函需要跟进', () => {
    expect(inquiryNeedsAttention(letter({ status: 'DRAFT' }))).toBe(true)
    expect(inquiryNeedsAttention(letter({ status: 'SENT' }))).toBe(true)
    expect(inquiryNeedsAttention(letter({ status: 'REPLIED' }))).toBe(false)
    expect(inquiryNeedsAttention(letter({ status: 'CLOSED' }))).toBe(false)
  })
})

describe('递交留痕派生', () => {
  it('进度文案覆盖未完成/已完成', () => {
    const p: LogisticsProgress = {
      tender_id: 1, done_count: 2, total: 4, complete: false,
      next_missing: '最终递交',
      steps: [
        { record_type: 'package', label: '封装', done: true },
        { record_type: 'upload_receipt', label: '电子上传回执', done: true },
        { record_type: 'final_submit', label: '最终递交', done: false },
        { record_type: 'opening', label: '开标', done: false },
      ],
    }
    expect(logisticsProgressText(p)).toBe('已完成 2/4，下一步：最终递交')
    expect(logisticsProgressText({ ...p, done_count: 4, complete: true, next_missing: null }))
      .toBe('已完成 4/4，全过程已留痕')
    expect(logisticsProgressText(null)).toBe('—')
  })

  it('按发生时间升序排序，缺失时回退创建时间', () => {
    const rows = [
      record({ id: 3, occurred_at: '2026-11-05 10:00' }),
      record({ id: 1, created_at: '2026-10-24 08:00' }),
      record({ id: 2, occurred_at: '2026-11-05 08:30' }),
    ]
    expect(sortLogistics(rows).map((r) => r.id)).toEqual([1, 2, 3])
  })

  it('状态与类型文案齐备', () => {
    expect(LOGISTICS_STATUS_LABELS.planned).toBe('待确认')
    expect(LOGISTICS_STATUS_LABELS.done).toBe('已留痕')
    expect(LOGISTICS_STATUS_LABELS.cancelled).toBe('已取消')
  })
})

describe('指标比对派生', () => {
  it('合规结论 → 色调映射', () => {
    expect(matchTone('COMPLIANT')).toBe('green')
    expect(matchTone('UNKNOWN')).toBe('amber')
    expect(matchTone('DEVIATION')).toBe('red')
    expect(matchTone('NOT_COMPLIANT')).toBe('red')
    expect(matchTone('SOMETHING_ELSE')).toBe('gray')
  })

  it('中文结论标签', () => {
    expect(MATCH_STATUS_LABELS.COMPLIANT).toBe('符合')
    expect(MATCH_STATUS_LABELS.UNKNOWN).toBe('待判定')
  })

  it('汇总文案包含未关联计数', () => {
    const s = summarizeMatches([
      item({ requirement_id: 1 }),
      item({ requirement_id: 2, compliance_status: 'UNKNOWN' }),
      item({ requirement_id: 3, compliance_status: 'UNKNOWN', linked: false, spec_id: null }),
    ])
    expect(s.total).toBe(3)
    expect(s.compliant).toBe(1)
    expect(s.unknown).toBe(2)
    expect(s.unlinked).toBe(1)
    expect(s.text).toBe('比对 3 对 / 符合 1 / 待判定 2 / 未建立关联 1')
  })

  it('空集合给出可读文案', () => {
    expect(summarizeMatches([]).text).toBe('比对 0 对 / 符合 0')
  })
})
