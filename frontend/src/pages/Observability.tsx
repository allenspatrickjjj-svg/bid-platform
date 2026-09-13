import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { ICON_BG } from '../theme'
import { api } from '../api'
import { useObservabilityStore, OBS_WINDOWS as WINDOWS, OBS_SERIES_METRICS as SERIES_METRICS, type ObsFilter } from '../store/observabilityStore'
import { useTenantStore } from '../store/tenantStore'

const MODE_TONE: Record<string, string> = { real: 'green', simulated: 'gray', ai: 'green', simulated_fallback: 'amber' }
const MODE_LABEL: Record<string, string> = { real: '真实 AI', simulated: '模拟', ai: '真实 AI', simulated_fallback: '降级模拟' }

interface MetricBucket {
  bucket_start?: string
  failures?: number
  [key: string]: unknown
}

interface MetricTotals {
  calls?: number
  failures?: number
  error_rate?: number
  tokens?: number
  cost?: number
  avg_latency_ms?: number
  p50_latency_ms?: number
  p95_latency_ms?: number
  max_latency_ms?: number
}

interface MetricsData {
  totals?: MetricTotals
  series?: MetricBucket[]
  data_quality?: {
    truncated?: boolean
    max_samples?: number
    excluded_without_timestamp?: number
  }
}

interface GroupStat {
  count: number
  tokens: number
  cost: number
}

interface TraceSummary {
  total_traces?: number
  total_tokens?: number
  total_cost?: number
  success_count?: number
  failure_count?: number
  avg_latency_ms?: number
  by_provider?: Record<string, GroupStat>
  by_model?: Record<string, GroupStat>
  by_execution_mode?: Record<string, GroupStat>
}

interface TraceRow {
  id: number
  trace_id?: string
  request_id?: string
  agent?: string
  capability?: string
  provider?: string
  model?: string
  execution_mode?: string
  latency_ms?: number
  token_usage?: number
  cost?: number
  failure?: string | boolean
  result_summary?: string
  created_at?: string
}

interface AuditRow {
  id: number
  entity_type?: string
  entity_id?: string | number
  action?: string
  detail?: string
  created_at?: string
}

interface AlertItem {
  rule: string
  severity?: string
  message?: string
  threshold: number
}

interface AlertsView {
  health?: string
  alerts?: AlertItem[]
  alert_count?: number
  critical_count?: number
  suppressed_small_sample?: boolean
  sample?: { calls?: number; min_calls?: number }
}

interface MetricsChartProps {
  series?: MetricBucket[]
  metric: string
}

/** 时间序列柱图（与 AnalyticsCenter 同风格，纯 SVG，无外部图表库）。 */
function MetricsChart({ series, metric }: MetricsChartProps) {
  if (!series || series.length === 0) {
    return <EmptyBlock compact />
  }
  const w = 720, h = 190, pad = 30, gap = 2
  const values = series.map((s) => Number(s[metric] || 0))
  const max = Math.max(1, ...values)
  const bw = (w - pad * 2 - gap * (series.length - 1)) / series.length
  const ys = (v: number) => h - pad - (v / max) * (h - pad * 2)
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
          <g key={d.bucket_start ?? i}>
            <rect x={x} y={h - pad - barH} width={bw} height={barH} rx="2"
              fill={(d.failures ?? 0) > 0 ? 'var(--ic-red)' : 'var(--primary)'} opacity="0.9" />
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
  const [traces, setTraces] = useState<TraceRow[] | null>(null)
  const [summary, setSummary] = useState<TraceSummary | null>(null)
  const [audits, setAudits] = useState<AuditRow[] | null>(null)
  const [metrics, setMetrics] = useState<MetricsData | null>(null)
  const [alerts, setAlerts] = useState<AlertsView | null>(null)
  const [reloadKey, setReload] = useState(0)
  const [selected, setSelected] = useState<TraceRow | null>(null)

  // Phase 13.2：过滤器 / 时间窗口 / 指标选择集中到 observabilityStore（Trace / 指标 / 告警三面板共享同一来源）
  const { filter, windowIdx, metric, setFilter, resetFilter, setWindowIdx, setMetric } = useObservabilityStore()
  const tenantId = useTenantStore((s) => s.currentTenantId)

  const reload = useCallback(() => setReload((k) => k + 1), [])
  const setF = (k: keyof ObsFilter, v: string) => setFilter(k, v)

  // 生效过滤（去掉空值）
  const activeFilter = Object.fromEntries(
    Object.entries(filter).filter(([, v]) => v !== '')
  )

  useEffect(() => {
    let alive = true
    api.listTraces(tenantId, activeFilter)
      .then((d) => { if (alive) setTraces(d as unknown as TraceRow[]) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setTraces([]) })
    api.traceSummary(tenantId, activeFilter)
      .then((d) => { if (alive) setSummary(d as unknown as TraceSummary) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setSummary(null) })
    return () => { alive = false }
  }, [reloadKey, JSON.stringify(activeFilter)])

  // Phase 11.2：时间窗口指标（与 trace 过滤复用同一过滤条件）
  useEffect(() => {
    let alive = true
    const cfg = WINDOWS[windowIdx]
    api.aiMetrics(tenantId, { ...activeFilter, ...cfg })
      .then((d) => { if (alive) setMetrics(d as unknown as MetricsData) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setMetrics(null) })
    return () => { alive = false }
  }, [reloadKey, windowIdx, JSON.stringify(activeFilter)])

  // Phase 11.3：窗口告警（与指标同窗口、同过滤条件）
  useEffect(() => {
    let alive = true
    api.aiAlerts(tenantId, { ...activeFilter, window_minutes: WINDOWS[windowIdx]?.window_minutes })
      .then((d) => { if (alive) setAlerts(d as unknown as AlertsView) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setAlerts(null) })
    return () => { alive = false }
  }, [reloadKey, windowIdx, JSON.stringify(activeFilter)])

  useEffect(() => {
    if (tab !== 'audits') return
    let alive = true
    api.listAudits(tenantId)
      .then((d) => { if (alive) setAudits(d as unknown as AuditRow[]) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setAudits([]) })
    return () => { alive = false }
  }, [tab, reloadKey])

  if (!traces) return <LoadingBlock />

  const s: TraceSummary = summary || {}
  const m: MetricsData = metrics || {}
  const mt: MetricTotals = m.totals || {}
  const al: AlertsView = alerts || {}
  const HEALTH_TAG: Record<string, [string, string]> = { ok: ['green', '正常'], warning: ['amber', '警告'], critical: ['red', '严重'] }
  const healthTag: [string, string] = HEALTH_TAG[al.health ?? ''] || ['gray', '—']

  return (
    <>
      <PageTitle
        title="📡 可观测性（AI Trace / 成本 / 审计）"
        sub="AI 调用的 request_id / trace_id / provider / model / 延迟 / token / 成本 / 成功失败全维度追踪与聚合；输出仅含非敏感字段，不含 API Key 与原始 Prompt"
      />

      <StatGrid cols={5}>
        <StatCard label="调用总数" value={s.total_traces ?? '—'} icon="📡" bg={ICON_BG.blue} tone="primary" />
        <StatCard label="Token 消耗" value={s.total_tokens ?? '—'} icon="🔤" bg={ICON_BG.purple} tone="primary" />
        <StatCard label="成本（元）" value={s.total_cost ?? '—'} icon="💰" bg={ICON_BG.amber} tone="warn" />
        <StatCard label="成功 / 失败" value={`${s.success_count ?? 0} / ${s.failure_count ?? 0}`} icon="✅" bg={ICON_BG.green} tone="down" />
        <StatCard label="平均延迟" value={s.avg_latency_ms != null ? `${s.avg_latency_ms}ms` : '—'} icon="⏱" bg={ICON_BG.red} tone="up" />
      </StatGrid>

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
            onClick={() => { resetFilter(); reload() }}>重置</button>
        </div>
      </Panel>

      {summary && (s.by_provider || s.by_model) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3,1fr)', gap: 14 }}>
          {([['by_provider', '按 Provider'], ['by_model', '按 Model'], ['by_execution_mode', '按执行模式']] as ['by_provider' | 'by_model' | 'by_execution_mode', string][]).map(([key, label]) => {
            const g: Record<string, GroupStat> = s[key] || {}
            return (
              <Panel key={key} title={label}>
                {Object.keys(g).length === 0 && <EmptyBlock compact />}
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
        title={`指标时间序列（${WINDOWS[windowIdx]?.label}）`}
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
          <StatGrid cols={4} style={{ marginBottom: 10 }}>
            <StatCard label="窗口调用量" value={mt.calls ?? '—'} icon="📡" bg={ICON_BG.blue} tone="primary" />
            <StatCard label="错误率" value={`${((mt.error_rate ?? 0) * 100).toFixed(1)}%`} icon="⚠️" bg={ICON_BG.red} tone="up" />
            <StatCard label="P95 延迟" value={`${mt.p95_latency_ms ?? '—'}ms`} icon="⏱" bg={ICON_BG.amber} tone="warn" />
            <StatCard label="窗口成本（元）" value={mt.cost ?? '—'} icon="💰" bg={ICON_BG.green} tone="down" />
          </StatGrid>
        )}
        {metrics ? <MetricsChart series={m.series || []} metric={metric} /> : <LoadingBlock compact />}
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
        {!alerts && <LoadingBlock compact />}
        {alerts && (
          <>
            {al.suppressed_small_sample && (
              <div style={{ fontSize: 12, color: 'var(--text-3)', marginBottom: 6 }}>
                样本不足（{al.sample?.calls ?? 0} / {al.sample?.min_calls ?? 0} 次），
                已抑制告警以避免噪声
              </div>
            )}
            {al.alert_count === 0 && !al.suppressed_small_sample && (
              <EmptyBlock compact>窗口内指标正常，无告警</EmptyBlock>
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
            {([['traces', 'Trace'], ['audits', '审计日志']] as [string, string][]).map(([k, l]) => (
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
                    <td><Tag tone={MODE_TONE[t.execution_mode || ''] || 'gray'}>{MODE_LABEL[t.execution_mode || ''] || t.execution_mode || '—'}</Tag></td>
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
            {([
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
            ] as [string, unknown][]).map(([k, v]) => (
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
