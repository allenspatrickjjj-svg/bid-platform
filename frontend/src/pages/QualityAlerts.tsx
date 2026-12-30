import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Alert = {
  alert_key: string; task_id: number; project_id: number; project: string; task: string
  category: string; level: string; title: string; detail: string; suggestion: string
  score: number | null; grade: string | null; task_version: number; scored_at: string
  status: string; remediation_id: number | null
}
type Alerts = { alerts: Alert[]; total: number; by_category: Record<string, number>; by_status: Record<string, number>; threshold: number; note: string }
type Compare = {
  task_id: number
  from: { score: number; grade: string; task_version: number; created_at: string; content_hash: string } | null
  to: { score: number; grade: string; task_version: number; created_at: string; content_hash: string } | null
  score_delta: number
  dimensions: Array<{ name: string; from: number; to: number; delta: number }>
  issues: { added: string[]; resolved: string[]; remaining: string[]; counts: { added: number; resolved: number; remaining: number } }
  note: string
}

const CATEGORIES = ['质量等级', '技术风险', '商务风险', '真实性风险', '内容质量']
const STATUS_LABEL: Record<string, string> = { pending: '待处理', in_progress: '处理中', done: '已完成' }

export default function QualityAlerts() {
  const [d, setD] = useState<Alerts | null>(null)
  const [cat, setCat] = useState('')
  const [status, setStatus] = useState('')
  const [pid, setPid] = useState('')
  const [projects, setProjects] = useState<Array<{ project_id: number; name: string }>>([])
  const [cmp, setCmp] = useState<Compare | null>(null)
  // 显式状态机：加载 / 有数据 / 空 / 功能未纳入本次发布 / 其它错误。
  // 之前只有 `d` 一个变量，请求一失败就永久停在「加载中」。
  const [phase, setPhase] = useState<'loading' | 'ready' | 'empty' | 'unavailable' | 'error'>('loading')
  const [errText, setErrText] = useState('')

  const load = useCallback(async () => {
    setPhase('loading'); setErrText('')
    try {
      const qs = new URLSearchParams({
        ...(cat ? { category: cat } : {}),
        ...(status ? { status } : {}),
        ...(pid ? { project_id: pid } : {}),
      }).toString()
      // 走 api 封装：统一带 token 与 tenantStore 的租户头，
      // 不再用 localStorage 里不存在的 currentTenantId 兜底成别的租户。
      const res = await api.qualityAlerts(qs) as unknown as Alerts
      setD(res)
      setPhase((res.alerts?.length ?? 0) === 0 ? 'empty' : 'ready')
    } catch (e: any) {
      setD(null)
      if (e?.status === 503) {
        setPhase('unavailable')
        setErrText(e?.payload?.message || '该功能未包含在本次发布中')
      } else {
        setPhase('error')
        setErrText(e?.message || '加载失败')
      }
    }
  }, [cat, status, pid])

  useEffect(() => { void load() }, [load])
  useEffect(() => {
    void (async () => {
      try {
        const r = await api.qualityDashboard() as unknown as { projects: Array<{ project_id: number; name: string }> }
        setProjects(r.projects || [])
      } catch { /* 忽略 */ }
    })()
  }, [])

  const act = async (a: Alert, next: string) => {
    try {
      if (a.remediation_id) {
        await api.updateRemediation(a.remediation_id, { status: next })
      } else {
        await api.createRemediation({
          task_id: a.task_id, alert_key: a.alert_key, title: a.title,
          detail: a.detail, suggestion: a.suggestion, category: a.category,
          level: a.level, status: next,
        })
      }
      notify(`已标记为${STATUS_LABEL[next] || next}`)
      await load()
    } catch (e) { notify((e as Error).message || '操作失败', 'err') }
  }

  const showCompare = async (taskId: number) => {
    try { setCmp(await api.qualityCompare(taskId) as unknown as Compare) }
    catch (e) { notify((e as Error).message || '对比失败', 'err') }
  }

  return (
    <>
      <PageTitle title="质量预警与整改"
                 sub={phase === 'ready' || phase === 'empty'
                   ? `共 ${d?.total ?? 0} 条预警 · 阈值 ${d?.threshold ?? '—'} · ${d?.note ?? ''}`
                   : phase === 'loading' ? '加载中…'
                   : phase === 'unavailable' ? '功能未包含在本次发布中'
                   : '加载失败'} />

      <Panel title="筛选">
        <div className="form-grid">
          <label className="field"><span>项目</span>
            <select value={pid} onChange={(e) => setPid(e.target.value)} data-testid="qa-project">
              <option value="">全部项目</option>
              {projects.map((p) => <option key={p.project_id} value={p.project_id}>{p.name}</option>)}
            </select></label>
          <label className="field"><span>类别</span>
            <select value={cat} onChange={(e) => setCat(e.target.value)} data-testid="qa-category">
              <option value="">全部类别</option>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select></label>
          <label className="field"><span>整改状态</span>
            <select value={status} onChange={(e) => setStatus(e.target.value)} data-testid="qa-status">
              <option value="">全部</option>
              <option value="pending">待处理</option>
              <option value="in_progress">处理中</option>
              <option value="done">已完成</option>
            </select></label>
        </div>
        <p className="sw-note">
          {d ? `分类分布：${Object.entries(d.by_category).map(([k, v]) => `${k}${v}`).join(' / ') || '—'}　`
              + `状态：${Object.entries(d.by_status).map(([k, v]) => `${STATUS_LABEL[k] || k}${v}`).join(' / ') || '—'}` : ''}
        </p>
      </Panel>

      <Panel title="预警列表">
        {phase === 'loading' && <EmptyBlock>正在加载预警…</EmptyBlock>}

        {phase === 'unavailable' && (
          <div data-testid="qa-unavailable" className="sw-note"
               style={{ borderColor: 'var(--border)', lineHeight: 1.9 }}>
            <div style={{ fontWeight: 600 }}>该功能未包含在本次发布中</div>
            <div style={{ fontSize: 12, marginTop: 4 }}>
              {errText}（错误码 QUALITY_REMEDIATION_NOT_INCLUDED）
            </div>
            <div style={{ fontSize: 12, marginTop: 4 }}>
              质量快照、项目管理、导入与工作台不受影响。
            </div>
            <button className="btn" data-testid="qa-retry" style={{ marginTop: 8 }}
                    onClick={() => void load()}>重试</button>
          </div>
        )}

        {phase === 'error' && (
          <div data-testid="qa-error" className="sw-note"
               style={{ borderColor: 'var(--danger,#d9534f)', lineHeight: 1.9 }}>
            <div style={{ fontWeight: 600 }}>预警加载失败</div>
            <div style={{ fontSize: 12, marginTop: 4 }}>{errText}</div>
            <button className="btn" data-testid="qa-retry" style={{ marginTop: 8 }}
                    onClick={() => void load()}>重试</button>
          </div>
        )}

        {phase === 'empty' && <EmptyBlock>当前筛选下没有预警</EmptyBlock>}

        {phase === 'ready' && d && (
            <div className="sw-scroll">
              <table>
                <thead>
                  <tr><th>等级</th><th>项目</th><th>任务</th><th>类别</th><th>问题</th><th>分数</th><th>状态</th><th>操作</th></tr>
                </thead>
                <tbody>
                  {d.alerts.map((a) => (
                    <tr key={a.alert_key} data-testid={`qa-row-${a.alert_key}`}>
                      <td style={{ color: a.level === 'high' ? '#a12626' : '#8a5a00' }}>
                        {a.level === 'high' ? '高' : '中'}
                      </td>
                      <td className="sw-muted-clip">{a.project}</td>
                      <td className="sw-muted-clip">{a.task}</td>
                      <td>{a.category}</td>
                      <td>
                        <div>{a.title}</div>
                        <div className="sw-note">{a.detail?.slice(0, 80)}</div>
                        {a.suggestion && <div className="sw-note">建议：{a.suggestion}</div>}
                      </td>
                      <td>{a.score ?? '—'}{a.grade ? `（${a.grade}）` : ''}</td>
                      <td>{STATUS_LABEL[a.status] || a.status}</td>
                      <td>
                        <button className="btn ghost sw-btn-xs" onClick={() => act(a, 'in_progress')}>处理中</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => act(a, 'done')}>已完成</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => showCompare(a.task_id)}>对比</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Panel>

      {cmp && (
        <Panel title="整改前后对比">
          {!cmp.from || !cmp.to ? <EmptyBlock>{cmp.note}</EmptyBlock> : (
            <>
              <p data-testid="qa-compare-summary">
                分数 {cmp.from.score}（{cmp.from.grade}，v{cmp.from.task_version}）
                {' → '}
                {cmp.to.score}（{cmp.to.grade}，v{cmp.to.task_version}）
                <strong style={{ marginLeft: 8, color: cmp.score_delta >= 0 ? '#1f7a3f' : '#a12626' }}>
                  {cmp.score_delta >= 0 ? '+' : ''}{cmp.score_delta}
                </strong>
              </p>
              <p className="sw-note">
                问题：新增 {cmp.issues.counts.added} / 已解决 {cmp.issues.counts.resolved} / 仍存在 {cmp.issues.counts.remaining}
                　· 正文哈希 {cmp.from.content_hash?.slice(0, 10)} → {cmp.to.content_hash?.slice(0, 10)}
              </p>
              <div className="sw-scroll">
                <table>
                  <thead><tr><th>维度</th><th>整改前</th><th>整改后</th><th>变化</th></tr></thead>
                  <tbody>
                    {cmp.dimensions.map((x) => (
                      <tr key={x.name}>
                        <td>{x.name}</td><td>{x.from}</td><td>{x.to}</td>
                        <td style={{ color: x.delta > 0 ? '#1f7a3f' : x.delta < 0 ? '#a12626' : 'inherit' }}>
                          {x.delta > 0 ? '+' : ''}{x.delta}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {cmp.issues.resolved.length > 0 && (
                <>
                  <p className="sw-note">已解决问题</p>
                  <ul className="diff-add">{cmp.issues.resolved.map((t, i) => <li key={i}>{t.slice(0, 70)}</li>)}</ul>
                </>
              )}
              {cmp.issues.added.length > 0 && (
                <>
                  <p className="sw-note">新增问题</p>
                  <ul className="diff-del">{cmp.issues.added.map((t, i) => <li key={i}>{t.slice(0, 70)}</li>)}</ul>
                </>
              )}
              <button className="btn ghost" onClick={() => setCmp(null)}>关闭</button>
            </>
          )}
        </Panel>
      )}

      <div className="sw-tools">
        <button className="btn ghost" onClick={load} data-testid="qa-reload">{phase === 'loading' ? '刷新中…' : '刷新'}</button>
      </div>
    </>
  )
}
