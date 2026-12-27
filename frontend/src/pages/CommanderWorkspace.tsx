/**
 * 006E-R — Project Commander Workspace（前端只读作战投影 + HOME/INTAKE/ANALYSIS 编排体验）。
 *
 * 铁律（前端侧，继承 006D-R）：
 * - 仅消费 3 个 project-scoped 端点（GET situation / GET actions / POST advisory-runs）。
 * - 不构成任何前端权威：不判定 tenant / RBAC / readiness / score；状态语义（AVAILABLE/
 *   EMPTY/DEGRADED/UNAVAILABLE）原样透传，DEGRADED 标注「源未接线」绝不翻写为 ready。
 * - 无通用命令执行（无 /commands/{id}/execute）；唯一经 advisory-runs 可提交的是
 *   advisory.reanalyze.v1（CMD-04），且为 request-only + human-gated。
 * - 不直连 Provider / WorkBuddy，不新建第二 AI 权威。
 * - 不伪造：AI 进度 / 在线状态 / Token 成本 / 最终分数 / 资料完整度 / 资料解析状态。
 * - 归档 / 只读项目（readOnly）不开放建议提交。
 *
 * 006E-R 新增（§1–§28）：
 * - 在 sealed canonical 路由 /projects/:projectId/commander 内提供三种前端体验模式：
 *     HOME（默认） / INTAKE（资料入口） / ANALYSIS（分析中心）
 *   三者均为前端编排/导航视图，非三个新业务权威；不新增全局 /commander 路由。
 * - HOME 复用既有 getDashboard（项目身份/状态/阶段/截止/里程碑）+ sealed Situation/Actions/Advisory。
 * - INTAKE / ANALYSIS 仅做 SUMMARY + STATUS + NAVIGATION 到既有权威工作台
 *   （TenderCenter / DocumentsCenter / BidDocAnalysis / AnalysisCenter），不建第二资料/分析引擎，
 *   不伪造完整度或 draft/confirmed。
 * - Advisory 抽取为可复用 AdvisoryPanel，HOME 与 ANALYSIS 共用（ANALYSIS 仅「呈现」该能力）。
 *
 * TD-13：内联样式已收敛至 styles.css 的 cw-* 语义类（design-system 守卫 CONVERGED 清单内）。
 */
import { useEffect, useState } from 'react'
import { useParams, useSearchParams, Link } from 'react-router-dom'
import { useProjectScope } from '../hooks/useProjectScope'
import { api } from '../api.js'
import { Panel, PageTitle, Tag, LoadingBlock, EmptyBlock, notify } from '../components.jsx'
import {
  buildSituationView,
  buildAttentionView,
  buildNextActionsView,
  buildAdvisoryPayload,
  COMMANDER_API_COUNT,
  projectStatusLabel,
  ownerLabel,
  commandLabel,
  failClosedLabel,
  type SituationResponse,
  type ActionsResponse,
  type AdvisoryResponse,
  type AdvisoryExecutionMode,
  type SituationRow,
} from '../commanderContract'

type CommanderView = 'home' | 'intake' | 'analysis'

function toneOf(state: 'available' | 'partial' | 'unavailable'): 'ok' | 'warn' | 'error' {
  if (state === 'available') return 'ok'
  if (state === 'partial') return 'warn'
  return 'error'
}

/** 源就绪度小结（诚实透传：仅统计服务端维度，不伪造任何 ready）。 */
function ReadinessSummary({ rows }: { rows: SituationRow[] }) {
  const counts: Record<string, number> = {}
  rows.forEach((r) => {
    counts[r.availability] = (counts[r.availability] ?? 0) + 1
  })
  const items: Array<[string, string]> = [
    ['AVAILABLE', '可用'],
    ['EMPTY', '空数据'],
    ['DEGRADED', '降级（源未接线）'],
    ['UNAVAILABLE', '不可用'],
  ]
  return (
    <div className="cw-readiness-row">
      {items.map(([k, label]) => (
        <Tag key={k} tone={k === 'AVAILABLE' ? 'ok' : k === 'UNAVAILABLE' ? 'error' : 'gray'}>
          {label}：{counts[k] ?? 0}
        </Tag>
      ))}
    </div>
  )
}

/** 既有权威工作台导航卡（SUMMARY + STATUS + NAVIGATION，非第二权威）。 */
function NavCard({ to, title, desc }: { to: string; title: string; desc: string }) {
  return (
    <Link to={to} className="cw-nav-card">
      <div className="cw-nav-card-title">{title}</div>
      <div className="cw-nav-card-desc">{desc}</div>
      <div className="cw-nav-card-go">前往 →</div>
    </Link>
  )
}

/** 分析建议面板（可复用：HOME 与 ANALYSIS 共用；request-only + human-gated）。 */
function AdvisoryPanel(props: {
  readOnly: boolean
  executionMode: AdvisoryExecutionMode
  setExecutionMode: (m: AdvisoryExecutionMode) => void
  instruction: string
  setInstruction: (s: string) => void
  idempotencyKey: string
  setIdempotencyKey: (s: string) => void
  submitting: boolean
  advisoryResult: AdvisoryResponse | null
  advisoryError: string
  onSubmit: () => void
  note?: string
}) {
  const {
    readOnly,
    executionMode,
    setExecutionMode,
    instruction,
    setInstruction,
    idempotencyKey,
    setIdempotencyKey,
    submitting,
    advisoryResult,
    advisoryError,
    onSubmit,
    note,
  } = props
  return (
    <div>
      {note && (
        <div className="cw-advisory-note">{note}</div>
      )}
      {readOnly ? (
        <EmptyBlock>只读 / 归档项目，不开放分析建议提交</EmptyBlock>
      ) : (
        <>
          <div className="cw-advisory-intro">
            在此提交的「分析建议」仅为请求，实际分析由平台既有的 AI 任务体系执行，且需要人工确认后才会生效。
            本页不直接执行分析，也不会绕过平台权限。
          </div>

          <div className="cw-advisory-form">
            <label className="cw-advisory-label">
              <span className="cw-advisory-label-text">执行通道</span>
              <select
                value={executionMode}
                onChange={(e) => setExecutionMode(e.target.value as AdvisoryExecutionMode)}
                className="cw-advisory-input"
              >
                <option value="WORKBUDDY">平台内置通道（当前可用）</option>
                <option value="PLATFORM_AI">平台 AI 通道（未配置时将明确提示不可用）</option>
              </select>
            </label>

            <label className="cw-advisory-label">
              <span className="cw-advisory-label-text">补充说明（可选，将提供给平台 AI 作为背景信息）</span>
              <textarea
                rows={3}
                value={instruction}
                placeholder="例如：请基于当前招标与评分，给出差异化报价与风险应对建议"
                onChange={(e) => setInstruction(e.target.value)}
                className="cw-advisory-input cw-advisory-textarea"
              />
            </label>

            <label className="cw-advisory-label">
              <span className="cw-advisory-label-text">幂等键（可选）</span>
              <input
                value={idempotencyKey}
                placeholder="留空由服务端生成"
                onChange={(e) => setIdempotencyKey(e.target.value)}
                className="cw-advisory-input"
              />
            </label>

            <div>
              <button
                className="btn"
                onClick={onSubmit}
                disabled={submitting}
              >
                {submitting ? '提交中…' : '请求分析建议'}
              </button>
            </div>

            {advisoryError && (
              <div className="cw-advisory-error">
                {advisoryError}
              </div>
            )}

            {advisoryResult && (
              <div className="cw-advisory-result">
                <div className="cw-advisory-result-title">请求已受理（只读回执，非最终结果）</div>
                <div className="cw-advisory-result-body">
                  <div>命令：{advisoryResult.command_id}</div>
                  <div>映射任务：{advisoryResult.business_task_type}</div>
                  <div>执行 ID：{advisoryResult.execution_id}</div>
                  <div>通道：{advisoryResult.mode}</div>
                  <div>侧效应：{advisoryResult.side_effect} · 人工闸门：{advisoryResult.human_gate}</div>
                  <div>结果权威：{advisoryResult.result_authority}</div>
                  {advisoryResult.created_job_id != null && <div>Job ID：{advisoryResult.created_job_id}</div>}
                  {advisoryResult.created_attempt_id != null && <div>Attempt ID：{advisoryResult.created_attempt_id}</div>}
                  <div className="cw-advisory-result-note">{advisoryResult.note}</div>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}

export default function CommanderWorkspace({ readOnly = false }: { readOnly?: boolean }) {
  const { projectId: routeProjectId } = useParams()
  // 项目上下文统一：路由 id 同步进 projectStore，切项目后其它页面/顶栏保持一致
  const { projectId } = useProjectScope(Number(routeProjectId) || undefined)
  const [searchParams, setSearchParams] = useSearchParams()
  // §32：深链 ?view= 仅接受 intake/analysis；未知值安全回退 home（不崩溃、不暴露全局 Commander）。
  const rawView = searchParams.get('view')
  const view: CommanderView = rawView === 'intake' || rawView === 'analysis' ? rawView : 'home'

  const [situation, setSituation] = useState<SituationResponse | null>(null)
  const [actions, setActions] = useState<ActionsResponse | null>(null)
  const [dashboard, setDashboard] = useState<Record<string, unknown> | null>(null)
  const [dashboardState, setDashboardState] = useState<'loading' | 'loaded' | 'degraded'>('loading')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // advisory 表单与结果（仅经 advisory-runs；request-only + human-gated）
  const [executionMode, setExecutionMode] = useState<AdvisoryExecutionMode>('WORKBUDDY')
  const [instruction, setInstruction] = useState('')
  const [idempotencyKey, setIdempotencyKey] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [advisoryResult, setAdvisoryResult] = useState<AdvisoryResponse | null>(null)
  const [advisoryError, setAdvisoryError] = useState('')

  useEffect(() => {
    if (!projectId) return
    let cancelled = false
    setLoading(true)
    setError('')
    setDashboardState('loading')
    Promise.all([
      api.getCommanderSituation(projectId),
      api.getCommanderActions(projectId),
    ])
      .then(([sit, act]) => {
        if (cancelled) return
        setSituation(sit)
        setActions(act)
      })
      .catch((e) => {
        if (cancelled) return
        setError(e?.message || '加载作战态势失败')
        notify(e?.message || '加载作战态势失败', 'err')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    // 既有非 Commander 业务 API（getDashboard）用于 HOME 项目头；失败诚实降级，不伪造。
    api.getDashboard(projectId)
      .then((d) => {
        if (cancelled) return
        setDashboard(d as Record<string, unknown>)
        setDashboardState('loaded')
      })
      .catch(() => {
        if (cancelled) return
        setDashboardState('degraded')
      })
    return () => { cancelled = true }
  }, [projectId])

  const submitAdvisory = async () => {
    if (!projectId) return
    setSubmitting(true)
    setAdvisoryError('')
    setAdvisoryResult(null)
    try {
      const payload = buildAdvisoryPayload({
        execution_mode: executionMode,
        instruction,
        idempotency_key: idempotencyKey || undefined,
      })
      const res = await api.createCommanderAdvisory(projectId, payload)
      setAdvisoryResult(res)
      notify('建议请求已提交（request-only，待人工确收）', 'ok')
    } catch (e) {
      const msg = (e as { message?: string } | null)?.message || '提交失败'
      setAdvisoryError(msg)
      notify(msg, 'err')
    } finally {
      setSubmitting(false)
    }
  }

  const situationRows = situation ? buildSituationView(situation) : []
  const attentionRows = actions ? buildAttentionView(actions.attention) : []
  const nextActionRows = actions ? buildNextActionsView(actions.next_actions) : []
  const advisoryRow = nextActionRows.find((r) => r.is_advisory)
  const projectName = (situation?.project_scope as { name?: string } | undefined)?.name

  // HOME 项目头（来自既有 getDashboard，诚实透传；缺失即降级，不伪造）。
  const proj = (dashboard?.project ?? situation?.project_scope ?? null) as Record<string, unknown> | null
  const headerName = (typeof proj?.name === 'string' ? (proj!.name as string) : '') || projectName || ''
  const headerStatus = projectStatusLabel(typeof proj?.status === 'string' ? (proj!.status as string) : '')
  const headerStage = typeof proj?.stage === 'string' ? (proj!.stage as string) : ''
  const headerDeadline = typeof proj?.deadline === 'string' ? (proj!.deadline as string) : ''
  const tasksRaw = dashboard?.tasks
  const taskCount = Array.isArray(tasksRaw) ? (tasksRaw as unknown[]).length : null
  const resultRaw = dashboard?.result
  const hasResult = resultRaw != null && typeof resultRaw === 'object'

  const switchView = (v: CommanderView) => {
    if (v === 'home') setSearchParams({})
    else setSearchParams({ view: v })
  }

  return (
    <div className="cw-page">
      <PageTitle
        title="项目作战指挥台"
        sub={
          projectName
            ? `项目：${projectName}（#${projectId}）· 只读作战投影`
            : `项目 #${projectId} · 只读作战投影`
        }
        extra={
          <Tag tone="gray">
            指挥台接口 × {COMMANDER_API_COUNT}
          </Tag>
        }
      />

      {error && (
        <div className="cw-error-banner">
          {error}
        </div>
      )}

      {/* ── 006E-R 体验模式切换（同 canonical 项目 Commander 作用域，不新增全局路由）── */}
      <div className="cw-view-row">
        {([['home', '作战主页'], ['intake', '资料入口'], ['analysis', '分析中心']] as Array<[CommanderView, string]>).map(([v, label]) => (
          <button
            key={v}
            className={view === v ? 'btn cw-view-btn cw-view-btn-on' : 'btn cw-view-btn'}
            onClick={() => switchView(v)}
          >
            {label}
          </button>
        ))}
      </div>

      {/* ── HOME（默认）：项目指挥入口 + 006D 四板块 ── */}
      {view === 'home' && (
        <>
          <Panel title="项目指挥入口" extra={<Tag tone="gray">{headerName || `项目 #${projectId}`}</Tag>}>
            <div className="cw-field-grid">
              <Field label="项目" value={headerName || `项目 #${projectId}`} loading={loading} />
              <Field label="状态" value={headerStatus} loading={loading} degraded={dashboardState === 'degraded'} />
              <Field label="当前阶段" value={headerStage} loading={loading} degraded={dashboardState === 'degraded'} />
              <Field label="投标截止" value={headerDeadline} loading={loading} degraded={dashboardState === 'degraded'} />
              <Field
                label="里程碑"
                value={taskCount != null ? `${taskCount} 项任务` : ''}
                loading={dashboardState === 'loading'}
                degraded={dashboardState === 'degraded'}
              />
              <Field
                label="投标结果"
                value={dashboardState === 'loaded' ? (hasResult ? '已出结果' : '暂无') : ''}
                loading={dashboardState === 'loading'}
                degraded={dashboardState === 'degraded'}
              />
            </div>
            <div className="cw-home-note">
              本页是单个项目的作战入口；数据全部来自平台权威数据，仅呈现当前项目，不跨项目聚合、不虚构数据。
            </div>
          </Panel>

          {/* ── SITUATION ── */}
          <Panel title="作战态势" extra={<Tag tone="gray">{situationRows.length} 维度</Tag>} className="cw-panel-gap">
            {loading ? (
              <LoadingBlock />
            ) : situationRows.length === 0 ? (
              <EmptyBlock>暂无态势维度</EmptyBlock>
            ) : (
              <table className="cw-situation-table">
                <thead>
                  <tr>
                    <th>维度</th>
                    <th>权威源</th>
                    <th>可用性</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {situationRows.map((r) => (
                    <tr key={r.key}>
                      <td>{r.label}</td>
                      <td className="cw-cell-muted">{r.source || '—'}</td>
                      <td><Tag tone={r.meta.tone}>{r.meta.label}</Tag></td>
                      <td className="cw-cell-muted">{r.reason || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          {/* ── ATTENTION ── */}
          <Panel title="关注事项" extra={<Tag tone="gray">{attentionRows.length} 项</Tag>} className="cw-panel-gap">
            {loading ? (
              <LoadingBlock />
            ) : attentionRows.length === 0 ? (
              <EmptyBlock>暂无关注事项</EmptyBlock>
            ) : (
              <ul className="cw-plain-list">
                {attentionRows.map((a, i) => (
                  <li key={i}>
                    <div className="cw-attention-head">
                      <Tag tone={a.source_meta ? a.source_meta.tone : 'gray'}>{a.severity}</Tag>
                      <span className="cw-attention-source">{a.source}</span>
                      {a.related_command_id && <Tag tone="gray">→ 关联命令</Tag>}
                    </div>
                    <div className="cw-attention-reason">{a.reason}</div>
                    {/* 证据为系统内部取证信息（JSON 留痕），不向业务用户展示原文 */}
                    {a.evidence && !a.evidence.trim().startsWith('{') && !/^(DEGRADED|AVAILABLE|EMPTY|UNAVAILABLE):/i.test(a.evidence) && (
                      <div className="cw-attention-evidence">依据：{a.evidence}</div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          {/* ── NEXT ACTIONS ── */}
          <Panel title="下一步行动" extra={<Tag tone="gray">{nextActionRows.length} 命令</Tag>} className="cw-panel-gap">
            {loading ? (
              <LoadingBlock />
            ) : nextActionRows.length === 0 ? (
              <EmptyBlock>暂无行动建议</EmptyBlock>
            ) : (
              <ul className="cw-plain-list">
                {nextActionRows.map((na) => (
                  <li key={na.command_id}>
                    <div className="cw-action-head">
                      <Tag tone="gray">{commandLabel(na.command_id)}</Tag>
                      <Tag tone={toneOf(na.availability_view.state)}>{na.availability_view.label}</Tag>
                      {na.is_advisory && <Tag tone="ok">分析建议</Tag>}
                    </div>
                    <div className="cw-action-reason">
                      {failClosedLabel(na.reason) || '—'}
                      {na.availability_view.note && (
                        <span className="cw-action-warn">{failClosedLabel(na.availability_view.note)}</span>
                      )}
                    </div>
                    <div className="cw-action-owner">
                      执行归属：{ownerLabel(na.execution_owner) || '—'} · 人工闸门：{ownerLabel(na.human_gate) || '无'} · 结果权威：{ownerLabel(na.result_authority) || '—'}
                    </div>
                    {na.interactive && !readOnly && advisoryRow && (
                      <div className="cw-action-link-wrap">
                        <a
                          href={`#/projects/${projectId}/commander#advisory`}
                          onClick={(e) => { e.preventDefault(); document.getElementById('commander-advisory')?.scrollIntoView({ behavior: 'smooth' }) }}
                          className="cw-action-link"
                        >
                          前往「分析建议」提交 →
                        </a>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          {/* ── ADVISORY ── */}
          <Panel title="分析建议" className="cw-panel-gap" extra={<Tag tone="gray">人工确收</Tag>}>
            <div id="commander-advisory">
              <AdvisoryPanel
                readOnly={readOnly}
                executionMode={executionMode}
                setExecutionMode={setExecutionMode}
                instruction={instruction}
                setInstruction={setInstruction}
                idempotencyKey={idempotencyKey}
                setIdempotencyKey={setIdempotencyKey}
                submitting={submitting}
                advisoryResult={advisoryResult}
                advisoryError={advisoryError}
                onSubmit={submitAdvisory}
              />
            </div>
          </Panel>
        </>
      )}

      {/* ── INTAKE（资料入口）：SUMMARY + STATUS + NAVIGATION，不建第二资料权威 ── */}
      {view === 'intake' && (
        <Panel title="资料入口">
          <div className="cw-view-intro">
            本视图为项目级资料入口编排，连接既有权威工作台。Commander <b>不持有</b>资料上传 / 解析 / 就绪度权威，
            亦不建第二文档系统。源就绪度以服务端态势为准（DEGRADED 表示权威源尚未接线）。
          </div>
          <ReadinessSummary rows={situationRows} />
          <div className="cw-nav-row">
            <NavCard to="/tenders" title="招标中心" desc="维护招标 / 采购元数据、标段、资质要求与招标文档（TenderCenter）。" />
            <NavCard to="/documents" title="资料中心" desc="管理项目资料与源文件（DocumentsCenter）。" />
            <NavCard to="/biddoc" title="标书解析" desc="上传并解析招标文件，生成结构化来源（BidDocAnalysis）。" />
          </div>
          <div className="cw-view-note">
            缺失的招标 / 资料请前往上述权威工作台处理；Commander 不判定资料就绪度，也不展示「已齐全 / 已分析 / 待确认」等伪造状态。
          </div>
        </Panel>
      )}

      {/* ── ANALYSIS（分析中心）：连接既有 Tender Analysis 权威，不持有分析确认/评分权威 ── */}
      {view === 'analysis' && (
        <Panel title="分析中心">
          <div className="cw-view-intro">
            本视图为项目级分析编排，连接既有 Tender Analysis 权威（商务 / 技术 / 价格）。Commander <b>不持有</b>
            分析确认 / 版本 / 评分权威；draft 与 confirmed 由 AnalysisCenter 区分，AI 建议 ≠ 正式分析。
          </div>
          <ReadinessSummary rows={situationRows} />
          <div className="cw-nav-row">
            <NavCard to="/analysis/business" title="商务分析" desc="资质、业绩、售后等商务条款解读与响应（AnalysisCenter）。" />
            <NavCard to="/analysis/technical" title="技术分析" desc="技术方案、指标、自主可控等评审内容解读（AnalysisCenter）。" />
            <NavCard to="/analysis/price" title="价格分析" desc="报价评分办法解读、价格策略与测算（AnalysisCenter）。" />
          </div>
          <div className="cw-view-note-tail">
            正式分析与确认（human-gated）请在 AnalysisCenter 完成；Commander 不会代为确认、不伪造评分或策略审批。
          </div>
          <Panel title="分析建议" extra={<Tag tone="gray">人工确收</Tag>}>
            <AdvisoryPanel
              readOnly={readOnly}
              executionMode={executionMode}
              setExecutionMode={setExecutionMode}
              instruction={instruction}
              setInstruction={setInstruction}
              idempotencyKey={idempotencyKey}
              setIdempotencyKey={setIdempotencyKey}
              submitting={submitting}
              advisoryResult={advisoryResult}
              advisoryError={advisoryError}
              onSubmit={submitAdvisory}
              note="ANALYSIS 仅「呈现」既有分析建议能力：经 advisory-runs 提交，服务端受控映射 analysis.suggest；不暴露 task_type，不建第二分析引擎。"
            />
          </Panel>
        </Panel>
      )}

      <div className="cw-footer-note">
        本页为只读作战投影：全部数据来自平台权威数据源，各项能力的可用状态如实呈现
        （「降级」表示该能力的数据来源尚未接入，不会伪装成可用）。
        本页不虚构 AI 进度、在线状态与成本，也不虚构评分或资料就绪状态。
      </div>
    </div>
  )
}

/** HOME 项目头字段（加载中 / 降级 / 值 三态，诚实透传）。 */
function Field({ label, value, loading, degraded }: { label: string; value: string; loading: boolean; degraded?: boolean }) {
  let display = value || '—'
  if (loading) display = '加载中'
  else if (degraded) display = '降级（源未接线）'
  return (
    <div className="cw-field">
      <div className="cw-field-label">{label}</div>
      <div className="cw-field-value">{display}</div>
    </div>
  )
}
