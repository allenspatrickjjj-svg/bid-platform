import { useEffect, useState } from 'react'
import { StatGrid, LoadingBlock } from '../components'

import { useNavigate } from 'react-router-dom'
import { api, type Id } from '../api'

const stageTag: Record<string, string> = {
  '获取招标文件': 'gray', '招标分析': 'gray', '评审分析': 'blue', '投标策略': 'blue',
  '产品寻源': 'purple', '产品选型': 'purple', '方案编制': 'blue', '成本报价': 'amber',
  '文件编制': 'amber', '内部审核': 'gray', '正式投标': 'gray', '开标结果': 'gray',
}
const riskTag: Record<string, string> = { '高': 'red', '中': 'amber', '低': 'green' }

interface Kpis {
  active_count: number
  due_7d: number
  tasks_open: number
  risk_count: number
  month_bids: number
  won_amount: number
  win_rate: number
}

interface HomeProject {
  id: Id
  name: string
  tenderer: string
  deadline: string
  stage: string
  completion: number
  score?: number | string | null
  risk: string
  owner: string
}

interface RiskItem { level: string; name: string; desc: string; days: number }
interface Suggestion { level: string; title: string; desc: string; action: string }
interface StatPoint { month: string; bids: number; wins: number }
interface RecentItem { icon: string; name: string; time: string }

interface HomeData {
  kpis: Kpis
  projects: HomeProject[]
  risks: RiskItem[]
  suggestions: Suggestion[]
  stats: StatPoint[]
  recent: RecentItem[]
}

function MiniChart({ stats }: { stats: StatPoint[] }) {
  const w = 320, h = 120, pad = 26, gap = 26
  const max = Math.max(1, ...stats.map((s) => s.bids))
  const bw = (w - pad * 2 - gap * (stats.length - 1)) / stats.length
  const ys = (v: number) => h - pad - (v / max) * (h - pad * 2)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height="120">
      {stats.map((d, i) => {
        const x = pad + i * (bw + gap)
        return (
          <g key={d.month}>
            <rect x={x} y={ys(d.bids)} width={bw} height={h - pad - ys(d.bids)} rx="4" fill="var(--primary)" opacity="0.9" />
            <rect x={x + bw + 4} y={ys(d.wins)} width={Math.max(4, bw - 8)} height={h - pad - ys(d.wins)} rx="3" fill="var(--green)" opacity="0.85" />
            <text x={x + bw / 2} y={h - pad + 16} fontSize="10" fill="var(--text-3)" textAnchor="middle">{d.month.slice(5)}月</text>
            <text x={x + 2} y={ys(d.bids) - 4} fontSize="9" fill="var(--primary)" fontWeight="600">{d.bids}</text>
          </g>
        )
      })}
    </svg>
  )
}

export default function Home() {
  const [data, setData] = useState<HomeData | null>(null)
  // 原 JSX 亦未接入搜索框：q 恒为空串，仅保留过滤语义，故不取 setter
  const [q] = useState('')
  const navigate = useNavigate()

  useEffect(() => {
    api.getHome()
      .then((d) => setData(d as unknown as HomeData))
      .catch((e) => console.error(e))
  }, [])

  if (!data) return <LoadingBlock />

  const { kpis, projects, risks, suggestions, stats, recent } = data
  const filtered = projects.filter((p) => (p.name + p.tenderer + p.stage + p.owner).includes(q))

  return (
    <>
      <StatGrid cols={6}>
        <div className="kpi primary"><span className="k-label">进行中项目</span><div className="k-value">{kpis.active_count}</div><div className="k-sub">实时统计</div><div className="k-ic" style={{ background: 'var(--ic-blue)' }}>📁</div></div>
        <div className="kpi warn"><span className="k-label">7天内截止</span><div className="k-value">{kpis.due_7d}</div><div className="k-sub">需优先处理</div><div className="k-ic" style={{ background: 'var(--ic-amber)' }}>⏰</div></div>
        <div className="kpi"><span className="k-label">待处理任务</span><div className="k-value">{kpis.tasks_open}</div><div className="k-sub">涉及 {kpis.active_count} 个项目</div><div className="k-ic" style={{ background: 'var(--ic-neutral)' }}>✅</div></div>
        <div className="kpi warn"><span className="k-label">风险项目</span><div className="k-value">{kpis.risk_count}</div><div className="k-sub">需关注</div><div className="k-ic" style={{ background: 'var(--ic-red)' }}>⚠️</div></div>
        <div className="kpi"><span className="k-label">本月投标</span><div className="k-value">{kpis.month_bids}</div><div className="k-sub">开标 6 个</div><div className="k-ic" style={{ background: 'var(--ic-neutral)' }}>🎯</div></div>
        <div className="kpi up"><span className="k-label">中标金额</span><div className="k-value">¥ {kpis.won_amount}万</div><div className="k-sub">中标率 {kpis.win_rate}%</div><div className="k-ic" style={{ background: 'var(--ic-red)' }}>🏆</div></div>
      </StatGrid>

      <div className="grid-2-1" style={{ marginBottom: 14 }}>
        <div className="panel">
          <div className="panel-h"><span className="t">项目作战列表</span><span className="more">查看全部 →</span></div>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead><tr><th>项目名称</th><th>招标单位</th><th>投标截止</th><th>当前阶段</th><th>完成度</th><th>预计得分</th><th>风险</th><th>负责人</th></tr></thead>
              <tbody>
                {filtered.map((p) => (
                  <tr className="hover-row" key={p.id}>
                    <td><span className="proj-name" onClick={() => navigate(`/project/${p.id}`)}>{p.name}</span></td>
                    <td>{p.tenderer}</td>
                    <td>{p.deadline}</td>
                    <td><span className={`tag ${stageTag[p.stage] || 'gray'}`}>{p.stage}</span></td>
                    <td style={{ minWidth: 110 }}><div className="progress-line"><div className="bar" style={{ flex: 1 }}><i style={{ width: `${p.completion}%` }} /></div><span className="pct">{p.completion}%</span></div></td>
                    <td>{p.score || '—'}</td>
                    <td><span className={`tag ${riskTag[p.risk] || 'gray'}`}>{p.risk}</span></td>
                    <td>{p.owner}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">投标风险雷达</span><span className="more">全部风险 →</span></div>
          <div className="panel-b">
            {risks.map((r, i) => (
              <div className="risk-item" key={i}>
                <div className="r-ic" style={{ background: r.level === '高' ? 'var(--ic-red)' : 'var(--ic-amber)' }}>{r.level === '高' ? '🔥' : '⚠️'}</div>
                <div className="r-txt"><div className="r-t">{r.name}</div><div className="r-s">{r.desc}</div></div>
                <div className="r-days">剩 {r.days} 天</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid-3">
        <div className="panel">
          <div className="panel-h"><span className="t">✦ AI 今日作战建议</span></div>
          <div className="panel-b">
            {suggestions.map((s, i) => (
              <div className={`ai-card ${s.level}`} key={i}>
                <div className="ai-h"><span className="spark">✦</span>{s.title}</div>
                <div className="ai-b">{s.desc}</div>
                <div className="ai-btn-inline">{s.action} →</div>
              </div>
            ))}
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">数据分析</span><span className="more">本月 →</span></div>
          <div className="panel-b">
            <div className="legend"><span><i style={{ background: 'var(--primary)' }} />投标数量</span><span><i style={{ background: 'var(--green)' }} />中标数量</span></div>
            <MiniChart stats={stats} />
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">最近使用</span></div>
          <div className="panel-b">
            {recent.map((r, i) => (
              <div className="mini-stat" key={i}><span>{r.icon} {r.name}</span><span className="ms-v">{r.time}</span></div>
            ))}
          </div>
        </div>
      </div>
    </>
  )
}
