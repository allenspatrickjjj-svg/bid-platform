// 统一项目工作台（UNIFIED_PROJECT_PLATFORM_01）
//
// 设计约束（重要）：
// 1. 项目只来自 useProjectScope（路由 → store），**绝不使用 projects[0] 兜底**；
// 2. 所有取数以 projectId 为依赖，项目切换时清空旧数据再取（不允许旧项目数据残留）；
// 3. 未接入的模块显示"未接入 + 将使用的端点"，**不填充任何 mock 数据**；
// 4. 只消费服务端聚合（context）与各模块专业端点，不在前端拼装业务结论。
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import {
  PageTitle, Panel, Tag, LoadingBlock,
} from '../components'
import { api } from '../api.js'
import { useProjectScope } from '../hooks/useProjectScope'
import ProjectBusinessSelector, { type BusinessSelection } from '../components/ProjectBusinessSelector'
import { useProjectStore } from '../store/projectStore'

type Ctx = {
  tenant_id: number
  project: {
    project_id: number
    project_name: string
    project_code: string | null
    project_status: string | null
    project_created_at: string | null
    project_owner: string | null
    project_version: string | null
  }
  modules: Record<string, number>
  context: { selected_project_context: { tenant_id: number; project_id: number }; resolved_from: string }
}

const TABS = [
  { key: 'overview', label: '项目概览' },
  { key: 'tenders', label: '招标资料' },
  { key: 'scores', label: '评分要求' },
  { key: 'analysis', label: '技术分析' },
  { key: 'templates', label: '模板与知识' },
  { key: 'coverage', label: '覆盖分析' },
  { key: 'claims', label: '承诺核验' },
  { key: 'proposal', label: '投标方案' },
  { key: 'ai', label: 'AI 生成' },
  { key: 'quality', label: '质量检查' },
  { key: 'review', label: '人工审核' },
  { key: 'price', label: '报价管理' },
  { key: 'outputs', label: '成果文件' },
  { key: 'audit', label: '项目审计' },
] as const

type TabKey = typeof TABS[number]['key']

function Stat({ label, value, hint }: { label: string; value: number | string; hint?: string }) {
  return (
    <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '12px 14px', minWidth: 132 }}>
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>{label}</div>
      <div style={{ fontSize: 24, fontWeight: 600, lineHeight: 1.4 }}>{value}</div>
      {hint ? <div style={{ fontSize: 11, color: 'var(--muted)' }}>{hint}</div> : null}
    </div>
  )
}

export default function ProjectWorkspace() {
  const params = useParams()
  const routeId = Number(params.projectId) || undefined
  const { projectId, source } = useProjectScope(routeId)

  const [tab, setTab] = useState<TabKey>('overview')
  const [ctx, setCtx] = useState<Ctx | null>(null)
  const [ctxErr, setCtxErr] = useState('')
  const [loading, setLoading] = useState(false)

  // 项目切换：清空一切旧数据，避免残留
  useEffect(() => {
    setCtx(null)
    setCtxErr('')
    setTab('overview')
  }, [projectId])

  const loadCtx = useCallback(() => {
    if (!projectId) return
    setLoading(true)
    setCtxErr('')
    api.getProjectContext(projectId)
      .then((d) => {
        setCtx(d as unknown as Ctx)
        useProjectStore.setState({ projectName: (d as any)?.project?.project_name ?? null })
      })
      .catch((e) => setCtxErr(e instanceof Error ? e.message : '项目上下文加载失败'))
      .finally(() => setLoading(false))
  }, [projectId])

  useEffect(() => { loadCtx() }, [loadCtx])

  // 未选择项目：给出明确空态，不猜项目
  if (!projectId) {
    return (
      <>
        <PageTitle title="项目工作台" sub="所有模块围绕同一个项目协同" />
        <Panel title="尚未选择项目">
          <div style={{ padding: '20px 4px', color: 'var(--muted)', fontSize: 13, lineHeight: 1.9 }}>
            请在顶部「当前项目」中选择一个项目，或从
            {' '}<a href="/bid-projects">作战项目</a>{' '}进入。
            <div style={{ marginTop: 8, fontSize: 12 }}>
              本页不会自动选中「第一个项目」——那会让不同模块看到不同项目的数据。
            </div>
          </div>
        </Panel>
      </>
    )
  }

  if (ctxErr) {
    return (
      <>
        <PageTitle title="项目工作台" />
        <Panel title="项目不可访问">
          <div style={{ padding: '16px 4px', color: 'var(--danger, #d9534f)', fontSize: 13 }}>
            {ctxErr}（项目 #{projectId}）
            <div style={{ marginTop: 8, color: 'var(--muted)' }}>
              可能是项目不属于当前租户，或当前账号缺少 project.read 权限。
            </div>
          </div>
        </Panel>
      </>
    )
  }

  if (loading && !ctx) return <LoadingBlock />

  const p = ctx?.project
  const m = ctx?.modules || {}

  return (
    <>
      <PageTitle
        title={p?.project_name ? `项目工作台 · ${p.project_name}` : '项目工作台'}
        sub={`项目 #${projectId}${p?.project_code ? ` · ${p.project_code}` : ''} · 状态 ${p?.project_status ?? '—'} · 来源 ${source}`}
      />

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 14 }}>
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`btn${tab === t.key ? ' primary' : ''}`}
            style={{ fontSize: 13 }}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <Panel title="项目概览">
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', padding: '6px 0 14px' }}>
            <Stat label="招标" value={m.tenders ?? 0} />
            <Stat label="招标原件" value={m.bid_documents ?? 0} />
            <Stat label="评分任务" value={m.workbench_tasks ?? 0} />
            <Stat label="质量快照" value={m.quality_snapshots ?? 0} />
            <Stat label="承诺核验" value={m.claim_audits ?? 0} />
            <Stat label="AI 任务" value={m.ai_authoring ?? 0} />
            <Stat label="交付包" value={m.delivery_packages ?? 0} />
            <Stat label="成果制品" value={m.artifacts ?? 0} hint="经装配链路归属" />
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.9 }}>
            数据来自 <code>GET /api/projects/{projectId}/context</code>（服务端聚合，租户已校验）。
            {p?.project_owner === null ? ' 项目负责人字段当前数据模型未提供，故不展示。' : null}
          </div>
        </Panel>
      )}

      {tab === 'tenders' && <TendersPanel projectId={projectId} />}
      {tab === 'proposal' && <WorkbenchPanel projectId={projectId} />}
      {tab === 'quality' && <QualityPanel projectId={projectId} />}
      {tab === 'price' && <PricePanel projectId={projectId} />}

      {tab === 'scores' && <ScoresPanel projectId={projectId} />}
      {tab === 'analysis' && <AnalysisPanel projectId={projectId} />}
      {tab === 'templates' && <TemplatesPanel />}
      {tab === 'coverage' && <CoveragePanel projectId={projectId} />}

      {tab === 'claims' && <ClaimsPanel projectId={projectId} />}

      {tab === 'ai' && <AiPanel />}
      {tab === 'review' && <ReviewPanel projectId={projectId} />}

      {tab === 'outputs' && <ArtifactsPanel projectId={projectId} />}

      {tab === 'audit' && <AuditsPanel projectId={projectId} />}

    </>
  )
}

/* ------------------------------ 已接入的真实面板 ------------------------------ */

function TendersPanel({ projectId }: { projectId: number }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setRows(null)
    setErr('')
    api.listCanonicalTenders()
      .then((d: any) => {
        if (!alive) return
        const items = Array.isArray(d) ? d : (d?.items || [])
        // 服务端返回 biz_project_id，前端只做筛选，不重新解释归属
        setRows(items.filter((t: any) => t.biz_project_id === projectId))
      })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="招标资料"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!rows) return <LoadingBlock />

  return (
    <Panel title={`招标资料（${rows.length}）`}>
      {rows.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          本项目暂无关联招标。请在「招标作战中心」为该项目创建招标。
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>#</th><th>编号</th><th>标题</th><th>状态</th><th>原件</th></tr></thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.tender_id}>
                <td>{t.tender_id}</td>
                <td>{t.code || '—'}</td>
                <td>{t.title}</td>
                <td><Tag tone="gray">{t.status || '—'}</Tag></td>
                <td>{(t.projected_documents || []).length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}

function WorkbenchPanel({ projectId }: { projectId: number }) {
  const [data, setData] = useState<{ overview: any; summary: any; progress: any; solutions: any[] } | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setData(null); setErr('')
    Promise.all([
      api.workbenchOverview(projectId),
      api.workbenchSummary(projectId).catch(() => null),
      api.workbenchProgress(projectId).catch(() => null),
      // 方案清单走项目级端点（solutions.tender_id → tenders.biz_project_id）
      api.projectSolutions(projectId).catch(() => ({ items: [] })),
    ])
      .then(([overview, summary, progress, sol]) => {
        if (alive) setData({ overview, summary, progress, solutions: ((sol as any)?.items ?? []) as any[] })
      })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="投标方案"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!data) return <LoadingBlock />

  const ov: any = data.overview || {}
  const pr: any = data.progress || {}
  return (
    <Panel title="投标方案">
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', padding: '6px 0 14px' }}>
        <Stat label="方案数" value={data.solutions.length} />
        <Stat label="章节" value={ov.chapters?.length ?? ov.chapter_count ?? 0} />
        <Stat label="任务" value={ov.tasks?.length ?? ov.task_count ?? 0} />
        <Stat label="已完成" value={pr.done ?? pr.completed ?? 0} />
        <Stat label="进度" value={typeof pr.percent === 'number' ? `${pr.percent}%` : '—'} />
      </div>
      {data.solutions.length === 0 ? (
        <div style={{ padding: '4px 2px 10px', color: 'var(--muted)', fontSize: 13 }}>
          本项目暂无方案。方案须关联本项目的招标，租户级方案不会出现在这里。
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>#</th><th>方案名称</th><th>招标</th></tr></thead>
          <tbody>
            {data.solutions.map((s: any) => (
              <tr key={s.id}><td>{s.id}</td><td>{s.name}</td><td>#{s.tender_id}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>
        方案清单来自 <code>/api/projects/{projectId}/solutions</code>；大纲与正文仍由
        {' '}<code>/api/workbench/projects/{projectId}</code> 提供。
      </div>
    </Panel>
  )
}

function QualityPanel({ projectId }: { projectId: number }) {
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setData(null); setErr('')
    api.qualityProject(projectId)
      .then((d) => { if (alive) setData(d) })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="质量检查"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!data) return <LoadingBlock />

  const items: any[] = Array.isArray(data) ? data : (data.items || [])
  return (
    <Panel title={`质量检查（${items.length} 项评分点）`}>
      {items.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>本项目暂无评分点或其正文未生成。</div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>评分项</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>
            {items.slice(0, 50).map((it, i) => (
              <tr key={it.item_id ?? i}>
                <td>{it.title ?? it.name ?? `#${it.item_id ?? i}`}</td>
                <td><Tag tone="gray">{it.status ?? '—'}</Tag></td>
                <td><a href={`/workbench/${projectId}`}>去评分工作台</a></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        九维评分、提交闸门与人工放行仍由 <code>/api/quality/tasks/&#123;id&#125;/…</code> 提供。
      </div>
    </Panel>
  )
}

function PricePanel({ projectId }: { projectId: number }) {
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setData(null); setErr('')
    api.priceProjectContext(projectId)
      .then((d) => { if (alive) setData(d) })
      .catch((e) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="报价管理"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!data) return <LoadingBlock />

  const d: any = data
  return (
    <Panel title="报价管理">
      <div style={{ padding: '6px 0 12px', fontSize: 13, lineHeight: 1.9 }}>
        <div>基准价：{d.base_price ?? d.base_price_yuan ?? '—'}</div>
        <div>有效报价数：{Array.isArray(d.quotes) ? d.quotes.length : (d.quote_count ?? '—')}</div>
        <div>评分方法：{d.method ?? d.method_name ?? '—'}</div>
      </div>
      <a href="/price-eval">前往价格评审工作台</a>
    </Panel>
  )
}

function AnalysisPanel({ projectId }: { projectId: number }) {
  const [data, setData] = useState<{ count: number; items: any[] } | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setData(null); setErr('')
    api.projectAnalysisItems(projectId, 'TECHNICAL')
      .then((d: any) => { if (alive) setData({ count: d?.count ?? 0, items: d?.items || [] }) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="技术分析"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!data) return <LoadingBlock />

  return (
    <Panel title={`技术分析（${data.count}）`}>
      {data.items.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          本项目暂无技术分析条目。分析条目须挂在本项目招标的分析版本下，
          租户内其它项目的分析不会出现在这里。
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>#</th><th>要求</th><th>强制性</th></tr></thead>
          <tbody>
            {data.items.map((i: any) => (
              <tr key={i.id}>
                <td>{i.id}</td>
                <td>{i.requirement}</td>
                <td><Tag tone="gray">{i.mandatory ? '强制' : '非强制'}</Tag></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        来自 <code>GET /api/projects/{projectId}/analysis-items?domain=TECHNICAL</code>
        （analysis_items → 版本 → 分析 → 招标 → 项目，租户已校验）。
      </div>
    </Panel>
  )
}

function ScoresPanel({ projectId }: { projectId: number }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setRows(null); setErr('')
    api.projectScoreCards(projectId)
      .then((d: any) => { if (alive) setRows(Array.isArray(d?.items) ? d.items : []) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="评分要求"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!rows) return <LoadingBlock />

  return (
    <Panel title={`评分要求（${rows.length}）`}>
      {rows.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          本项目暂无评分卡。请在「评分拆解中心」为本项目招标创建评分卡。
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>#</th><th>名称</th><th>总分</th><th>状态</th></tr></thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id}><td>{c.id}</td><td>{c.name}</td><td>{c.total_score}</td><td><Tag tone="gray">{c.status}</Tag></td></tr>
            ))}
          </tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        来自 <code>GET /api/projects/{projectId}/score-cards</code>（服务端 JOIN 到项目，缺项目不会返回全量）。
      </div>
    </Panel>
  )
}

function AuditsPanel({ projectId }: { projectId: number }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [total, setTotal] = useState(0)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setRows(null); setErr('')
    api.projectAudits(projectId, '?limit=50')
      .then((d: any) => {
        if (!alive) return
        setRows(Array.isArray(d?.items) ? d.items : [])
        setTotal(Number(d?.total) || 0)
      })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="项目审计"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!rows) return <LoadingBlock />

  return (
    <Panel title={`项目审计（最近 50 / 共 ${total}）`}>
      {rows.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>本项目暂无审计记录。</div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>时间</th><th>实体</th><th>操作</th><th>详情</th></tr></thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id}>
                <td style={{ whiteSpace: 'nowrap' }}>{a.created_at}</td>
                <td>{a.entity_type}{a.entity_id ? `#${a.entity_id}` : ''}</td>
                <td>{a.action}</td>
                <td style={{ maxWidth: 380, overflow: 'hidden', textOverflow: 'ellipsis' }}>{a.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        来自 <code>GET /api/projects/{projectId}/audits</code>（仅本项目，租户已校验）。
      </div>
    </Panel>
  )
}

function useTaskSelection() {
  const [sel, setSel] = useState<BusinessSelection>({ taskId: null, assemblyId: null, scoreItemId: null })
  return [sel, setSel] as const
}

function ClaimsPanel({ projectId }: { projectId: number }) {
  const [sel, setSel] = useTaskSelection()
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!sel.taskId) { setData(null); return }
    let alive = true
    setData(null); setErr('')
    api.claimTask(sel.taskId)
      .then((d) => { if (alive) setData(d) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [sel.taskId, projectId])

  const claims: any[] = Array.isArray(data) ? data : (data?.claims || data?.items || [])
  return (
    <Panel title="承诺核验">
      <ProjectBusinessSelector projectId={projectId} value={sel} onChange={setSel} levels={['task']} compact />
      {err && <div style={{ padding: 12, color: 'var(--danger,#d9534f)' }}>{err}</div>}
      {!sel.taskId ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>请先选择任务（承诺核验以任务为单位）。</div>
      ) : !data ? <LoadingBlock /> : claims.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>该任务暂无承诺记录。</div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>承诺</th><th>类别</th><th>状态</th></tr></thead>
          <tbody>{claims.map((c, i) => (
            <tr key={c.claim_hash || i}><td>{c.claim_text || c.text}</td><td>{c.category || '—'}</td><td><Tag tone="gray">{c.status || '—'}</Tag></td></tr>
          ))}</tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        来自 <code>GET /api/claims/tasks/{'{taskId}'}</code>；核验状态写入仍走原接口与权限。
      </div>
    </Panel>
  )
}

function ReviewPanel({ projectId }: { projectId: number }) {
  const [sel, setSel] = useTaskSelection()
  const [rows, setRows] = useState<any[] | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!sel.taskId) { setRows(null); return }
    let alive = true
    setRows(null); setErr('')
    api.qualityHistory(sel.taskId)
      .then((d: any) => { if (alive) setRows(Array.isArray(d) ? d : (d?.items || [])) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [sel.taskId, projectId])

  return (
    <Panel title="人工审核（质量历史 / 放行记录）">
      <ProjectBusinessSelector projectId={projectId} value={sel} onChange={setSel} levels={['task']} compact />
      {err && <div style={{ padding: 12, color: 'var(--danger,#d9534f)' }}>{err}</div>}
      {!sel.taskId ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>请先选择任务。</div>
      ) : !rows ? <LoadingBlock /> : rows.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>该任务暂无评分/放行记录。</div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>版本</th><th>分数</th><th>等级</th><th>时间</th></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={r.id || i}><td>{r.task_version ?? '—'}</td><td>{r.score ?? '—'}</td><td>{r.grade ?? '—'}</td><td>{r.created_at ?? '—'}</td></tr>
          ))}</tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        放行仍由 <code>POST /api/quality/tasks/{'{id}'}/override</code> 完成（需权限 + 理由），本页只读。
      </div>
    </Panel>
  )
}

function ArtifactsPanel({ projectId }: { projectId: number }) {
  const [rows, setRows] = useState<any[] | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    setRows(null); setErr('')
    api.projectArtifacts(projectId)
      .then((d: any) => { if (alive) setRows(Array.isArray(d?.items) ? d.items : []) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId])

  if (err) return <Panel title="成果文件"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>
  if (!rows) return <LoadingBlock />
  return (
    <Panel title={`成果文件（${rows.length}）`}>
      {rows.length === 0 ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>本项目暂无成果制品。请先在「投标文件组装」冻结生成。</div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }}>
          <thead><tr><th>文件</th><th>类型</th><th>大小</th><th>SHA256</th><th>操作</th></tr></thead>
          <tbody>{rows.map((a) => (
            <tr key={a.id}>
              <td>{a.file_name}</td><td>{a.artifact_type}</td><td>{a.size_bytes}</td>
              <td style={{ fontFamily: 'monospace', fontSize: 11 }}>{String(a.sha256).slice(0, 12)}…</td>
              <td><a href={a.download_endpoint}>下载</a></td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        下载走既有 <code>GET /api/bid-artifacts/{'{id}'}/download</code>（租户与 RBAC 校验 + SHA256 完整性）。
      </div>
    </Panel>
  )
}

function CoveragePanel({ projectId }: { projectId: number }) {
  const [sel, setSel] = useTaskSelection()
  const [d, setD] = useState<any>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!sel.taskId) { setD(null); setErr(''); return }
    let alive = true
    setD(null); setErr('')
    api.taskCoverage(projectId, sel.taskId)
      .then((r) => { if (alive) setD(r) })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : '加载失败') })
    return () => { alive = false }
  }, [projectId, sel.taskId])

  return (
    <Panel title="覆盖分析">
      <ProjectBusinessSelector projectId={projectId} value={sel} onChange={setSel} levels={['task']} compact />
      {err && <div style={{ padding: 12, color: 'var(--danger,#d9534f)' }}>{err}</div>}
      {!sel.taskId ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>请先选择任务（覆盖分析以任务为单位）。</div>
      ) : !d ? <LoadingBlock /> : !d.has_snapshot ? (
        <div style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          该任务尚未生成质量快照，因此没有覆盖数据（不是 0% 覆盖）。
          请先在评分工作台生成正文并评分。
        </div>
      ) : (
        <>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', padding: '6px 0 12px' }}>
            <Stat label="维度得分率" value={d.score_rate_pct === null ? '—' : `${d.score_rate_pct}%`} hint="非条款覆盖率" />
            <Stat label="条款覆盖维度" value={d.coverage_dimension_pct === null ? '—' : `${d.coverage_dimension_pct}%`} hint="仅该维度" />
            <Stat label="已覆盖维度" value={d.covered_count} />
            <Stat label="未覆盖维度" value={d.uncovered_count} />
            <Stat label="维度总数" value={d.dimension_total} />
            <Stat label="综合得分" value={d.snapshot?.score ?? '—'} hint={d.snapshot?.grade || ''} />
          </div>
          <table className="table" style={{ width: '100%', fontSize: 13 }}>
            <thead><tr><th>维度</th><th>得分</th><th>满分</th><th>状态</th><th>原因</th></tr></thead>
            <tbody>{(d.dimensions || []).map((x: any) => (
              <tr key={x.name}>
                <td>{x.name}</td><td>{x.score}</td><td>{x.max}</td>
                <td><Tag tone={x.covered ? 'green' : 'gray'}>{x.covered ? '已覆盖' : '未覆盖'}</Tag></td>
                <td style={{ maxWidth: 360, overflow: 'hidden', textOverflow: 'ellipsis' }}>{x.reason}</td>
              </tr>
            ))}</tbody>
          </table>
        </>
      )}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
        口径与九维评价同源：维度与得分取自 <code>quality_snapshots.dimensions_json</code>，
        得分率 = Σ得分 / Σ满分（≠ 条款覆盖率）；score&gt;0 记为已覆盖。条款覆盖率仅见「评分要求覆盖」维度。
      </div>
    </Panel>
  )
}

/** 模板与知识：租户级模板库真实读取（GET /api/templates、/api/templates/kinds）。
 *  注意：目前没有 project↔template 关联表，因此只能展示"租户可用模板"，
 *  不能声称"本项目用过哪些模板"——这是数据缺口，不是渲染问题。 */
function TemplatesPanel() {
  const [kinds, setKinds] = useState<Array<{ code: string; label: string }>>([])
  const [rows, setRows] = useState<Array<Record<string, any>>>([])
  const [kind, setKind] = useState('')
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    api.templateKinds()
      .then((r: any) => { if (alive) setKinds(r?.kinds || []) })
      .catch((e: any) => { if (alive) setErr(e?.message || '模板分类加载失败') })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    let alive = true
    setErr('')
    api.templateList(kind || undefined)
      .then((r: any) => { if (alive) setRows(r?.templates || []) })
      .catch((e: any) => { if (alive) { setRows([]); setErr(e?.message || '模板列表加载失败') } })
    return () => { alive = false }
  }, [kind])

  if (err) return <Panel title="模板与知识"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>

  return (
    <Panel title={`模板与知识（租户级 · ${rows.length}）`}>
      <div className="sw-tools" style={{ marginBottom: 10 }}>
        <select data-testid="pw-template-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">全部分类</option>
          {kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
        </select>
      </div>
      {rows.length === 0 ? (
        <div data-testid="pw-template-empty" style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          租户尚未创建方案模板。模板库是租户级资产（不复制到项目），
          创建入口在「模板工作台」。
          <div style={{ marginTop: 6, fontSize: 12 }}>
            数据缺口：当前没有 project↔template 关联表，本页无法回答「本项目用过哪些模板」，
            如需该视图须先补关联模型（未擅自建表）。
          </div>
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }} data-testid="pw-templates">
          <thead><tr><th>#</th><th>名称</th><th>分类</th><th>版本</th></tr></thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.id}>
                <td>{t.id}</td>
                <td>{t.name || t.title || '—'}</td>
                <td>{t.kind || '—'}</td>
                <td>{t.version_no ?? t.version ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}

/** AI 生成：真实读取 Provider 配置状态；生成动作受"逐次授权"闸门约束，
 *  因此本页只呈现可用性与闸门说明，不提供一键生成（避免绕过授权）。 */
function AiPanel() {
  const [providers, setProviders] = useState<Array<Record<string, any>>>([])
  const [allowed, setAllowed] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    api.aiProviders()
      .then((r: any) => { if (alive) { setProviders(r?.providers || []); setAllowed(!!r?.private_allowed) } })
      .catch((e: any) => { if (alive) setErr(e?.message || 'Provider 列表加载失败') })
    return () => { alive = false }
  }, [])

  if (err) return <Panel title="AI 生成"><div style={{ padding: 14, color: 'var(--danger,#d9534f)' }}>{err}</div></Panel>

  const enabled = providers.filter((p) => p.enabled)
  return (
    <Panel title={`AI 生成（Provider ${providers.length} · 已启用 ${enabled.length}）`}>
      {providers.length === 0 ? (
        <div data-testid="pw-ai-empty" style={{ padding: 14, color: 'var(--muted)', fontSize: 13 }}>
          租户尚未配置 AI Provider。请先在「AI Provider 配置」中添加。
        </div>
      ) : (
        <table className="table" style={{ width: '100%', fontSize: 13 }} data-testid="pw-ai-providers">
          <thead><tr><th>名称</th><th>模型</th><th>状态</th><th>密钥</th></tr></thead>
          <tbody>
            {providers.map((p) => (
              <tr key={p.id}>
                <td>{p.name}</td>
                <td>{p.model}</td>
                <td><Tag tone={p.enabled ? 'green' : 'gray'}>{p.enabled ? '已启用' : '停用'}</Tag></td>
                <td>{p.api_key_masked || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="sw-note" style={{ marginTop: 10 }}>
        AI 外发需逐次授权（请求预览 → payload 哈希 → 模型钉死 → 15 分钟过期），
        因此此处不提供「一键生成」：未授权的生成请求会被服务端拒绝。
        private_allowed = {String(allowed)}
      </div>
    </Panel>
  )
}
