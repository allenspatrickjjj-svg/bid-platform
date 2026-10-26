import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { ICON_BG } from '../theme'
import { api, type DecisionVetoReport } from '../api'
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
  const [vetoReport, setVetoReport] = useState<DecisionVetoReport | null>(null)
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
    // Phase 54 / D-03：审计 tab 同时拉取 AI 决策分歧率（只读聚合，失败不阻塞审计表）
    api.getDecisionVetoReport(null, tenantId)
      .then((d) => { if (alive) setVetoReport(d as unknown as DecisionVetoReport) })
      .catch(() => { if (alive) setVetoReport(null) })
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
        <div className="obv-flex1">
          <input className="input obv-w2" placeholder="Agent（如 bid_doc_parse）"
            value={filter.agent} onChange={(e) => setF('agent', e.target.value)} />
          <input className="input obv-w3" placeholder="Provider（如 starsea）"
            value={filter.provider} onChange={(e) => setF('provider', e.target.value)} />
          <input className="input obv-w4" placeholder="Model（如 deepseek-v4-flash）"
            value={filter.model} onChange={(e) => setF('model', e.target.value)} />
          <select className="input obv-w5"  value={filter.execution_mode}
            onChange={(e) => setF('execution_mode', e.target.value)}>
            <option value="">全部模式</option>
            <option value="real">真实 AI</option>
            <option value="simulated">模拟</option>
          </select>
          <select className="input obv-w6"  value={filter.success}
            onChange={(e) => setF('success', e.target.value)}>
            <option value="">成功+失败</option>
            <option value="true">仅成功</option>
            <option value="false">仅失败</option>
          </select>
          <button className="btn ghost obv-pad7"
            onClick={() => { resetFilter(); reload() }}>重置</button>
        </div>
      </Panel>

      {summary && (s.by_provider || s.by_model) && (
        <div className="obv-grid8">
          {([['by_provider', '按 Provider'], ['by_model', '按 Model'], ['by_execution_mode', '按执行模式']] as ['by_provider' | 'by_model' | 'by_execution_mode', string][]).map(([key, label]) => {
            const g: Record<string, GroupStat> = s[key] || {}
            return (
              <Panel key={key} title={label}>
                {Object.keys(g).length === 0 && <EmptyBlock compact />}
                {Object.entries(g).map(([k, v]) => (
                  <div key={k} className="obv-flex9">
                    <span className="obv-txt10">{k}</span>
                    <span className="obv-txt11">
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
          <div className="obv-flex12">
            {WINDOWS.map((cfg, i) => (
              <button key={cfg.window_minutes} className={`nav-item ${windowIdx === i ? 'active' : ''} obv-pad13`}
                 onClick={() => setWindowIdx(i)}>{cfg.label}</button>
            ))}
            <select className="input obv-w6"  value={metric}
              onChange={(e) => setMetric(e.target.value)}>
              {SERIES_METRICS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
        }
      >
        {mt.calls != null && (
          <div className="obv-mb14"><StatGrid cols={4}>
            <StatCard label="窗口调用量" value={mt.calls ?? '—'} icon="📡" bg={ICON_BG.blue} tone="primary" />
            <StatCard label="错误率" value={`${((mt.error_rate ?? 0) * 100).toFixed(1)}%`} icon="⚠️" bg={ICON_BG.red} tone="up" />
            <StatCard label="P95 延迟" value={`${mt.p95_latency_ms ?? '—'}ms`} icon="⏱" bg={ICON_BG.amber} tone="warn" />
            <StatCard label="窗口成本（元）" value={mt.cost ?? '—'} icon="💰" bg={ICON_BG.green} tone="down" />
          </StatGrid></div>
        )}
        {metrics ? <MetricsChart series={m.series || []} metric={metric} /> : <LoadingBlock compact />}
        {m.data_quality?.truncated && (
          <div className="obv-mt15">
            ⚠️ 样本超过上限 {m.data_quality.max_samples}，统计已截断（按最新样本）
          </div>
        )}
        {!!m.data_quality?.excluded_without_timestamp && (
          <div className="obv-mt16">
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
              <div className="obv-mb17">
                样本不足（{al.sample?.calls ?? 0} / {al.sample?.min_calls ?? 0} 次），
                已抑制告警以避免噪声
              </div>
            )}
            {al.alert_count === 0 && !al.suppressed_small_sample && (
              <EmptyBlock compact>窗口内指标正常，无告警</EmptyBlock>
            )}
            {(al.alerts || []).map((a) => (
              <div key={a.rule} className="obv-flex18">
                <span className="obv-txt10">
                  <Tag tone={a.severity === 'critical' ? 'red' : 'amber'}>{a.severity}</Tag>
                  {' '}{a.message}
                </span>
                <span className="obv-txt11">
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
          <div className="obv-flex19">
            {([['traces', 'Trace'], ['audits', '审计日志']] as [string, string][]).map(([k, l]) => (
              <button key={k} className={`nav-item ${tab === k ? 'active' : ''} obv-pad20`}
                 onClick={() => setTab(k)}>{l}</button>
            ))}
          </div>
        }
      >
        {tab === 'traces' ? (
          <div className="obv-ox21">
            <table>
              <thead>
                <tr>
                  <th>#</th><th>Trace ID</th><th>Agent</th><th>Provider / Model</th><th>模式</th>
                  <th>延迟</th><th>Token</th><th>成本</th><th>状态</th><th>时间</th>
                </tr>
              </thead>
              <tbody>
                {traces.length === 0 && (
                  <tr><td colSpan={10} className="obv-tc22">暂无调用记录</td></tr>
                )}
                {traces.map((t) => (
                  <tr key={t.id} className="obv-cur23" onClick={() => setSelected(selected?.id === t.id ? null : t)}>
                    <td>{t.id}</td>
                    <td className="obv-mono24">{t.trace_id || '—'}</td>
                    <td>{t.agent || '—'}</td>
                    <td className="obv-txt10">
                      {t.provider || '—'} <span className="obv-txt25">/</span> {t.model || '—'}
                    </td>
                    <td><Tag tone={MODE_TONE[t.execution_mode || ''] || 'gray'}>{MODE_LABEL[t.execution_mode || ''] || t.execution_mode || '—'}</Tag></td>
                    <td>{t.latency_ms != null ? `${t.latency_ms}ms` : '—'}</td>
                    <td>{t.token_usage ?? 0}</td>
                    <td>¥{t.cost ?? 0}</td>
                    <td><Tag tone={t.failure ? 'red' : 'green'}>{t.failure ? '失败' : '成功'}</Tag></td>
                    <td className="obv-txt11">{t.created_at || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="obv-ox21">
            <div className="obv-veto">
              <div className="obv-veto-h">
                AI 投标建议 vs 人工决策 · 分歧率（D-03，只读审计聚合）
              </div>
              {!vetoReport ? (
                <div className="obv-tc22">分歧率加载中…</div>
              ) : (
                <>
                  <div className="obv-veto-stats">
                    <span className="obv-veto-chip">AI 建议 <b>{vetoReport.suggestions}</b></span>
                    <span className="obv-veto-chip">引用建议的人工决策 <b>{vetoReport.referenced_decisions}</b></span>
                    <span className="obv-veto-chip">人工否决 <b>{vetoReport.vetoes}</b></span>
                    <span className="obv-veto-chip">
                      分歧率 <b>{vetoReport.veto_rate == null ? '—（无引用决策）' : `${(vetoReport.veto_rate * 100).toFixed(1)}%`}</b>
                    </span>
                  </div>
                  {vetoReport.veto_events.length > 0 && (
                    <table className="obv-veto-table">
                      <thead>
                        <tr><th>项目</th><th>AI 建议</th><th>人工最终决策</th><th>时间</th></tr>
                      </thead>
                      <tbody>
                        {vetoReport.veto_events.map((ev) => (
                          <tr key={ev.audit_id}>
                            <td>{ev.project_id ?? '—'}</td>
                            <td><Tag tone="blue">{ev.ai_suggestion || '—'}</Tag></td>
                            <td><Tag tone="red">{ev.human_decision || '—'}</Tag></td>
                            <td className="obv-txt11">{ev.created_at || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                  <p className="obv-veto-note">
                    分歧率 = 人工否决数 / 引用了 AI 建议的人工决策数；未引用建议的独立人工决策不计入分母。
                    AI 建议始终为参考，最终投标与否以人工决策为准。
                  </p>
                </>
              )}
            </div>
            <table>
              <thead><tr><th>#</th><th>实体类型</th><th>实体 ID</th><th>动作</th><th>详情</th><th>时间</th></tr></thead>
              <tbody>
                {!audits && <tr><td colSpan={6} className="obv-tc26">加载中…</td></tr>}
                {audits && audits.length === 0 && (
                  <tr><td colSpan={6} className="obv-tc22">暂无审计记录</td></tr>
                )}
                {(audits || []).map((a) => (
                  <tr key={a.id}>
                    <td>{a.id}</td>
                    <td><Tag tone="blue">{a.entity_type}</Tag></td>
                    <td>{a.entity_id ?? '—'}</td>
                    <td><Tag tone={a.action === 'accept' ? 'green' : a.action === 'reject' ? 'red' : 'gray'}>{a.action}</Tag></td>
                    <td className="obv-mw27">{a.detail || '—'}</td>
                    <td className="obv-txt11">{a.created_at || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {selected && (
        <Panel title={`Trace 详情（#${selected.id}）`}>
          <div className="obv-grid28">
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
              <div key={k} className="obv-flex29">
                <span className="obv-txt30">{k}</span>
                <span className="obv-mono31">{String(v ?? '—')}</span>
              </div>
            ))}
          </div>
          {selected.failure && (
            <div className="obv-mt32">
              失败信息：{selected.failure}
            </div>
          )}
          {selected.result_summary && (
            <div className="obv-mt33">
              结果摘要：{selected.result_summary}
            </div>
          )}
          <div className="obv-mt34">
            说明：此处仅展示调用元数据与非敏感结果摘要，系统不存储也不展示 API Key / Authorization / 原始 Prompt。
          </div>
        </Panel>
      )}
    </>
  )
}
