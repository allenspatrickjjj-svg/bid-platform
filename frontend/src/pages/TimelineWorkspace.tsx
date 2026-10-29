import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  PageTitle, Panel, Tag, EmptyBlock, LoadingBlock, notify,
} from '../components'
import { api, defaultTenant } from '../api'
import type {
  AbolitionCheckOverview, BackplanResult, LogisticsCreateInput, LogisticsProgress,
  LogisticsRecord, Milestone, Reminder,
} from '../api'
import {
  LOGISTICS_STATUS_LABELS, LOGISTICS_STATUS_TONES, LOGISTICS_TYPE_LABELS,
  logisticsProgressText, sortLogistics,
} from '../procurement'
import {
  MILESTONE_LABELS, MILESTONE_STATUS_LABELS, TONE_LABELS,
  chainSummary, formatDeviation, milestoneLabel, milestoneTone,
  sortMilestones,
} from '../timeline'
import {
  abolitionGatePromptNotice, abolitionGateView, type AbolitionGateView,
} from '../abolition'

/* ------------------------------------------------------------------
 * Phase 38 — 项目时间控制台（/timeline）
 *
 * 覆盖 spec 验收两条：可由 bid_deadline 倒排各里程碑并主动提醒；计划 vs 实际可视。
 *
 * 红线（与后端一致，前端不得越权）：
 * - planned_at 一律读服务端倒排结果，前端不做任何时间推算；
 * - actual_at 只能经 `complete` 端点由服务端写入；本页不提供"直接改状态"入口；
 * - 提醒只有 in_app 渠道（不接外部邮件/短信）；
 * - 倒排默认不覆盖人工调整：重算需显式二次确认（replan=true）。
 *
 * TD-13：内联样式已收敛至 styles.css 的 tl-* 语义类。
 * ------------------------------------------------------------------ */

interface CanonicalTender {
  tender_id: number
  code?: string | null
  title?: string | null
}

const TONE_CLASS: Readonly<Record<string, string>> = {
  done: 'tl-row-done',
  missed: 'tl-row-missed',
  due: 'tl-row-due',
  pending: 'tl-row-pending',
  cancelled: 'tl-row-cancelled',
}

const TAG_TONE: Readonly<Record<string, string>> = {
  done: 'green',
  missed: 'red',
  due: 'amber',
  pending: 'blue',
  cancelled: 'gray',
}

/* Phase 39.1 — 递交留痕（复用里程碑域：里程碑=计划，物流记录=实际发生）
 * 红线：确认留痕的 confirmed_by 由服务端写入；前端不提供改状态的入口。
 *
 * Phase 63 — 递交前人工把关（additive，只读投影）：
 * 把关条与 prompt 前置提示均由 abolition.ts 纯函数派生（数据源自 Phase 60
 * 既有只读端点 abolition_check_overview），仅提示、不阻断任何递交操作。 */
// 类名经辅助函数生成（勿改为模板字符串直接内联 className——design-system
// 守卫的类名收集正则会被 `${}` 内的引号截断，误报「类未定义」）。
const lgGateCls = (cls: string) => `lg-abol-gate ${cls}`
function LogisticsSection({
  tenderId, onChanged, gate, gateNotice,
}: {
  tenderId: number | null
  onChanged?: () => void
  gate?: AbolitionGateView | null
  gateNotice?: string | null
}) {
  const [rows, setRows] = useState<LogisticsRecord[]>([])
  const [progress, setProgress] = useState<LogisticsProgress | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    if (tenderId == null) { setRows([]); setProgress(null); return }
    try {
      const [list, prog] = await Promise.all([
        api.lgListRecords({ tender_id: tenderId }, defaultTenant()),
        api.lgProgress(tenderId, defaultTenant()),
      ])
      setRows(sortLogistics(list.items))
      setProgress(prog)
    } catch (e) {
      setError((e as Error).message || '递交留痕加载失败')
    }
  }, [tenderId])

  useEffect(() => { void load() }, [load])

  const create = async (recordType: 'package' | 'upload_receipt' | 'final_submit' | 'opening') => {
    if (tenderId == null) return
    const label = LOGISTICS_TYPE_LABELS[recordType]
    const basePrompt = recordType === 'package' ? '封装：填写承运方或经办人（留痕证据）'
      : recordType === 'upload_receipt' ? '电子上传：填写回执编号'
        : recordType === 'final_submit' ? '最终递交：填写回执编号（现场递交可填“现场”）'
          : '开标：填写开标地点'
    // Phase 63：递交前人工把关提示——仅前置到 package / upload_receipt /
    // final_submit 三类递交窗口内的动作；opening（开标）已过递交窗口，不加提示。
    // 仅文案前置：不校验、不拦截、不改变任何写入语义。
    const notice = recordType === 'opening' ? null : gateNotice
    const asked = window.prompt(notice ? `${notice}\n${basePrompt}` : basePrompt, '')
    if (asked === null) return
    const payload: LogisticsCreateInput = { record_type: recordType, tender_id: tenderId }
    if (recordType === 'package') payload.carrier = asked.trim()
    if (recordType === 'upload_receipt') { payload.receipt_no = asked.trim(); payload.receipt_channel = 'electronic' }
    if (recordType === 'final_submit') {
      payload.receipt_no = asked.trim()
      payload.receipt_channel = asked.includes('现场') ? 'onsite' : 'courier'
    }
    if (recordType === 'opening') payload.location = asked.trim()
    setBusy(true); setError('')
    try {
      await api.lgCreateRecord(payload, defaultTenant())
      notify(`${label}记录已登记（待确认留痕）`, 'ok')
      await load(); onChanged?.()
    } catch (e) {
      setError((e as Error).message || `${label}登记失败`)
    } finally { setBusy(false) }
  }

  const confirm = async (row: LogisticsRecord) => {
    if (!window.confirm(`确认「${LOGISTICS_TYPE_LABELS[row.record_type]}」已实际发生？确认人由服务端记录。`)) return
    setBusy(true); setError('')
    try {
      await api.lgConfirmRecord(row.id, {}, defaultTenant())
      notify('已确认留痕', 'ok')
      await load(); onChanged?.()
    } catch (e) {
      setError((e as Error).message || '确认失败')
    } finally { setBusy(false) }
  }

  const cancel = async (row: LogisticsRecord) => {
    if (!window.confirm('确认取消该记录？')) return
    setBusy(true); setError('')
    try {
      await api.lgCancelRecord(row.id, defaultTenant())
      notify('记录已取消', 'ok')
      await load(); onChanged?.()
    } catch (e) {
      setError((e as Error).message || '取消失败')
    } finally { setBusy(false) }
  }

  return (
    <Panel title="递交留痕（封装 / 上传回执 / 最终递交 / 开标）"
           extra={logisticsProgressText(progress)}>
      {/* Phase 63：递交前人工把关提示条（只读投影；仅提示，不阻断递交）。
          无 summary / 无自查项（total=0）→ 不渲染，零打扰不制造虚假安全感。 */}
      {gate && (
        <div className={lgGateCls(gate.cls)} role="note">
          <span>{gate.text}</span>
          {gate.deadline && <span className="lg-abol-gate-dl">（{gate.deadline}）</span>}
        </div>
      )}
      <div className="lg-toolbar">
        <button type="button" className="tl-btn-sm" disabled={busy || tenderId == null}
                onClick={() => create('package')}>登记封装</button>
        <button type="button" className="tl-btn-sm" disabled={busy || tenderId == null}
                onClick={() => create('upload_receipt')}>登记上传回执</button>
        <button type="button" className="tl-btn-sm" disabled={busy || tenderId == null}
                onClick={() => create('final_submit')}>登记最终递交</button>
        <button type="button" className="tl-btn-sm" disabled={busy || tenderId == null}
                onClick={() => create('opening')}>登记开标</button>
      </div>
      {progress && (
        <div className="lg-steps">
          {progress.steps.map((step) => (
            <span key={step.record_type}
                  className={`lg-step ${step.done ? 'lg-step-done' : 'lg-step-todo'}`}>
              {step.done ? '✅' : '○'} {step.label}
            </span>
          ))}
        </div>
      )}
      {error && <div className="tl-error">{error}</div>}
      {rows.length === 0 ? (
        <EmptyBlock compact>
          暂无递交留痕。按「封装 → 上传回执/最终递交 → 开标」顺序登记并确认；
          系统会校验先后顺序，确保全过程可追溯。
        </EmptyBlock>
      ) : (
        <table className="tl-table">
          <thead>
            <tr>
              <th className="tl-th">类型</th>
              <th className="tl-th">状态</th>
              <th className="tl-th">发生时间</th>
              <th className="tl-th">证据（承运/单号/回执/地点）</th>
              <th className="tl-th">确认人</th>
              <th className="tl-th">操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td className="tl-td">{LOGISTICS_TYPE_LABELS[row.record_type]}</td>
                <td className="tl-td">
                  <Tag tone={LOGISTICS_STATUS_TONES[row.status]}>{LOGISTICS_STATUS_LABELS[row.status]}</Tag>
                </td>
                <td className="tl-td tl-mono">{row.occurred_at ?? '—'}</td>
                <td className="tl-td tl-sub">
                  {[row.carrier, row.tracking_no, row.receipt_no, row.location, row.handler]
                    .filter((v): v is string => Boolean(v && String(v).trim()))
                    .join(' / ') || '—'}
                </td>
                <td className="tl-td tl-sub">{row.confirmed_by ?? '—'}</td>
                <td className="tl-td">
                  <div className="tl-actions">
                    {row.status === 'planned' && (
                      <button type="button" className="tl-btn-sm" disabled={busy}
                              onClick={() => confirm(row)}>确认留痕</button>
                    )}
                    {row.status === 'planned' && (
                      <button type="button" className="tl-btn-sm tl-btn-danger" disabled={busy}
                              onClick={() => cancel(row)}>取消</button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}

export default function TimelineWorkspace() {
  const [tenders, setTenders] = useState<CanonicalTender[]>([])
  const [tenderId, setTenderId] = useState<number | null>(null)
  // Phase 63：废标/否决自查核对态概览（只读）。独立加载、独立容错——
  // 403（无 tender.read）或失败时置 null，递交留痕面板不渲染把关条
  // （无数据不投影；递交功能本身不受影响）。
  const [abolishOverview, setAbolishOverview] = useState<AbolitionCheckOverview | null>(null)
  const [milestones, setMilestones] = useState<Milestone[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [anchor, setAnchor] = useState<string | null>(null)
  const [now, setNow] = useState(() => new Date())

  const loadTenders = useCallback(async () => {
    try {
      const data = await api.listCanonicalTenders(defaultTenant()) as
        { tenders?: CanonicalTender[]; items?: CanonicalTender[] } | CanonicalTender[]
      // 后端 /api/canonical/tenders 契约为 { tenant_id, count, items }
      // （与 AnalysisCenter / SelectionWorkspace 同口径；Phase 38 曾按不存在的
      //  data.tenders 解析，导致招标下拉恒空——Phase 63 E2E 实测复现后修正）。
      const list = Array.isArray(data) ? data : (data.items || data.tenders || [])
      setTenders(list)
      if (list.length && tenderId == null) {
        const first = list[0]
        if (first) setTenderId(first.tender_id)
      }
    } catch (e) {
      setError((e as Error).message || '招标列表加载失败')
    } finally {
      setLoading(false)
    }
  }, [tenderId])

  const loadChain = useCallback(async (id: number) => {
    setBusy(true)
    setError('')
    try {
      const [mRes, rRes] = await Promise.all([
        api.msListMilestones({ tender_id: id }, defaultTenant()),
        api.rmListReminders({}, defaultTenant()),
      ])
      const items = sortMilestones(mRes.items)
      setMilestones(items)
      setReminders(rRes.items)
      setNow(new Date())
      const submit = items.find((m) => m.milestone_type === 'submit')
      setAnchor(submit?.planned_at ?? null)
    } catch (e) {
      setError((e as Error).message || '里程碑加载失败')
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => { loadTenders() }, [loadTenders])
  useEffect(() => { if (tenderId != null) loadChain(tenderId) }, [tenderId, loadChain])
  // Phase 63：概览一次性加载（覆盖全部招标，无需随 tenderId 重取）；
  // 与上方两个 effect 完全独立，失败绝不波及招标列表 / 里程碑链路。
  useEffect(() => {
    api.getAbolitionCheckOverview(defaultTenant())
      .then(setAbolishOverview)
      .catch(() => setAbolishOverview(null))
  }, [])

  const summary = useMemo(() => chainSummary(milestones, now), [milestones, now])

  // Phase 63：按当前招标派生递交前人工把关投影（纯函数；无 summary /
  // 无自查项 → null → 不渲染把关条、不加 prompt 提示）。
  const abolishSummary = useMemo(
    () => (tenderId == null
      ? undefined
      : abolishOverview?.tenders.find((x) => x.tender_id === tenderId)),
    [abolishOverview, tenderId],
  )
  const abolishGate = useMemo(() => abolitionGateView(abolishSummary), [abolishSummary])
  const abolishGateNotice = useMemo(
    () => abolitionGatePromptNotice(abolishSummary), [abolishSummary])

  const runBackplan = async (replan: boolean) => {
    if (tenderId == null) return
    if (replan && !window.confirm(
      '重算将按当前截止时间重新排布「未完成」节点（已完成/已取消节点作为历史证据保持不变）。确认重算？')) {
      return
    }
    setBusy(true); setError('')
    try {
      const out: BackplanResult = await api.msBackplan(
        { tender_id: tenderId, replan }, defaultTenant())
      notify(
        replan
          ? `倒排已重算：更新 ${out.updated}、跳过 ${out.skipped}（锚点 ${out.anchor}）`
          : `倒排已生成：新建 ${out.created} 个节点（锚点 ${out.anchor}）`,
        'ok')
      await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '倒排计划生成失败')
    } finally { setBusy(false) }
  }

  const completeMilestone = async (m: Milestone) => {
    if (!window.confirm(`确认「${milestoneLabel(m)}」已实际完成？实际时间由服务端记录。`)) return
    setBusy(true); setError('')
    try {
      await api.msCompleteMilestone(m.id, {}, defaultTenant())
      notify('已回填实际完成时间', 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '回填完成失败')
    } finally { setBusy(false) }
  }

  const cancelMilestone = async (m: Milestone) => {
    if (!window.confirm(`确认取消「${milestoneLabel(m)}」？`)) return
    setBusy(true); setError('')
    try {
      await api.msCancelMilestone(m.id, defaultTenant())
      notify('节点已取消', 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '取消失败')
    } finally { setBusy(false) }
  }

  const adjustPlanned = async (m: Milestone) => {
    const next = window.prompt(
      '调整计划时间（格式 YYYY-MM-DD HH:MM，留空表示清除）', m.planned_at ?? '')
    if (next === null) return
    setBusy(true); setError('')
    try {
      await api.msUpdateMilestone(m.id, { planned_at: next.trim() || null },
        defaultTenant())
      notify('计划时间已更新', 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '更新计划时间失败')
    } finally { setBusy(false) }
  }

  const createReminder = async (m: Milestone, leadMinutes: number) => {
    setBusy(true); setError('')
    try {
      await api.rmCreateReminder(
        { milestone_id: m.id, lead_minutes: leadMinutes }, defaultTenant())
      notify(`已创建提醒（提前 ${leadMinutes} 分钟）`, 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '创建提醒失败')
    } finally { setBusy(false) }
  }

  const scanReminders = async () => {
    setBusy(true); setError('')
    try {
      const out = await api.rmScanReminders({}, defaultTenant())
      notify(`扫描完成：发送 ${out.sent} 条提醒、标记 ${out.missed} 个逾期节点`, 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '提醒扫描失败')
    } finally { setBusy(false) }
  }

  const closeReminder = async (r: Reminder, action: 'cancel' | 'dismiss') => {
    setBusy(true); setError('')
    try {
      if (action === 'cancel') await api.rmCancelReminder(r.id, defaultTenant())
      else await api.rmDismissReminder(r.id, defaultTenant())
      notify(action === 'cancel' ? '提醒已取消' : '提醒已忽略', 'ok')
      if (tenderId != null) await loadChain(tenderId)
    } catch (e) {
      setError((e as Error).message || '提醒操作失败')
    } finally { setBusy(false) }
  }

  const toneOf = (m: Milestone) => milestoneTone(m, now)

  if (loading) {
    return (
      <div className="tl-page">
        <LoadingBlock text="加载招标与时间节点…" />
      </div>
    )
  }

  return (
    <div className="tl-page">
      <PageTitle
        title="项目时间控制台"
        sub="由投标截止时间倒排七类节点（定稿→打印→封装→出发→到达→上传→递交），计划 vs 实际可视并主动提醒"
        extra={(
          <button type="button" className="tl-btn tl-btn-ghost"
                  onClick={scanReminders} disabled={busy}>
            立即扫描提醒
          </button>
        )}
      />

      {error && <div className="tl-error">{error}</div>}

      <Panel title="招标与倒排计划" extra={anchor ? `锚点（截止）：${anchor}` : ''}>
        <div className="tl-toolbar">
          <label className="tl-label" htmlFor="tl-tender">招标</label>
          <select
            id="tl-tender" className="tl-select" value={tenderId ?? ''}
            onChange={(e) => setTenderId(Number(e.target.value))}
            disabled={busy || !tenders.length}
          >
            {tenders.length === 0 && <option value="">（当前租户暂无招标）</option>}
            {tenders.map((t) => (
              <option key={t.tender_id} value={t.tender_id}>
                {t.code ? `${t.code} · ` : ''}{t.title ?? `招标 #${t.tender_id}`}
              </option>
            ))}
          </select>
          <button type="button" className="tl-btn"
                  onClick={() => runBackplan(false)}
                  disabled={busy || tenderId == null}>
            生成倒排计划
          </button>
          <button type="button" className="tl-btn tl-btn-ghost"
                  onClick={() => runBackplan(true)}
                  disabled={busy || tenderId == null}>
            重算未完成节点
          </button>
        </div>

        <div className="tl-summary">
          <div className="tl-stat">
            <span className="tl-stat-num">{summary.total}</span>
            <span className="tl-stat-label">节点总数</span>
          </div>
          <div className="tl-stat">
            <span className="tl-stat-num">{summary.done}</span>
            <span className="tl-stat-label">已完成</span>
          </div>
          <div className="tl-stat">
            <span className="tl-stat-num">{summary.missed}</span>
            <span className="tl-stat-label">已逾期</span>
          </div>
          <div className="tl-stat">
            <span className="tl-stat-num">{summary.pending}</span>
            <span className="tl-stat-label">待完成</span>
          </div>
          <div className="tl-stat tl-stat-wide">
            <span className="tl-stat-num tl-stat-text">
              {summary.nextPlannedAt ?? '—'}
            </span>
            <span className="tl-stat-label">
              下一节点{summary.nextTitle ? `：${summary.nextTitle}` : ''}
            </span>
          </div>
        </div>
      </Panel>

      <Panel title="里程碑链路（计划 vs 实际）" extra={busy ? '处理中…' : ''}>
        {milestones.length === 0 ? (
          <EmptyBlock>
            尚无时间节点。点击「生成倒排计划」按投标截止时间自动排布七类节点，
            或先在此表中补录人工节点。
          </EmptyBlock>
        ) : (
          <table className="tl-table">
            <thead>
              <tr>
                <th className="tl-th">节点</th>
                <th className="tl-th">计划时间</th>
                <th className="tl-th">实际时间</th>
                <th className="tl-th">偏差</th>
                <th className="tl-th">余量(分)</th>
                <th className="tl-th">状态</th>
                <th className="tl-th">随行信息</th>
                <th className="tl-th">操作</th>
              </tr>
            </thead>
            <tbody>
              {milestones.map((m) => {
                const tone = toneOf(m)
                const editable = m.status === 'pending' || m.status === 'missed'
                return (
                  <tr key={m.id} className={TONE_CLASS[tone] ?? ''}>
                    <td className="tl-td">
                      <div className="tl-name">{milestoneLabel(m)}</div>
                      <div className="tl-sub">{MILESTONE_LABELS[m.milestone_type] ?? m.milestone_type}</div>
                    </td>
                    <td className="tl-td tl-mono">{m.planned_at ?? '—'}</td>
                    <td className="tl-td tl-mono">{m.actual_at ?? '—'}</td>
                    <td className="tl-td">{formatDeviation(m, now)}</td>
                    <td className="tl-td tl-mono">{m.buffer_minutes ?? 0}</td>
                    <td className="tl-td">
                      <Tag tone={TAG_TONE[tone] ?? 'blue'}>
                        {MILESTONE_STATUS_LABELS[m.status] ?? m.status}
                        {tone === 'due' ? `（${TONE_LABELS.due}）` : ''}
                      </Tag>
                    </td>
                    <td className="tl-td tl-sub">
                      {[m.location, m.transport, m.lodging, m.ca_ukey]
                        .filter((v): v is string => Boolean(v && String(v).trim()))
                        .join(' / ') || '—'}
                    </td>
                    <td className="tl-td">
                      <div className="tl-actions">
                        {editable && (
                          <button type="button" className="tl-btn-sm"
                                  disabled={busy}
                                  onClick={() => completeMilestone(m)}>
                            完成
                          </button>
                        )}
                        {editable && (
                          <button type="button" className="tl-btn-sm tl-btn-ghost"
                                  disabled={busy}
                                  onClick={() => adjustPlanned(m)}>
                            调计划
                          </button>
                        )}
                        {editable && (
                          <button type="button" className="tl-btn-sm tl-btn-danger"
                                  disabled={busy}
                                  onClick={() => cancelMilestone(m)}>
                            取消
                          </button>
                        )}
                        <button type="button" className="tl-btn-sm tl-btn-ghost"
                                disabled={busy}
                                onClick={() => createReminder(m, 1440)}>
                          提前1天提醒
                        </button>
                        <button type="button" className="tl-btn-sm tl-btn-ghost"
                                disabled={busy}
                                onClick={() => createReminder(m, 120)}>
                          提前2小时提醒
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </Panel>

      <Panel title="站内提醒" extra={`共 ${reminders.length} 条（渠道仅 in_app）`}>
        {reminders.length === 0 ? (
          <EmptyBlock compact>
            暂无提醒。可在上方节点操作列创建「提前 1 天 / 2 小时」提醒；
            到期后由后台扫描或「立即扫描提醒」发送。
          </EmptyBlock>
        ) : (
          <ul className="tl-reminders">
            {reminders.map((r) => (
              <li key={r.id} className={`tl-reminder tl-reminder-${r.status}`}>
                <div className="tl-reminder-main">
                  <span className="tl-mono">{r.remind_at}</span>
                  <span className="tl-reminder-text">{r.message ?? '（无文案）'}</span>
                </div>
                <div className="tl-reminder-meta">
                  <Tag tone={r.status === 'pending' ? 'amber'
                    : r.status === 'sent' ? 'green' : 'gray'}>
                    {r.status === 'pending' ? '待发送'
                      : r.status === 'sent' ? `已发送${r.sent_at ? ` ${r.sent_at}` : ''}`
                        : r.status === 'cancelled' ? '已取消' : '已忽略'}
                  </Tag>
                  <span className="tl-sub">
                    提前 {r.lead_minutes ?? 0} 分钟
                    {r.milestone_title ? ` · ${r.milestone_title}` : ''}
                  </span>
                  {r.status === 'pending' && (
                    <button type="button" className="tl-btn-sm tl-btn-ghost"
                            disabled={busy}
                            onClick={() => closeReminder(r, 'cancel')}>
                      取消提醒
                    </button>
                  )}
                  {(r.status === 'pending' || r.status === 'sent') && (
                    <button type="button" className="tl-btn-sm tl-btn-ghost"
                            disabled={busy}
                            onClick={() => closeReminder(r, 'dismiss')}>
                      忽略
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <LogisticsSection
        tenderId={tenderId}
        gate={abolishGate}
        gateNotice={abolishGateNotice}
        onChanged={() => { if (tenderId != null) loadChain(tenderId) }}
      />
    </div>
  )
}
