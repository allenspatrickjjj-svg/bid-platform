import { useCallback, useEffect, useRef, useState } from 'react'
import { useProjectStore } from '../store/projectStore'
import { PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { api, defaultTenant, type Id, type UnknownRecord } from '../api'
import ContextPreviewSection from '../components/ContextPreviewSection'
import {
  POLL_INTERVAL_MS, attemptLabel, attemptTone, describeAttempt,
  hasActiveWork, pollStatusText, sortAttempts,
} from '../execActivity'

const TENANT = defaultTenant()
const STATUS_LABEL: Record<string, string> = {
  pending: '待执行',
  running: '执行中',
  completed: '已完成',
  failed: '已拒绝',
  cancelled: '已取消',
  awaiting_review: '待人工确认',
}
const STATUS_TONE: Record<string, string> = {
  pending: 'gray',
  running: 'blue',
  completed: 'green',
  failed: 'red',
  cancelled: 'gray',
  awaiting_review: 'amber',
}
const VERB: Record<string, string> = {
  accept: '已接受并生成最终版',
  reject: '已拒绝',
  revise: '已标记修订',
}

interface JobResult extends Record<string, unknown> {
  content?: string
  final?: string
}

interface Job {
  id: Id
  job_type: string
  status: string
  result?: JobResult | null
  created_at?: string | null
}

interface Review {
  id: Id
  decision: string
  reviewed_by?: string | null
  final_version?: number | null
  note?: string | null
}

interface Dispatch extends Record<string, unknown> { id: Id; task_id: string; status: string; requested_by: string; attempts?: Array<Record<string, unknown>> }

export default function AITaskCenter() {
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [filter, setFilter] = useState('all') // all | awaiting_review | completed | ...
  const [detailId, setDetailId] = useState<Id | null>(null)
  const [chainInfo, setChainInfo] = useState<UnknownRecord | null>(null)
  const [reviews, setReviews] = useState<Review[]>([])
  const [reloadKey, setReload] = useState(0)
  // REPAIR-44：项目上下文统一走 store（顶栏是唯一选择入口），
  // 不再用页面局部 state，否则顶栏切换后本页仍显示上一个项目的任务。
  const storeProjectId = useProjectStore((s) => s.projectId)
  const projectId = storeProjectId ? String(storeProjectId) : ''
  const [dispatches, setDispatches] = useState<Dispatch[]>([])
  const [assessment, setAssessment] = useState<UnknownRecord | null>(null)
  const [assessmentError, setAssessmentError] = useState('')
  const [pollOn, setPollOn] = useState(() => {
    try { return localStorage.getItem('ait.poll') !== '0' } catch { return true }
  })
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null)
  const jobsRef = useRef<Job[] | null>(null)
  const dispatchesRef = useRef<Dispatch[]>([])

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => { jobsRef.current = jobs }, [jobs])
  useEffect(() => { dispatchesRef.current = dispatches }, [dispatches])

  const togglePoll = () => {
    setPollOn((prev) => {
      const next = !prev
      try { localStorage.setItem('ait.poll', next ? '1' : '0') } catch { /* 忽略隐私模式 */ }
      return next
    })
  }

  // Phase 41：状态轮询——存在非终态任务/派发/尝试时才拉取，页面隐藏时跳过。
  useEffect(() => {
    if (!pollOn) return undefined
    const timer = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
      if (!hasActiveWork(jobsRef.current ?? [], dispatchesRef.current)) return
      setReload((k) => k + 1)
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [pollOn])

  useEffect(() => {
    api.listJobs(TENANT, null, projectId || null)
      .then((j) => { setJobs(j as unknown as Job[]); setLastSyncedAt(new Date()) })
      .catch((e: unknown) => {
        notify(e instanceof Error ? e.message : '加载失败', 'err')
        setJobs([])
      })
  }, [reloadKey, projectId])

  useEffect(() => {
    api.listExternalDispatches(TENANT)
      .then((rows) => { setDispatches(rows as unknown as Dispatch[]); setLastSyncedAt(new Date()) })
      .catch(() => setDispatches([]))
  }, [reloadKey])

  const openDetail = useCallback(async (job: Job) => {
    if (detailId === job.id) { setDetailId(null); setReviews([]); setChainInfo(null); return }
    setChainInfo(null)
    api.jobChain(job.id).then((x) => setChainInfo(x as UnknownRecord)).catch(() => setChainInfo(null))
    setDetailId(job.id)
    try { setReviews((await api.listJobReviews(job.id, TENANT)) as unknown as Review[]) } catch { setReviews([]) }
  }, [detailId])

  const openAssessment = async (job: Job) => {
    setAssessment(null); setAssessmentError('')
    try { setAssessment(await api.getJobAssessment(job.id, TENANT)) }
    catch (e) { setAssessmentError((e as Error).message) }
  }

  if (!jobs) return <LoadingBlock />

  const activeWork = hasActiveWork(jobs, dispatches)

  const filtered = jobs.filter((j) => filter === 'all' || j.status === filter)

  const confirm = async (job: Job, decision: string) => {
    if (!assessment || assessment.job_id !== job.id || !assessment.ready_for_accept) {
      notify('请先查看该 Job 的完整审核材料；未完成来源评审与模拟不得接受', 'err')
      return
    }
    if (decision === 'accept' && !window.confirm('确认接受 AI 结果并生成最终版？')) return
    if (decision === 'reject' && !window.confirm('确认拒绝该 AI 结果？不可撤销。')) return
    try {
      const rr = (await api.humanReviewJob(job.id, decision, '评审员')) as { final_version?: number | null }
      notify(`${VERB[decision]}（final_version=${rr.final_version ?? '—'}）`)
      setAssessment(null)
      reload()
    } catch (e: unknown) { notify(e instanceof Error ? e.message : '操作失败', 'err') }
  }

  return (
    <>
      <PageTitle
        title="🤖 AI 任务与结果确收"
        sub="外部 AI 执行任务（WorkBuddy）回传的 Recommendation 在此人工确认；AI 结果 ≠ 最终版，接受才产 Final"
      />

      <div className="ait-poll-bar">
        <button type="button" className="btn ghost ait-poll-toggle" onClick={togglePoll}>
          {pollOn ? '⏸ 暂停自动刷新' : '▶ 开启自动刷新'}
        </button>
        <span className="ait-poll-time">
          {pollStatusText({ polling: pollOn, active: activeWork, lastSyncedAt })}
        </span>
        <button type="button" className="btn ghost ait-poll-toggle" onClick={reload}>立即刷新</button>
      </div>

      <StatGrid cols={4}>
        <StatCard label="全部任务" value={jobs.length} icon="🤖" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="待人工确认" value={jobs.filter((j) => j.status === 'awaiting_review').length} icon="⏳" bg="var(--ic-amber)" tone="warn" />
        <StatCard label="已完成" value={jobs.filter((j) => j.status === 'completed').length} icon="✅" bg="var(--ic-green)" tone="down" />
        <StatCard label="已拒绝/失败" value={jobs.filter((j) => j.status === 'failed').length} icon="❌" bg="var(--ic-red)" tone="up" />
      </StatGrid>

      <Panel title="AI 任务列表">
        <div className="ait-tabs">
          {['all', 'awaiting_review', 'running', 'completed', 'failed'].map((s) => (
            <button key={s} className={`nav-item ${filter === s ? 'active' : ''} ait-tab`}

              onClick={() => setFilter(s)}>
              {s === 'all' ? '全部' : (STATUS_LABEL[s] || s)}
            </button>
          ))}
        </div>
        <div className="ait-scroll">
          <table>
            <thead><tr><th>#</th><th>类型</th><th>状态</th><th>Recommendation 摘要</th><th>创建</th><th>操作</th></tr></thead>
            <tbody>
              {filtered.length === 0 && <tr><td colSpan={6} className="ait-empty">暂无任务</td></tr>}
              {filtered.map((j) => (
                <tr key={j.id}>
                  <td>{j.id}</td>
                  <td><Tag tone="blue">{j.job_type}</Tag></td>
                  <td><Tag tone={STATUS_TONE[j.status] || 'gray'}>{STATUS_LABEL[j.status] || j.status}</Tag></td>
                  <td className="ait-muted-clip">
                    {j.result ? (j.result.content || j.result.final || JSON.stringify(j.result).slice(0, 60)) : '—'}
                  </td>
                  <td className="ait-muted">{j.created_at || '—'}</td>
                  <td>
                    {j.status === 'awaiting_review' ? (
                      <div className="ait-btn-row">
                        <button className="btn ghost ait-btn-sm" onClick={() => void openAssessment(j)}>查看审核材料</button>
                      </div>
                    ) : (
                      <button className="btn ghost ait-btn-sm"  onClick={() => void openDetail(j)}>
                        {detailId === j.id ? '收起' : '记录'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {assessmentError && <Panel title="审核材料加载失败"><EmptyBlock>{assessmentError}</EmptyBlock></Panel>}
      {assessment && (() => {
        const result = assessment.result as UnknownRecord | null
        const review = assessment.review as UnknownRecord | null
        const sim = assessment.simulation as UnknownRecord | null
        const issues = (review?.issues as UnknownRecord[] | undefined) || []
        const risks = (sim?.risk_items as UnknownRecord[] | undefined) || []
        const job = jobs.find((j) => j.id === assessment.job_id)
        return <Panel title={`人工审核材料 · Job #${assessment.job_id}`}>
          <p>来源：{assessment.is_external ? `External Attempt #${assessment.attempt_id}` : '平台任务'}；
            执行器：{String(result?.executor || '—')}；simulated：{String(result?.simulated ?? '未声明')}</p>
          <p>结果摘要：{String(result?.summary || '—')}</p>
          <pre className="ait-assessment-content">{String(result?.content || result?.final || '无正文')}</pre>
          <p>评审：{review ? `#${review.id} · ${review.execution_mode} · ${review.summary}` : '尚无对应来源评审'}</p>
          {issues.map((issue) => <div className="ait-row-sep" key={String(issue.id)}>
            {String(issue.severity)} / {String(issue.category)}：{String(issue.suggestion)}
          </div>)}
          <p>评分模拟：{sim ? `#${sim.id} · ${sim.execution_mode} · 预计 ${sim.expected_score}（${sim.score_range_min}～${sim.score_range_max}）` : '尚无对应模拟'}</p>
          {risks.map((risk, index) => <div className="ait-row-sep" key={index}>风险：{String(risk.item)}</div>)}
          {sim?.expected_score === 0 && <p className="ait-warning">预计得分为 0 可能代表缺少评分项映射，不可当作真实得分结论。</p>}
          {!assessment.ready_for_accept && <p className="ait-warning">来源评审 / 模拟尚未完整对应本次提交，禁止接受。</p>}
          {job && assessment.ready_for_accept === true && <div className="ait-btn-row">
            <button className="btn ait-btn-sm" onClick={() => void confirm(job, 'accept')}>审核后接受并生成 Final</button>
            <button className="btn ghost ait-btn-sm" onClick={() => void confirm(job, 'reject')}>拒绝</button>
          </div>}
        </Panel>
      })()}

      <ContextPreviewSection />

      <Panel title="External Dispatch 执行契约">
        <p className="ait-sub">显示平台发起的 dispatch 与 append-only attempts；External Result 仍须经过 AI Review、Score Simulation 与 Human Accept。</p>
        {dispatches.length === 0 && <EmptyBlock>暂无外部派发任务</EmptyBlock>}
        {dispatches.map((d) => {
          const attempts = sortAttempts((d.attempts || []) as Array<Record<string, unknown>>)
          return (
            <div key={d.id} className="ait-row-sep">
              <Tag tone="blue">{d.status}</Tag>{' '}Task {d.task_id} · 发起人 {d.requested_by}
              {attempts.length === 0 ? (
                <div className="ait-sub">尚无执行尝试</div>
              ) : (
                <table className="ait-attempt-table">
                  <thead>
                    <tr>
                      <th className="ait-attempt-th">尝试</th>
                      <th className="ait-attempt-th">状态</th>
                      <th className="ait-attempt-th">日志 / 证据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {attempts.map((a) => {
                      const log = describeAttempt(a as never)
                      return (
                        <tr key={String(a.id ?? a.attempt_no)}>
                          <td className="ait-attempt-td">#{String(a.attempt_no ?? '—')}</td>
                          <td className="ait-attempt-td">
                            <Tag tone={attemptTone(String(a.status ?? ''))}>
                              {attemptLabel(String(a.status ?? ''))}
                            </Tag>
                          </td>
                          <td className="ait-attempt-td ait-attempt-log">
                            {log || <span className="ait-muted">无附加日志</span>}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          )
        })}
      </Panel>

      {detailId && chainInfo && (
        <Panel title={`业务链路（Job #${detailId}）`}>
          <div className="ait-sub ait-chain-line">
            项目：{String((chainInfo.project as UnknownRecord | null)?.name ?? '—')}
            {' · '}招标：{String((chainInfo.tender as UnknownRecord | null)?.title ?? '—')}
          </div>
          <div className="ait-sub ait-chain-line">
            技术分析 {Array.isArray(chainInfo.analysis_versions) ? chainInfo.analysis_versions.length : 0}
            {' · '}方案 {Array.isArray(chainInfo.solutions) ? chainInfo.solutions.length : 0}
            {' · '}报价版本 {Array.isArray(chainInfo.quote_versions) ? chainInfo.quote_versions.length : 0}
            {' · '}交付包 {Array.isArray(chainInfo.delivery_packages) ? chainInfo.delivery_packages.length : 0}
            {' · '}复盘 {Array.isArray(chainInfo.retrospectives) ? chainInfo.retrospectives.length : 0}
          </div>
          <div className="ait-sub">关联均来自服务端按 job.tender_id / biz_project_id 的真实查询，不按 ID 猜测。</div>
        </Panel>
      )}

      {detailId && (
        <Panel title={`确认记录（Job #${detailId}）`}>
          {reviews.length === 0 && <EmptyBlock>暂无确认记录</EmptyBlock>}
          {reviews.map((r) => (
            <div key={r.id} className="ait-row-sep">
              <Tag tone={r.decision === 'accept' ? 'green' : r.decision === 'reject' ? 'red' : 'amber'}>
                {r.decision}
              </Tag>{' '}
              评审人：{r.reviewed_by || '—'}
              {r.final_version != null && <span className="ait-ml8">→ Final v{r.final_version}</span>}
              {r.note && <div className="ait-sub">{r.note}</div>}
            </div>
          ))}
        </Panel>
      )}
    </>
  )
}
