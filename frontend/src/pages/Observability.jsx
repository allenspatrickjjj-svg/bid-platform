import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify } from '../components.jsx'
import { api } from '../api.js'

const TENANT = 1

const MODE_TONE = { real: 'green', simulated: 'gray', ai: 'green', simulated_fallback: 'amber' }
const MODE_LABEL = { real: '真实 AI', simulated: '模拟', ai: '真实 AI', simulated_fallback: '降级模拟' }

const EMPTY_FILTER = { agent: '', provider: '', model: '', execution_mode: '', success: '' }

// Phase 11.2：时间窗口预设（分钟 → 分桶分钟）
const WINDOWS = [
  { label: '近 1 小时', window_minutes: 60, bucket_minutes: 5 },
  { label: '近 6 小时', window_minutes: 360, bucket_minutes: 15 },
  { label: '近 24 小时', window_minutes: 1440, bucket_minutes: 60 },
  { label: '近 7 天', window_minutes: 10080, bucket_minutes: 360 },
]
const SERIES_METRICS = [
  ['calls', '调用量'], ['failures', '失败数'],
  ['cost', '成本'], ['avg_latency_ms', '平均延迟'],
]

/** 时间序列柱图（与 AnalyticsCenter 同风格，纯 SVG，无外部图表库）。 */
function MetricsChart({ series, metric }) {
  if (!series || series.length === 0) {
    return <div className="empty" style={{ padding: 12 }}>暂无数据</div>
  }
  const w = 720, h = 190, pad = 30, gap = 2
  const values = series.map((s) => Number(s[metric] || 0))
  const max = Math.max(1, ...values)
  const bw = (w - pad * 2 - gap * (series.length - 1)) / series.length
  const ys = (v) => h - pad - (v / max) * (h - pad * 2)
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height="190">
      {[0, 1, 2, 3].map((i) => {
        const y = h - pad - (i / 3) * (h - pad * 2)
        return <line key={i} x1={pad} y1={y} x2={w - pad} y2={y} stroke="var(--ic-neutral)" strokeWidth="1" />
      })}
      {series.map((d, i) => {
        const v = Number(d[metric] || 0)
        const x = pad + i * (bw + gap)
        const barH = Math.max(v > 0 ? 2 : 0, h - pad - ys(v))
        const label = (d.bucket_start || '').slice(11)
        return (
          <g key={d.bucket_start}>
            <rect x={x} y={h - pad - barH} width={bw} height={barH} rx="2"
              fill={d.failures > 0 ? 'var(--ic-red)' : 'var(--primary)'} opacity="0.9" />
            <title>{`${d.bucket_start} · ${SERIES_METRICS.find(([k]) => k === metric)?.[1] || metric} ${v}`}</title>
            {i % Math.ceil(series.length / 8) === 0 && (
              <text x={x + bw / 2} y={h - pad + 16} fontSize="10" fill="var(--text-3)" textAnchor="middle">{label}</text>
            )}
          </g>
        )
      })}
    </svg>
  )
}

export default function Observability() {
  const [tab, setTab] = useState('traces') // traces | audits
  const [filter, setFilter] = useState(EMPTY_FILTER)
  const [traces, setTraces] = useState(null)
  const [summary, setSummary] = useState(null)
  const [audits, setAudits] = useState(null)
  const [metrics, setMetrics] = useState(null)
  const [alerts, setAlerts] = useState(null)
  const [windowIdx, setWindowIdx] = useState(2) // 默认近 24 小时
  const [metric, setMetric] = useState('calls')
  const [reloadKey, setReload] = useState(0)
  const [selected, setSelected] = useState(null)

  const reload = useCallback(() => setReload((k) => k + 1), [])
  const setF = (k, v) => setFilter((f) => ({ ...f, [k]: v }))

  // 生效过滤（去掉空值）
  const activeFilter = Object.fromEntries(
    Object.entries(filter).filter(([, v]) => v !== '')
  )

  useEffect(() => {
    let alive = true
    api.listTraces(TENANT, activeFilter)
      .then((d) => alive && setTraces(d))
      .catch((e) => { notify(e.message, 'err'); alive && setTraces([]) })
    api.traceSummary(TENANT, activeFilter)
      .then((d) => alive && setSummary(d))
      .catch((e) => { notify(e.message, 'err'); alive && setSummary(null) })
    return () => { alive = false }
  }, [reloadKey, JSON.stringify(activeFilter)])

  // Phase 11.2：时间窗口指标（与 trace 过滤复用同一过滤条件）
  useEffect(() => {
    let alive = true
    const cfg = WINDOWS[windowIdx]
    api.aiMetrics(TENANT, { ...activeFilter, ...cfg })
      .then((d) => alive && setMetrics(d))
      .catch((e) => { notify(e.message, 'err'); alive && setMetrics(null) })
    return () => { alive = false }
  }, [reloadKey, windowIdx, JSON.stringify(activeFilter)])

  // Phase 11.3：窗口告警（与指标同窗口、同过滤条件）
  useEffect(() => {
    let alive = true
    api.aiAlerts(TENANT, { ...activeFilter, window_minutes: WINDOWS[windowIdx].window_minutes })
      .then((d) => alive && setAlerts(d))
      .catch((e) => { notify(e.message, 'err'); alive && setAlerts(null) })
    return () => { alive = false }
  }, [reloadKey, windowIdx, JSON.stringify(activeFilter)])

  useEffect(() => {
    if (tab !== 'audits') return
    let alive = true
    api.listAudits(TENANT)
      .then((d) => alive && setAudits(d))
      .catch((e) => { notify(e.message, 'err'); alive && setAudits([]) })
    return () => { alive = false }
  }, [tab, reloadKey])

  if (!traces) return <div className="empty">加载中…</div>

  const s = summary || {}
  const m = metrics || {}
  const mt = m.totals || {}
  const al = alerts || {}
  const HEALTH_TAG = { ok: ['green', '正常'], warning: ['amber', '警告'], critical: ['red', '严重'] }
  const healthTag = HEALTH_TAG[al.health] || ['gray', '—']

  return (
    <>
      <PageTitle
        title="📡 可观测性（AI Trace / 成本 / 审计）"
        sub="AI 调用的 request_id / trace_id / provider / model / 延迟 / token / 成本 / 成功失败全维度追踪与聚合；输出仅含非敏感字段，不含 API Key 与原始 Prompt"
      />

      <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(5,1fr)' }}>
        <StatCard label="调用总数" value={s.total_traces ?? '—'} icon="📡" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="Token 消耗" value={s.total_tokens ?? '—'} icon="🔤" bg="var(--ic-purple)" tone="primary" />
        <StatCard label="成本（元）" value={s.total_cost ?? '—'} icon="💰" bg="var(--ic-amber)" tone="warn" />
        <StatCard label="成功 / 失败" value={`${s.success_count ?? 0} / ${s.failure_count ?? 0}`} icon="✅" bg="var(--ic-green)" tone="down" />
        <StatCard label="平均延迟" value={s.avg_latency_ms != null ? `${s.avg_latency_ms}ms` : '—'} icon="⏱" bg="var(--ic-red)" tone="up" />
      </div>

      <Panel title="过滤器">
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <input className="input" placeholder="Agent（如 bid_doc_parse）" style={{ width: 190 }}
            value={filter.agent} onChange={(e) => setF('agent', e.target.value)} />
          <input className="input" placeholder="Provider（如 starsea）" style={{ width: 170 }}
            value={filter.provider} onChange={(e) => setF('provider', e.target.value)} />
          <input className="input" placeholder="Model（如 deepseek-v4-flash）" style={{ width: 200 }}
            value={filter.model} onChange={(e) => setF('model', e.target.value)} />
          <select className="input" style={{ width: 150 }} value={filter.execution_mode}
            onChange={(e) => setF('execution_mode', e.target.value)}>
            <option value="">全部模式</option>
            <option value="real">真实 AI</option>
            <option value="simulated">模拟</option>
          </select>
          <select className="input" style={{ width: 130 }} value={filter.success}
            onChange={(e) => setF('success', e.target.value)}>
            <option value="">成功+失败</option>
            <option value="true">仅成功</option>
            <option value="false">仅失败</option>
          </select>
          <button className="btn ghost" style={{ padding: '6px 14px' }}
            onClick={() => { setFilter(EMPTY_FILTER); reload() }}>重置</button>
        </div>
      </Panel>

      {summary && (s.by_provider || s.by_model) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3,1fr)', gap: 14 }}>
          {[['by_provider', '按 Provider'], ['by_model', '按 Model'], ['by_execution_mode', '按执行模式']].map(([key, label]) => {
            const g = s[key] || {}
            return (
              <Panel key={key} title={label}>
                {Object.keys(g).length === 0 && <div className="empty" style={{ padding: 12 }}>暂无数据</div>}
                {Object.entries(g).map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', padding: '5px 0', borderBottom: '1px solid var(--border)' }}>
                    <span style={{ fontSize: 12.5 }}>{k}</span>
                    <span style={{ color: 'var(--text-2)', fontSize: 12 }}>
                      {v.count} 次 · {v.tokens} tok · ¥{v.cost}
                    </span>
                  </div>
                ))}
              </Panel>
            )
          })}
        </div>
      )}

      <Panel
        title={`指标时间序列（${WINDOWS[windowIdx].label}）`}
        extra={
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            {WINDOWS.map((cfg, i) => (
              <button key={cfg.window_minutes} className={`nav-item ${windowIdx === i ? 'active' : ''}`}
                style={{ padding: '4px 10px' }} onClick={() => setWindowIdx(i)}>{cfg.label}</button>
            ))}
            <select className="input" style={{ width: 130 }} value={metric}
              onChange={(e) => setMetric(e.target.value)}>
              {SERIES_METRICS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
        }
      >
        {mt.calls != null && (
          <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(4,1fr)', marginBottom: 10 }}>
            <StatCard label="窗口调用量" value={mt.calls ?? '—'} icon="📡" bg="var(--ic-blue)" tone="primary" />
            <StatCard label="错误率" value={`${((mt.error_rate ?? 0) * 100).toFixed(1)}%`} icon="⚠️" bg="var(--ic-red)" tone="up" />
            <StatCard label="P95 延迟" value={`${mt.p95_latency_ms ?? '—'}ms`} icon="⏱" bg="var(--ic-amber)" tone="warn" />
            <StatCard label="窗口成本（元）" value={mt.cost ?? '—'} icon="💰" bg="var(--ic-green)" tone="down" />
          </div>
        )}
        {metrics ? <MetricsChart series={m.series || []} metric={metric} /> : <div className="empty" style={{ padding: 12 }}>加载中…</div>}
        {m.data_quality?.truncated && (
          <div style={{ fontSize: 12, color: 'var(--warn, #d97706)', marginTop: 6 }}>
            ⚠️ 样本超过上限 {m.data_quality.max_samples}，统计已截断（按最新样本）
          </div>
        )}
        {!!m.data_quality?.excluded_without_timestamp && (
          <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 4 }}>
            另有 {m.data_quality.excluded_without_timestamp} 条无时间戳记录未计入窗口统计
          </div>
        )}
      </Panel>

      <Panel
        title="告警"
        extra={alerts ? <Tag tone={healthTag[0]}>{healthTag[1]}</Tag> : null}
      >
        {!alerts && <div className="empty" style={{ padding: 12 }}>加载中…</div>}
        {alerts && (
          <>
            {al.suppressed_small_sample && (
              <div style={{ fontSize: 12, color: 'var(--text-3)', marginBottom: 6 }}>
                样本不足（{al.sample?.calls ?? 0} / {al.sample?.min_calls ?? 0} 次），
                已抑制告警以避免噪声
              </div>
            )}
            {al.alert_count === 0 && !al.suppressed_small_sample && (
              <div className="empty" style={{ padding: 12 }}>窗口内指标正常，无告警</div>
            )}
            {(al.alerts || []).map((a) => (
              <div key={a.rule} style={{
                display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                padding: '7px 0', borderBottom: '1px solid var(--border)',
              }}>
                <span style={{ fontSize: 12.5 }}>
                  <Tag tone={a.severity === 'critical' ? 'red' : 'amber'}>{a.severity}</Tag>
                  {' '}{a.message}
                </span>
                <span style={{ color: 'var(--text-2)', fontSize: 12 }}>
                  阈值 {a.rule === 'error_rate' ? `${(a.threshold * 100).toFixed(1)}%` : a.threshold}
                </span>
              </div>
            ))}
          </>
        )}
      </Panel>

      <Panel
        title="AI 调用追踪"
        extra={
          <div style={{ display: 'flex', gap: 6 }}>
            {[['traces', 'Trace'], ['audits', '审计日志']].map(([k, l]) => (
              <button key={k} className={`nav-item ${tab === k ? 'active' : ''}`}
                style={{ padding: '4px 12px', width: 'auto' }} onClick={() => setTab(k)}>{l}</button>
            ))}
          </div>
        }
      >
        {tab === 'traces' ? (
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>#</th><th>Trace ID</th><th>Agent</th><th>Provider / Model</th><th>模式</th>
                  <th>延迟</th><th>Token</th><th>成本</th><th>状态</th><th>时间</th>
                </tr>
              </thead>
              <tbody>
                {traces.length === 0 && (
                  <tr><td colSpan={10} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无调用记录</td></tr>
                )}
                {traces.map((t) => (
                  <tr key={t.id} style={{ cursor: 'pointer' }} onClick={() => setSelected(selected?.id === t.id ? null : t)}>
                    <td>{t.id}</td>
                    <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{t.trace_id || '—'}</td>
                    <td>{t.agent || '—'}</td>
                    <td style={{ fontSize: 12.5 }}>
                      {t.provider || '—'} <span style={{ color: 'var(--text-2)' }}>/</span> {t.model || '—'}
                    </td>
                    <td><Tag tone={MODE_TONE[t.execution_mode] || 'gray'}>{MODE_LABEL[t.execution_mode] || t.execution_mode || '—'}</Tag></td>
                    <td>{t.latency_ms != null ? `${t.latency_ms}ms` : '—'}</td>
                    <td>{t.token_usage ?? 0}</td>
                    <td>¥{t.cost ?? 0}</td>
                    <td><Tag tone={t.failure ? 'red' : 'green'}>{t.failure ? '失败' : '成功'}</Tag></td>
                    <td style={{ color: 'var(--text-2)', fontSize: 12 }}>{t.created_at || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead><tr><th>#</th><th>实体类型</th><th>实体 ID</th><th>动作</th><th>详情</th><th>时间</th></tr></thead>
              <tbody>
                {!audits && <tr><td colSpan={6} style={{ textAlign: 'center', padding: 28 }}>加载中…</td></tr>}
                {audits && audits.length === 0 && (
                  <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无审计记录</td></tr>
                )}
                {(audits || []).map((a) => (
                  <tr key={a.id}>
                    <td>{a.id}</td>
                    <td><Tag tone="blue">{a.entity_type}</Tag></td>
                    <td>{a.entity_id ?? '—'}</td>
                    <td><Tag tone={a.action === 'accept' ? 'green' : a.action === 'reject' ? 'red' : 'gray'}>{a.action}</Tag></td>
                    <td style={{ color: 'var(--text-2)', maxWidth: 320 }}>{a.detail || '—'}</td>
                    <td style={{ color: 'var(--text-2)', fontSize: 12 }}>{a.created_at || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {selected && (
        <Panel title={`Trace 详情（#${selected.id}）`}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2,1fr)', gap: 10, fontSize: 13 }}>
            {[
              ['request_id', selected.request_id],
              ['trace_id', selected.trace_id],
              ['agent', selected.agent],
              ['capability', selected.capability],
              ['provider', selected.provider],
              ['model', selected.model],
              ['execution_mode', selected.execution_mode],
              ['latency_ms', selected.latency_ms],
              ['token_usage', selected.token_usage],
              ['cost', selected.cost],
              ['created_at', selected.created_at],
            ].map(([k, v]) => (
              <div key={k} style={{ display: 'flex', gap: 8 }}>
                <span style={{ color: 'var(--text-2)', minWidth: 130 }}>{k}</span>
                <span style={{ fontFamily: 'monospace' }}>{String(v ?? '—')}</span>
              </div>
            ))}
          </div>
          {selected.failure && (
            <div style={{ marginTop: 10, color: 'var(--red, #f87171)', fontSize: 12.5 }}>
              失败信息：{selected.failure}
            </div>
          )}
          {selected.result_summary && (
            <div style={{ marginTop: 10, color: 'var(--text-2)', fontSize: 12.5 }}>
              结果摘要：{selected.result_summary}
            </div>
          )}
          <div style={{ marginTop: 10, fontSize: 11.5, color: 'var(--text-2)' }}>
            说明：此处仅展示调用元数据与非敏感结果摘要，系统不存储也不展示 API Key / Authorization / 原始 Prompt。
          </div>
        </Panel>
      )}
    </>
  )
}
