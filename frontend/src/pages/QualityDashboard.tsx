import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Row = {
  project_id: number; name: string; tasks: number; scored: number
  avg_score: number | null; min_score: number | null
  grades: Record<string, number>; last_scored_at: string
}
type Dash = {
  projects: Row[]
  weak: Array<{ task_id: number; project_id: number; title: string; score: number; grade: string; task_version: number; top_issue: string }>
  trend: Array<{ date: string; avg: number; count: number }>
  totals: { projects: number; tasks: number; scored: number; avg_score: number | null; blocked: number; threshold: number; grades: Record<string, number> }
  note: string
}

const GRADE_COLOR: Record<string, string> = {
  优秀: '#1f7a3f', 良好: '#2f6feb', 待完善: '#8a5a00', 不合格: '#a12626',
}

export default function QualityDashboard() {
  const [d, setD] = useState<Dash | null>(null)
  const [busy, setBusy] = useState('')

  const load = useCallback(async () => {
    setBusy('加载中…')
    try { setD(await api.qualityDashboard() as unknown as Dash) }
    catch (e) { notify((e as Error).message || '加载失败', 'err') }
    finally { setBusy('') }
  }, [])

  useEffect(() => { void load() }, [load])

  if (!d) return <Panel title="跨项目质量看板">{busy || '加载中…'}</Panel>

  const t = d.totals
  const trendMax = Math.max(100, ...d.trend.map((x) => x.avg))

  return (
    <>
      <PageTitle title="跨项目质量看板"
                 sub={`按每个任务最新一次评分统计 · 阈值 ${t.threshold} · ${d.note}`} />

      <Panel title="总览">
        <div className="pe-grid">
          <div><span>项目数</span><strong>{t.projects}</strong></div>
          <div><span>方案任务</span><strong>{t.tasks}</strong></div>
          <div><span>已评分</span><strong>{t.scored}</strong></div>
          <div><span>平均质量分</span><strong>{t.avg_score ?? '—'}</strong></div>
          <div><span>低于阈值</span><strong style={{ color: t.blocked ? '#a12626' : 'inherit' }}>{t.blocked}</strong></div>
        </div>
        <p className="sw-note" style={{ marginTop: 10 }}>
          等级分布：
          {Object.entries(t.grades).map(([k, v]) => (
            <span key={k} style={{ marginRight: 12, color: GRADE_COLOR[k] }}>{k} {v}</span>
          ))}
        </p>
      </Panel>

      <Panel title="按项目">
        {d.projects.length === 0 ? <EmptyBlock>还没有项目数据</EmptyBlock> : (
          <div className="sw-scroll">
            <table>
              <thead><tr><th>项目</th><th>任务</th><th>已评分</th><th>平均分</th><th>最低分</th><th>等级分布</th><th>最近评分</th></tr></thead>
              <tbody>
                {d.projects.map((p) => (
                  <tr key={p.project_id} data-testid={`qd-proj-${p.project_id}`}>
                    <td>{p.name}</td>
                    <td>{p.tasks}</td>
                    <td>{p.scored}</td>
                    <td>{p.avg_score ?? '—'}</td>
                    <td>{p.min_score ?? '—'}</td>
                    <td className="sw-muted-clip">
                      {Object.entries(p.grades).filter(([, v]) => v > 0)
                        .map(([k, v]) => `${k}${v}`).join(' / ') || '—'}
                    </td>
                    <td>{p.last_scored_at || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="薄弱评分点（最新评分最低的 10 条）">
        {d.weak.length === 0 ? <EmptyBlock>暂无评分数据</EmptyBlock> : (
          <div className="sw-scroll">
            <table>
              <thead><tr><th>任务</th><th>分数</th><th>等级</th><th>版本</th><th>首要问题</th></tr></thead>
              <tbody>
                {d.weak.map((w) => (
                  <tr key={w.task_id}>
                    <td>{w.title}</td>
                    <td style={{ color: GRADE_COLOR[w.grade] || 'inherit' }}>{w.score}</td>
                    <td>{w.grade}</td>
                    <td>v{w.task_version}</td>
                    <td className="sw-muted-clip">{w.top_issue || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="质量趋势（按评分日期）">
        {d.trend.length === 0 ? <EmptyBlock>暂无趋势数据</EmptyBlock> : (
          <svg viewBox="0 0 720 220" width="100%" height={220} data-testid="qd-trend">
            {[0, 25, 50, 75, 100].map((y) => (
              <g key={y}>
                <line x1="40" y1={200 - y * 1.6} x2="700" y2={200 - y * 1.6} stroke="#e3e6ea" />
                <text x="4" y={204 - y * 1.6} fontSize="10" fill="#6b7280">{y}</text>
              </g>
            ))}
            <polyline fill="none" stroke="#2f6feb" strokeWidth="2"
                      points={d.trend.map((p, i) => {
                        const x = 40 + (d.trend.length === 1 ? 0 : (i / (d.trend.length - 1)) * 660)
                        const y = 200 - (p.avg / trendMax) * 160
                        return `${x.toFixed(1)},${y.toFixed(1)}`
                      }).join(' ')} />
            {d.trend.map((p, i) => {
              const x = 40 + (d.trend.length === 1 ? 0 : (i / (d.trend.length - 1)) * 660)
              const y = 200 - (p.avg / trendMax) * 160
              return <circle key={p.date} cx={x} cy={y} r="3" fill="#2f6feb" />
            })}
            {d.trend.map((p, i) => {
              const x = 40 + (d.trend.length === 1 ? 0 : (i / (d.trend.length - 1)) * 660)
              return <text key={p.date} x={x} y="214" fontSize="10" fill="#6b7280" textAnchor="middle">{p.date.slice(5)}</text>
            })}
            <line x1="40" y1={200 - (t.threshold / trendMax) * 160} x2="700" y2={200 - (t.threshold / trendMax) * 160}
                  stroke="#a12626" strokeDasharray="4 4" />
            <text x="600" y={200 - (t.threshold / trendMax) * 160 - 4} fontSize="10" fill="#a12626">阈值 {t.threshold}</text>
          </svg>
        )}
      </Panel>

      <div className="sw-tools">
        <button className="btn ghost" onClick={load} data-testid="qd-reload">{busy || '刷新'}</button>
      </div>
    </>
  )
}
