/** Phase 38 — 项目时间控制的纯函数层（可单测、无 DOM 依赖）。
 *
 * 设计约束：
 * - 前端**不做**倒排计算：planned_at 一律来自服务端（同一 buffer 表、可复算）。
 *   这里只做展示派生（状态色调、延迟分钟、链路汇总），不产生业务事实。
 * - 时间列是 "YYYY-MM-DD HH:MM" 文本，解析失败一律降级为 null（不抛异常、
 *   不猜测），避免一条脏数据打断整块面板。
 */
import type { Milestone, MilestoneStatus, MilestoneType } from './api'

/** 投标作业的固定先后顺序（与后端 BACKPLAN_CHAIN 一致）。 */
export const MILESTONE_ORDER: readonly MilestoneType[] = [
  'finalize', 'print', 'package', 'depart', 'arrive', 'upload', 'submit',
]

export const MILESTONE_LABELS: Readonly<Record<MilestoneType, string>> = {
  finalize: '方案定稿',
  print: '打印装订',
  package: '封装盖章',
  depart: '出发',
  arrive: '到达现场',
  upload: '电子上传',
  submit: '递交投标文件',
}

export const MILESTONE_STATUS_LABELS: Readonly<Record<MilestoneStatus, string>> = {
  pending: '待完成',
  done: '已完成',
  missed: '已逾期',
  cancelled: '已取消',
}

export type MilestoneTone = 'done' | 'missed' | 'due' | 'pending' | 'cancelled'

export const TONE_LABELS: Readonly<Record<MilestoneTone, string>> = {
  done: '已完成',
  missed: '逾期未完成',
  due: '临期',
  pending: '待完成',
  cancelled: '已取消',
}

/** 解析 "YYYY-MM-DD HH:MM" / "YYYY-MM-DD"；非法 → null。 */
export function parseLocal(value?: string | null): Date | null {
  if (!value) return null
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/.exec(value.trim())
  if (!m) return null
  const [, y, mo, d, h, mi] = m
  if (!y || !mo || !d) return null
  const hour = h ? Number(h) : 0
  const minute = mi ? Number(mi) : 0
  const dt = new Date(Number(y), Number(mo) - 1, Number(d), hour, minute)
  return Number.isNaN(dt.getTime()) ? null : dt
}

/** 距计划时间的分钟数（正=还有多久，负=已过去多久）；无计划时间 → null。 */
export function minutesToPlanned(m: Milestone, now: Date): number | null {
  const planned = parseLocal(m.planned_at)
  if (!planned) return null
  return Math.round((planned.getTime() - now.getTime()) / 60000)
}

/**
 * 展示色调（不改变状态，仅用于高亮）：
 * - done / cancelled 直接映射；
 * - missed 或「pending 且计划时间已过」→ missed（逾期红）；
 * - pending 且剩余 ≤ dueSoonMinutes → due（临期黄）；
 * - 其余 pending。
 */
export function milestoneTone(m: Milestone, now: Date, dueSoonMinutes = 120): MilestoneTone {
  if (m.status === 'done') return 'done'
  if (m.status === 'cancelled') return 'cancelled'
  if (m.status === 'missed') return 'missed'
  const left = minutesToPlanned(m, now)
  if (left === null) return 'pending'
  if (left < 0) return 'missed'
  return left <= dueSoonMinutes ? 'due' : 'pending'
}

/** 相对计划的偏差（分钟）：完成时 = actual - planned；未完成时 = now - planned。 */
export function deviationMinutes(m: Milestone, now: Date): number | null {
  const planned = parseLocal(m.planned_at)
  if (!planned) return null
  const actual = parseLocal(m.actual_at)
  const ref = actual ?? (m.status === 'done' ? null : now)
  if (!ref) return null
  return Math.round((ref.getTime() - planned.getTime()) / 60000)
}

/** 偏差的可读文案（提前 / 逾期 / 准时）。 */
export function formatDeviation(m: Milestone, now: Date): string {
  const dev = deviationMinutes(m, now)
  if (dev === null) return '—'
  if (dev === 0) return '准时'
  const abs = Math.abs(dev)
  const text = abs >= 60
    ? `${Math.floor(abs / 60)} 小时${abs % 60 ? ` ${abs % 60} 分` : ''}`
    : `${abs} 分钟`
  return dev < 0 ? `提前 ${text}` : `逾期 ${text}`
}

/** 按链路顺序排序（未知类型排末尾，再按计划时间）。 */
export function sortMilestones(list: readonly Milestone[]): Milestone[] {
  const rank = (t: MilestoneType): number => {
    const i = MILESTONE_ORDER.indexOf(t)
    return i < 0 ? MILESTONE_ORDER.length : i
  }
  return [...list].sort((a, b) => {
    const byChain = rank(a.milestone_type) - rank(b.milestone_type)
    if (byChain !== 0) return byChain
    const pa = parseLocal(a.planned_at)
    const pb = parseLocal(b.planned_at)
    if (pa && pb) return pa.getTime() - pb.getTime()
    return 0
  })
}

export interface ChainSummary {
  total: number
  done: number
  missed: number
  pending: number
  cancelled: number
  /** 下一个待完成的计划时间（文本原样，供"最近节点"展示）；无 → null。 */
  nextPlannedAt: string | null
  nextTitle: string | null
}

export function chainSummary(list: readonly Milestone[], now: Date): ChainSummary {
  const out: ChainSummary = {
    total: list.length, done: 0, missed: 0, pending: 0, cancelled: 0,
    nextPlannedAt: null, nextTitle: null,
  }
  let best: { at: number; text: string; title: string } | null = null
  for (const m of list) {
    out[m.status] += 1
    if (m.status !== 'pending') continue
    const planned = parseLocal(m.planned_at)
    if (!planned) continue
    const at = planned.getTime()
    if (at < now.getTime()) continue          // 已过期待完成不算"下一个"
    if (!best || at < best.at) {
      best = { at, text: String(m.planned_at ?? ''), title: m.title }
    }
  }
  if (best) {
    out.nextPlannedAt = best.text
    out.nextTitle = best.title
  }
  return out
}

/** 里程碑展示名（后端 title 优先，缺失时按类型兜底）。 */
export function milestoneLabel(m: Milestone): string {
  return (m.title && m.title.trim()) || MILESTONE_LABELS[m.milestone_type] || m.milestone_type
}
