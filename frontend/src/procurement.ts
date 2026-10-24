/** Phase 39 — 采购闭环展示层纯函数（问询函 / 递交物流 / 指标比对）。
 *
 * 约束：
 * - 前端不做业务判定：状态、合规结论、进度均来自服务端，本模块只做展示派生。
 * - 未知取值一律降级为「未知」而不是猜（`?? '未知'`）。
 */
import type {
  InquiryLetter, InquiryLetterStatus, LogisticsProgress, LogisticsRecord,
  LogisticsRecordType, LogisticsStatus, MatchEvaluationItem,
} from './api'

export const INQUIRY_STATUS_LABELS: Readonly<Record<InquiryLetterStatus, string>> = {
  DRAFT: '草稿',
  SENT: '已发函',
  REPLIED: '已回函',
  CLOSED: '已关闭',
  CANCELLED: '已取消',
}

export const INQUIRY_STATUS_TONES: Readonly<Record<InquiryLetterStatus, string>> = {
  DRAFT: 'gray',
  SENT: 'amber',
  REPLIED: 'blue',
  CLOSED: 'green',
  CANCELLED: 'gray',
}

export const LOGISTICS_TYPE_LABELS: Readonly<Record<LogisticsRecordType, string>> = {
  package: '封装',
  upload_receipt: '电子上传回执',
  final_submit: '最终递交',
  opening: '开标',
}

export const LOGISTICS_STATUS_LABELS: Readonly<Record<LogisticsStatus, string>> = {
  planned: '待确认',
  done: '已留痕',
  cancelled: '已取消',
}

export const LOGISTICS_STATUS_TONES: Readonly<Record<LogisticsStatus, string>> = {
  planned: 'amber',
  done: 'green',
  cancelled: 'gray',
}

export type InquiryAction = 'draft' | 'send' | 'reply' | 'close' | null

/** 下一步可执行动作（与后端生命周期一一对应）。 */
export function nextInquiryAction(status: InquiryLetterStatus): InquiryAction {
  if (status === 'DRAFT') return 'draft'
  if (status === 'SENT') return 'reply'
  if (status === 'REPLIED') return 'close'
  return null
}

/** 问询函是否需要我方主动跟进（草稿待发 / 已发待回函）。 */
export function inquiryNeedsAttention(letter: InquiryLetter): boolean {
  return letter.status === 'DRAFT' || letter.status === 'SENT'
}

/** 递交进度文案：「已完成 2/4，下一步：电子上传回执」。 */
export function logisticsProgressText(progress?: LogisticsProgress | null): string {
  if (!progress) return '—'
  const head = `已完成 ${progress.done_count}/${progress.total}`
  return progress.next_missing ? `${head}，下一步：${progress.next_missing}` : `${head}，全过程已留痕`
}

/** 物流记录排序：按发生时间/创建时间升序（与后端一致）。 */
export function sortLogistics(rows: readonly LogisticsRecord[]): LogisticsRecord[] {
  return [...rows].sort((a, b) => {
    const ka = a.occurred_at || a.created_at || ''
    const kb = b.occurred_at || b.created_at || ''
    if (ka === kb) return a.id - b.id
    return ka < kb ? -1 : 1
  })
}

export type MatchTone = 'green' | 'amber' | 'red' | 'gray'

/** 合规结论 → 展示色调（COMPLIANT 绿 / UNKNOWN 黄 / 偏离系红）。 */
export function matchTone(status: string): MatchTone {
  if (status === 'COMPLIANT') return 'green'
  if (status === 'UNKNOWN') return 'amber'
  if (status === 'PARTIAL' || status === 'DEVIATION') return 'red'
  if (status === 'NOT_COMPLIANT') return 'red'
  return 'gray'
}

export const MATCH_STATUS_LABELS: Readonly<Record<string, string>> = {
  COMPLIANT: '符合',
  UNKNOWN: '待判定',
  PARTIAL: '部分符合',
  DEVIATION: '偏离',
  NOT_COMPLIANT: '不符合',
}

export interface MatchSummary {
  total: number
  compliant: number
  unknown: number
  other: number
  unlinked: number
  /** 人读摘要：「比对 6 对：符合 3 / 待判定 3 / 未关联 1」。 */
  text: string
}

export function summarizeMatches(items: readonly MatchEvaluationItem[]): MatchSummary {
  const out: MatchSummary = {
    total: items.length, compliant: 0, unknown: 0, other: 0, unlinked: 0, text: '',
  }
  for (const item of items) {
    if (!item.linked) out.unlinked += 1
    if (item.compliance_status === 'COMPLIANT') out.compliant += 1
    else if (item.compliance_status === 'UNKNOWN') out.unknown += 1
    else out.other += 1
  }
  const parts = [`比对 ${out.total} 对`, `符合 ${out.compliant}`]
  if (out.unknown) parts.push(`待判定 ${out.unknown}`)
  if (out.other) parts.push(`偏离/部分 ${out.other}`)
  if (out.unlinked) parts.push(`未建立关联 ${out.unlinked}`)
  out.text = parts.join(' / ')
  return out
}
