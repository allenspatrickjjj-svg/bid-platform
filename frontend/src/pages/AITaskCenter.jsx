import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify } from '../components.jsx'
import { api } from '../api.js'

const TENANT = 1
const STATUS_LABEL = { pending: '待执行', running: '执行中', completed: '已完成', failed: '已拒绝', cancelled: '已取消', awaiting_review: '待人工确认' }
const STATUS_TONE = { pending: 'gray', running: 'blue', completed: 'green', failed: 'red', cancelled: 'gray', awaiting_review: 'amber' }

export default function AITaskCenter() {
  const [jobs, setJobs] = useState(null)
  const [filter, setFilter] = useState('all') // all | awaiting_review | completed | ...
  const [detailId, setDetailId] = useState(null)
  const [reviews, setReviews] = useState([])
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    api.listJobs(TENANT).then(setJobs).catch((e) => { notify(e.message, 'err'); setJobs([]) })
  }, [reloadKey])

  const openDetail = useCallback(async (job) => {
    if (detailId === job.id) { setDetailId(null); setReviews([]); return }
    setDetailId(job.id)
    try { setReviews(await api.listJobReviews(job.id, TENANT)) } catch { setReviews([]) }
  }, [detailId])

  if (!jobs) return <div className="empty">加载中…</div>

  const filtered = jobs.filter((j) => filter === 'all' || j.status === filter)

  const confirm = async (job, decision) => {
    if (decision === 'accept' && !window.confirm(`确认接受 AI 结果并生成最终版？`)) return
    if (decision === 'reject' && !window.confirm(`确认拒绝该 AI 结果？不可撤销。`)) return
    try {
      const rr = await api.humanReviewJob(job.id, decision, '评审员')
      const verb = { accept: '已接受并生成最终版', reject: '已拒绝', revise: '已标记修订' }[decision]
      notify(`${verb}（final_version=${rr.final_version ?? '—'}）`)
      reload()
    } catch (e) { notify(e.message, 'err') }
  }

  return (
    <>
      <PageTitle
        title="🤖 AI 任务与结果确收"
        sub="外部 AI 执行任务（WorkBuddy）回传的 Recommendation 在此人工确认；AI 结果 ≠ 最终版，接受才产 Final"
      />

      <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(4,1fr)' }}>
        <StatCard label="全部任务" value={jobs.length} icon="🤖" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="待人工确认" value={jobs.filter((j) => j.status === 'awaiting_review').length} icon="⏳" bg="var(--ic-amber)" tone="warn" />
        <StatCard label="已完成" value={jobs.filter((j) => j.status === 'completed').length} icon="✅" bg="var(--ic-green)" tone="down" />
        <StatCard label="已拒绝/失败" value={jobs.filter((j) => j.status === 'failed').length} icon="❌" bg="var(--ic-red)" tone="up" />
      </div>

      <Panel title="AI 任务列表">
        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          {['all', 'awaiting_review', 'running', 'completed', 'failed'].map((s) => (
            <button key={s} className={`nav-item ${filter === s ? 'active' : ''}`}
              style={{ padding: '4px 12px', width: 'auto' }}
              onClick={() => setFilter(s)}>
              {s === 'all' ? '全部' : (STATUS_LABEL[s] || s)}
            </button>
          ))}
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>#</th><th>类型</th><th>状态</th><th>Recommendation 摘要</th><th>创建</th><th>操作</th></tr></thead>
            <tbody>
              {filtered.length === 0 && <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无任务</td></tr>}
              {filtered.map((j) => (
                <tr key={j.id}>
                  <td>{j.id}</td>
                  <td><Tag tone="blue">{j.job_type}</Tag></td>
                  <td><Tag tone={STATUS_TONE[j.status] || 'gray'}>{STATUS_LABEL[j.status] || j.status}</Tag></td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 320 }}>
                    {j.result ? (j.result.content || j.result.final || JSON.stringify(j.result).slice(0, 60)) : '—'}
                  </td>
                  <td style={{ color: 'var(--text-2)' }}>{j.created_at || '—'}</td>
                  <td>
                    {j.status === 'awaiting_review' ? (
                      <div style={{ display: 'flex', gap: 6 }}>
                        <button className="btn" style={{ padding: '3px 12px' }} onClick={() => confirm(j, 'accept')}>接受</button>
                        <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => confirm(j, 'reject')}>拒绝</button>
                      </div>
                    ) : (
                      <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => openDetail(j)}>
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

      {detailId && (
        <Panel title={`确认记录（Job #${detailId}）`}>
          {reviews.length === 0 && <div className="empty">暂无确认记录</div>}
          {reviews.map((r) => (
            <div key={r.id} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
              <Tag tone={r.decision === 'accept' ? 'green' : r.decision === 'reject' ? 'red' : 'amber'}>
                {r.decision}
              </Tag>{' '}
              评审人：{r.reviewed_by || '—'}
              {r.final_version != null && <span style={{ marginLeft: 8 }}>→ Final v{r.final_version}</span>}
              {r.note && <div style={{ color: 'var(--text-2)', fontSize: 12.5, marginTop: 2 }}>{r.note}</div>}
            </div>
          ))}
        </Panel>
      )}
    </>
  )
}