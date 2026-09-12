import { useEffect, useState } from 'react'
import { PageTitle, Tag, StatCard, StatGrid, LoadingBlock } from '../components'
import { api, type Id } from '../api'

interface ResultSummary {
  total: number
  in_progress: number
  won: number
  lost: number
  won_amount: number
  win_rate: number
}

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

interface ResultsResponse {
  summary: ResultSummary
  items: ResultItem[]
}

export default function ResultsCenter() {
  const [data, setData] = useState<ResultsResponse | null>(null)
  const [filter, setFilter] = useState('全部')

  useEffect(() => {
    api.getResults()
      .then((d) => setData(d as unknown as ResultsResponse))
      .catch(console.error)
  }, [])

  if (!data) return <LoadingBlock />

  const { summary, items } = data
  const filtered = items.filter((it) => {
    if (filter === '全部') return true
    if (filter === '已结束') return it.result != null
    return it.result?.result === filter
  })

  return (
    <>
      <PageTitle title="🏁 项目结果中心" sub="中标 / 未中标 / 排名检索统计，沉淀采购单位与代理机构信息" />
      <StatGrid cols={5}>
        <StatCard label="全部项目" value={summary.total} icon="📁" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中" value={summary.in_progress} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="中标" value={summary.won} icon="🏆" bg="var(--ic-red)" tone="up" />
        <StatCard label="未中标" value={summary.lost} icon="📉" bg="var(--ic-green)" tone="down" />
        <StatCard label="中标金额" value={`¥${summary.won_amount}万`} icon="💰" bg="var(--ic-amber)" tone="warn" />
      </StatGrid>

      <div className="panel">
        <div className="panel-h">
          <div style={{ display: 'flex', gap: 8 }}>
            {['全部', '进行中', '已结束', '中标', '未中标'].map((f) => (
              <button key={f} className={`nav-item ${filter === f ? 'active' : ''}`} style={{ padding: '4px 12px', width: 'auto' }} onClick={() => setFilter(f)}>{f}</button>
            ))}
          </div>
          <span className="more">中标率 {summary.win_rate}%</span>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>项目名称</th><th>采购单位</th><th>代理机构</th><th>预算(万)</th><th>结果</th><th>排名</th><th>中标金额(万)</th><th>得分</th><th>原因</th></tr></thead>
            <tbody>
              {filtered.map((it) => {
                const r = it.result
                return (
                  <tr key={it.id}>
                    <td style={{ fontWeight: 600 }}>{it.name}</td>
                    <td>{r ? r.purchase_unit : it.tenderer}</td>
                    <td>{r ? r.agency : it.agency}</td>
                    <td>{it.budget}</td>
                    <td>{r ? <Tag tone={r.result === '中标' ? 'green' : 'red'}>{r.result}</Tag> : <Tag tone="blue">进行中</Tag>}</td>
                    <td>{r?.rank ? `第 ${r.rank} 名` : '—'}</td>
                    <td>{r?.bid_amount ? `${r.bid_amount}` : '—'}</td>
                    <td>{r?.score ?? '—'}</td>
                    <td style={{ color: 'var(--text-2)', maxWidth: 220 }}>{r?.reason || '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
