import { useEffect, useState } from 'react'
import { PageTitle, Tag, StatCard, StatGrid, LoadingBlock } from '../components'
import { api, type Id } from '../api'

// 结果中心读取服务端按当前会话租户聚合的项目结果视图。
// 项目和租户范围均由后端认证上下文解析，前端不携带固定业务 ID。

interface ResultItem {
  id: Id
  name: string
  tenderer?: string
  agency?: string
  budget?: number
  result?: {
    purchase_unit?: string
    agency?: string
    result?: string
    rank?: number
    bid_amount?: number
    score?: number
    reason?: string
  } | null
}

interface ResultsSummary {
  total: number
  in_progress: number
  won: number
  lost: number
  won_amount: number
  win_rate: number
}

export default function ResultsCenter() {
  const [data, setData] = useState<{ summary: ResultsSummary; items: ResultItem[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('全部')

  useEffect(() => {
    let cancelled = false
    setError(null)
    api
      .getResults()
      .then((response) => {
        if (cancelled) return
        setData(response as unknown as { summary: ResultsSummary; items: ResultItem[] })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setError(err instanceof Error ? err.message : String(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) {
    return (
      <div className="panel">
        <div className="panel-b re-error">
          加载失败：{error}
        </div>
      </div>
    )
  }
  if (!data) return <LoadingBlock />

  const { summary, items } = data
  const filtered = items.filter((it) => {
    if (filter === '全部') return true
    if (filter === '进行中') return it.result == null
    if (filter === '已结束') return it.result != null
    return it.result?.result === filter
  })

  return (
    <>
      <PageTitle title="🏁 项目结果中心" sub="中标 / 未中标 / 排名检索统计" />
      <StatGrid cols={5}>
        <StatCard label="全部项目" value={summary.total} icon="📁" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中" value={summary.in_progress} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="中标" value={summary.won} icon="🏆" bg="var(--ic-red)" tone="up" />
        <StatCard label="未中标" value={summary.lost} icon="📉" bg="var(--ic-green)" tone="down" />
        <StatCard label="中标金额" value={`¥${summary.won_amount}万`} icon="💰" bg="var(--ic-amber)" tone="warn" />
      </StatGrid>

      <div className="panel">
        <div className="panel-h">
          <div className="re-row">
            {['全部', '进行中', '已结束', '中标', '未中标'].map((f) => (
              <button key={f} className={`nav-item re-chip ${filter === f ? 'active' : ''}`} onClick={() => setFilter(f)}>{f}</button>
            ))}
          </div>
          <span className="more">中标率 {summary.win_rate}%</span>
        </div>
        <div className="re-scroll">
          <table>
            <thead><tr><th>项目名称</th><th>采购单位</th><th>代理机构</th><th>预算(万)</th><th>结果</th><th>排名</th><th>中标金额(万)</th><th>得分</th><th>原因</th></tr></thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr><td colSpan={9} className="re-muted-clip">暂无结果数据</td></tr>
              ) : (
                filtered.map((it) => {
                  const r = it.result
                  return (
                    <tr key={it.id}>
                      <td className="re-strong">{it.name}</td>
                      <td>{r ? r.purchase_unit : it.tenderer}</td>
                      <td>{r ? r.agency : it.agency}</td>
                      <td>{it.budget ?? '—'}</td>
                      <td>{r ? <Tag tone={r.result === '中标' ? 'green' : 'red'}>{r.result}</Tag> : <Tag tone="blue">进行中</Tag>}</td>
                      <td>{r?.rank ? `第 ${r.rank} 名` : '—'}</td>
                      <td>{r?.bid_amount ? `${r.bid_amount}` : '—'}</td>
                      <td>{r?.score ?? '—'}</td>
                      <td className="re-muted-clip">{r?.reason || '—'}</td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
