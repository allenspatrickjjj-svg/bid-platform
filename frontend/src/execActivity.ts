/** Phase 41 — AI 执行可观测性纯函数（轮询节奏 / 尝试日志 / 状态派生）。
 *
 * 约束：
 * - 只做展示派生，**不**产生新的执行权威：状态、尝试记录、心跳均来自服务端。
 * - 未知取值一律降级为「未知」，不猜测为成功/失败。
 */

/** 轮询节奏（毫秒）。10s 与后端 projection 读代价匹配，避免过度请求。 */
export const POLL_INTERVAL_MS = 10_000

// 覆盖内部任务（AIJob）与外部派发/尝试两套状态词表：
// - 内部：completed / failed / cancelled
// - 外部尝试：PROCESSED / DEPOSITED / EXPIRED（SUBMITTED/LEASED/RUNNING 仍会继续流转）
export const TERMINAL_STATUSES = [
  'completed', 'failed', 'cancelled', 'processed', 'deposited', 'expired',
] as const

export function isTerminalStatus(status?: string | null): boolean {
  if (!status) return false
  // 内部词表小写（completed），外部尝试词表大写（PROCESSED）→ 统一大小写后判定。
  return (TERMINAL_STATUSES as readonly string[]).includes(status.trim().toLowerCase())
}

export interface PollableJob { status?: string | null }
export interface PollableDispatch { status?: string | null; attempts?: Array<{ status?: string | null }> }

/**
 * 是否需要继续轮询：存在非终态任务/派发/尝试时保持自动刷新；
 * 全部终态时停止轮询，避免无意义请求。
 */
export function hasActiveWork(
  jobs: readonly PollableJob[],
  dispatches: readonly PollableDispatch[],
): boolean {
  if (jobs.some((j) => !isTerminalStatus(j.status))) return true
  for (const d of dispatches) {
    if (!isTerminalStatus(d.status)) return true
    for (const a of d.attempts || []) {
      if (!isTerminalStatus(a.status)) return true
    }
  }
  return false
}

/** 服务端时间戳格式化（HH:MM:SS）；无效输入返回 '—'。 */
export function formatSyncedAt(date?: Date | null): string {
  if (!date || Number.isNaN(date.getTime())) return '—'
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}`
}

const ATTEMPT_LABELS: Readonly<Record<string, string>> = {
  READY: '待执行',
  LEASED: '已领取',
  RUNNING: '执行中',
  SUBMITTED: '已回传',
  PROCESSED: '已处理',
  DEPOSITED: '已入库',
  FAILED: '失败',
  EXPIRED: '租约过期',
  CANCELLED: '已取消',
}

export function attemptLabel(status?: string | null): string {
  if (!status) return '未知'
  return ATTEMPT_LABELS[status] ?? status
}

const ATTEMPT_TONES: Readonly<Record<string, string>> = {
  READY: 'gray',
  LEASED: 'blue',
  RUNNING: 'blue',
  SUBMITTED: 'amber',
  PROCESSED: 'green',
  DEPOSITED: 'green',
  FAILED: 'red',
  EXPIRED: 'red',
  CANCELLED: 'gray',
}

export function attemptTone(status?: string | null): string {
  if (!status) return 'gray'
  return ATTEMPT_TONES[status] ?? 'gray'
}

export interface AttemptLike {
  attempt_no?: number | string | null
  status?: string | null
  executor?: string | null
  heartbeat_at?: string | null
  lease_expires_at?: string | null
  created_at?: string | null
  error?: string | null
  note?: string | null
}

/**
 * 单条尝试的「日志行」：执行器 + 心跳 + 租约 + 错误/备注。
 * 缺失字段不补造，返回 空串 表示无附加信息。
 */
export function describeAttempt(attempt: AttemptLike): string {
  const parts: string[] = []
  if (attempt.executor) parts.push(`执行器 ${attempt.executor}`)
  if (attempt.heartbeat_at) parts.push(`心跳 ${attempt.heartbeat_at}`)
  if (attempt.lease_expires_at) parts.push(`租约至 ${attempt.lease_expires_at}`)
  const trouble = (attempt.error || attempt.note || '').trim()
  if (trouble) parts.push(trouble)
  return parts.join(' · ')
}

/** 派发尝试按 attempt_no 升序（服务端已排序，此处兜底）。 */
export function sortAttempts<T extends AttemptLike>(attempts: readonly T[]): T[] {
  return [...attempts].sort((a, b) => Number(a.attempt_no ?? 0) - Number(b.attempt_no ?? 0))
}

/** 轮询状态文案（用于页面顶部的同步条）。 */
export function pollStatusText(opts: {
  polling: boolean
  active: boolean
  lastSyncedAt?: Date | null
}): string {
  const stamp = formatSyncedAt(opts.lastSyncedAt)
  if (!opts.polling) return `自动刷新已关闭 · 最后更新 ${stamp}`
  if (!opts.active) return `无进行中任务，自动刷新暂停 · 最后更新 ${stamp}`
  return `自动刷新中（${POLL_INTERVAL_MS / 1000}s）· 最后更新 ${stamp}`
}
