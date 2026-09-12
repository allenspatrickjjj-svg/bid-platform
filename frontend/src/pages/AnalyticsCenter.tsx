import { useEffect, useState } from 'react'
import { PageTitle, Panel, StatCard, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { api } from '../api'

interface TrendPoint { month: string; bids: number; wins: number }
interface TopUnit { unit: string; amount: number }
interface BrandUse { brand: string; count: number }
interface LostReason { name: string; reason: string }

interface StatsResponse {
  win_rate: number
  won_amount: number
  won_count: number
  lost_count: number
  trend: TrendPoint[]
  top_units: TopUnit[]
  brands: BrandUse[]
  lost_reasons: LostReason[]
}

function TrendChart({ trend }: { trend: TrendPoint[] }) {
  const w = 560, h = 180, pad = 30, gap = 40
  const max = Math.max(1, ...trend.map((t) => t.bids))
  const bw = (w - pad * 2 - gap * (trend.length - 1)) / Math.max(1, trend.length)
  const ys = (v: number) => h - pad - (v / max) * (h - pad * 2)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height="180">
      {[0, 1, 2, 3].map((i) => {
        const y = h - pad - (i / 3) * (h - pad * 2)
        return <line key={i} x1={pad} y1={y} x2={w - pad} y2={y} stroke="var(--ic-neutral)" strokeWidth="1" />
      })}
      {trend.map((d, i) => {
        const x = pad + i * (bw + gap)
        return (
          <g key={d.month}>
            <rect x={x} y={ys(d.bids)} width={bw} height={h - pad - ys(d.bids)} rx="4" fill="var(--primary)" opacity="0.9" />
            <rect x={x + bw + 4} y={ys(d.wins)} width={Math.max(4, bw - 8)} height={h - pad - ys(d.wins)} rx="3" fill="var(--green)" opacity="0.85" />
            <text x={x + bw / 2} y={h - pad + 16} fontSize="11" fill="var(--text-3)" textAnchor="middle">{d.month.slice(5)}月</text>
            <text x={x + 2} y={ys(d.bids) - 4} fontSize="9" fill="var(--primary)" fontWeight="600">{d.bids}</text>
          </g>
        )
      })}
    </svg>
  )
}

export default function AnalyticsCenter() {
  const [data, setData] = useState<StatsResponse | null>(null)
  useEffect(() => {
    api.getStats()
      .then((d) => setData(d as unknown as StatsResponse))
      .catch(console.error)
  }, [])

  if (!data) return <LoadingBlock />

  return (
    <>
      <PageTitle title="📈 数据统计与 AI 决策中心" sub="投标数量、中标率、中标金额、采购单位与品牌多维统计" />
      <StatGrid cols={4}>
        <StatCard label="中标率" value={`${data.win_rate}%`} icon="🎯" bg="var(--ic-red)" tone="up" />
        <StatCard label="累计中标金额" value={`¥${data.won_amount}万`} icon="💰" bg="var(--ic-amber)" tone="warn" />
        <StatCard label="中标项目" value={data.won_count} icon="🏆" bg="var(--ic-green)" tone="down" />
        <StatCard label="未中标项目" value={data.lost_count} icon="📉" bg="var(--ic-neutral)" />
      </StatGrid>

      <div className="grid-2" style={{ marginBottom: 14 }}>
        <Panel title="投标 / 中标趋势">
          <div className="legend"><span><i style={{ background: 'var(--primary)' }} />投标数量</span><span><i style={{ background: 'var(--green)' }} />中标数量</span></div>
          <TrendChart trend={data.trend} />
        </Panel>
        <Panel title="采购单位中标金额 Top">
          {data.top_units.length === 0 && <EmptyBlock />}
          {data.top_units.map((u, i) => (
            <div className="mini-stat" key={u.unit}>
              <span>{['🥇', '🥈', '🥉'][i] || '🏅'} {u.unit}</span>
              <span className="ms-v">¥{u.amount}万</span>
            </div>
          ))}
        </Panel>
      </div>

      <div className="grid-2">
        <Panel title="品牌使用分布">
          {data.brands.map((b) => (
            <div className="mini-stat" key={b.brand}>
              <span>{b.brand}</span>
              <span className="ms-v">{b.count} 次</span>
            </div>
          ))}
        </Panel>
        <Panel title="未中标原因复盘">
          {data.lost_reasons.length === 0 && <EmptyBlock>暂无未中标记录</EmptyBlock>}
          {data.lost_reasons.map((r, i) => (
            <div className="risk-item" key={i}>
              <div className="r-ic" style={{ background: 'var(--ic-green)' }}>💡</div>
              <div className="r-txt"><div className="r-t">{r.name}</div><div className="r-s">{r.reason}</div></div>
            </div>
          ))}
        </Panel>
      </div>
    </>
  )
}
