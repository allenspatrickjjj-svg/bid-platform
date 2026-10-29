/** Phase 58–63 — 废标/否决自查清单「人工把关」投影纯函数（只读展示派生）。
 *
 * 治理红线（贯穿 Phase 58–63，永久有效）：
 * - 核对状态只能人工设置：解析 / simulated / doc_autofill 绝不写状态，绝不自动判定废标。
 * - 本模块零请求、零写、零迁移：所有数字（total / satisfied / unsatisfied / unchecked /
 *   days_left / bid_deadline / pressure）均来自后端 abolition_check_overview（单一真相，
 *   与 Tender.bid_deadline 同库口径），前端只做展示派生，页面禁 new Date() 自算。
 * - 严重度口径：不满足 > 未核 > 全清；无自查项（total=0）不属于任何核对态，
 *   不制造虚假的安全感（「没有自查项」≠「核对已清」）。
 * - 临期窗口：days_left ≤ 7（含已过截止）；无截止（None）不预警、不编造天数。
 * - 一切投影仅作人工把关提示：不触发提醒/推送，不阻断任何递交操作。
 */
import type { AbolitionCheckTenderSummary } from './api'

/* ------------------------------------------------------------------
 * Phase 60–62：投标截止倒计时 × 自查核对的临期风险投影
 * （自 TenderCenter.tsx 抽取，行为零变化；Phase 63 递交前把关同口径复用）
 * ------------------------------------------------------------------ */

/** 临期窗口（含已截止）；days_left 为 None（无截止/不可解析）时恒 false。 */
export const ABOLISH_DEADLINE_WINDOW_DAYS = 7

/** 徽标旁倒计时芯片（纯展示派生）：仅临期且仍有待办时出现。 */
export type AbolitionDeadlineChip = { cls: string; text: string; title: string }

/** 临期窗口（含已过截止）；无 summary / days_left 为 None → 不预警。 */
export const abolishDeadlineUrgent = (s?: AbolitionCheckTenderSummary): boolean => {
  if (!s || s.days_left == null) return false
  return s.days_left <= ABOLISH_DEADLINE_WINDOW_DAYS
}

/** 待办 = 未核 + 不满足（已全清即无待办，不打扰）。 */
export const abolishDeadlinePending = (s: AbolitionCheckTenderSummary): number =>
  s.unchecked + s.unsatisfied

/** 徽标旁倒计时芯片（纯函数）：非临期 / 无待办 → null（不出现）。 */
export const abolishDeadlineChip = (s?: AbolitionCheckTenderSummary): AbolitionDeadlineChip | null => {
  if (!s) return null
  const days = s.days_left
  if (days == null || days > ABOLISH_DEADLINE_WINDOW_DAYS) return null
  if (abolishDeadlinePending(s) <= 0) return null
  const cls = days < 0 ? 'is-overdue' : (days <= 3 ? 'is-critical' : 'is-soon')
  const text = days < 0 ? '⏰ 已截止' : (days === 0 ? '⏰ 今天' : `⏰ T-${days}`)
  const title = `投标截止：${s.bid_deadline || '未设置'}；`
    + (days < 0 ? `已过 ${-days} 天` : (days === 0 ? '今天截止' : `还有 ${days} 天`))
    + `；未核 ${s.unchecked} · 不满足 ${s.unsatisfied}（系统仅提示，不自动判定废标）`
  return { cls, text, title }
}

/** 明细面板倒计时行文案（纯派生）：无截止/不可解析 → 明示，不编造天数。 */
export const abolishDeadlineText = (s: AbolitionCheckTenderSummary): string => {
  if (s.days_left == null) {
    return s.bid_deadline
      ? `⏰ 投标截止时间「${s.bid_deadline}」无法解析，未纳入倒计时`
      : '⏰ 未设置投标截止时间'
  }
  if (s.days_left < 0) return `⏰ 投标截止时间已过 ${-s.days_left} 天`
  if (s.days_left === 0) return '⏰ 今天投标截止'
  return `⏰ 距投标截止还有 ${s.days_left} 天`
}

/* ------------------------------------------------------------------
 * Phase 63：递交前人工把关投影（复用 Phase 60/62 既有只读 overview 数据）
 *
 * 落点：递交留痕面板（TimelineWorkspace LogisticsSection）——「投标前最后
 * 人工关口」。仅提示、不阻断：登记封装/上传回执/最终递交的操作照常可用，
 * 提示条与 prompt 前置文案只是把当前自查核对态投影到递交动作之前。
 * ------------------------------------------------------------------ */

export type AbolitionGateTone = 'risk' | 'pending' | 'clear'

export interface AbolitionGateView {
  tone: AbolitionGateTone
  /** 组合类修饰（is-risk / is-pending / is-clear），由调用方拼到容器类后 */
  cls: string
  /** 主文案（含红线声明） */
  text: string
  /** 截止后缀（仅临期 ≤7 天含已过）；无截止 / 不可解析 / 非临期 → null */
  deadline: string | null
}

/** 递交前人工把关投影（纯函数）：
 * - 无 summary 或 total ≤ 0（无自查项）→ null：零打扰，不制造虚假安全感；
 * - 有「不满足」→ risk；还有「未核」→ pending；全部核对且满足 → clear；
 * - 截止后缀仅临期时追加（复用明细倒计时文案口径）。 */
export function abolitionGateView(s?: AbolitionCheckTenderSummary | null): AbolitionGateView | null {
  if (!s || s.total <= 0) return null
  const deadline = abolishDeadlineUrgent(s) ? abolishDeadlineText(s) : null
  if (s.unsatisfied > 0) {
    return {
      tone: 'risk',
      cls: 'is-risk',
      text: `⛔ 递交前人工把关：本招标废标/否决自查共 ${s.total} 条，其中 ${s.unsatisfied} 条核对为「不满足」，存在废标/否决风险，请重点处置后再递交（系统仅提示，不自动判定废标，不阻断递交）。`,
      deadline,
    }
  }
  if (s.unchecked > 0) {
    return {
      tone: 'pending',
      cls: 'is-pending',
      text: `⚠️ 递交前人工把关：本招标废标/否决自查共 ${s.total} 条，还有 ${s.unchecked} 条尚未核对，请在递交前逐条人工核对（系统仅提示，不自动判定废标，不阻断递交）。`,
      deadline,
    }
  }
  return {
    tone: 'clear',
    cls: 'is-clear',
    text: `✅ 递交前人工把关：本招标 ${s.total} 条废标/否决自查项均已人工核对且满足。系统仅作提示，不自动判定废标，不阻断递交。`,
    deadline,
  }
}

/** 递交动作 prompt 的前置提示（纯函数）：
 * - 无 summary / 无自查项 / 已全清 → null（不打扰）；
 * - risk / pending → 一段可前置到 window.prompt 消息的文案（含截止后缀）。 */
export function abolitionGatePromptNotice(s?: AbolitionCheckTenderSummary | null): string | null {
  const v = abolitionGateView(s)
  if (!v || v.tone === 'clear' || !s) return null
  const dl = v.deadline ? `；${v.deadline}` : ''
  if (v.tone === 'risk') {
    return `⛔ 递交前人工把关：本招标废标/否决自查共 ${s.total} 条，其中 ${s.unsatisfied} 条核对为「不满足」，存在废标/否决风险，请确认已知悉并处置后再递交${dl}（系统仅提示，不自动判定废标，不阻断递交）。`
  }
  return `⚠️ 递交前人工把关：本招标废标/否决自查共 ${s.total} 条，还有 ${s.unchecked} 条尚未核对，请在递交前逐条人工核对${dl}（系统仅提示，不自动判定废标，不阻断递交）。`
}
