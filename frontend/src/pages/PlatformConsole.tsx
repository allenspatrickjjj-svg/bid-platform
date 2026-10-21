import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { api, type UnknownRecord } from '../api'

const ADAPTER_TONE: Record<string, string> = { openai_compat: 'blue', anthropic: 'purple', doubao: 'amber', relay: 'gray', custom: 'gray' }
const REF_PATTERN = /^(env|vault|file):/

interface ProviderInfo {
  provider_id: string
  display_name?: string
  adapter?: string
  base_url?: string
  capabilities?: string[]
  model_count?: number
  secret_ref?: string
  enabled?: boolean
  secret_configured?: boolean | null
}

interface ModelInfo {
  model_id: string
  provider_id?: string
  display_name?: string
  context_window?: number | string
  capabilities?: string[]
  input_cost?: number | string
  output_cost?: number | string
  tags?: string[]
  enabled?: boolean
}

interface RoutingCap {
  primary?: string
  degraded?: string
  fallback?: string[]
  execution_mode?: string
}

interface RoutingInfo {
  default_strategy?: string
  default_execution_mode?: string
  capabilities?: Record<string, RoutingCap>
}

interface PlatformSummary {
  providers_enabled?: number
  providers_total?: number
  models_enabled?: number
  models_total?: number
  unresolved_secret_providers: string[]
}

interface ConfigInfo {
  config_dir?: string
  files: { providers?: string; models?: string; routing?: string }
  env?: string
}

interface PlatformConfig {
  summary: PlatformSummary
  config: ConfigInfo
  providers?: ProviderInfo[]
  models?: ModelInfo[]
  routing?: RoutingInfo
  notes?: string[]
}

interface ProviderEdit {
  enabled?: boolean
  api_key_ref?: string
  base_url?: string
}

interface ModelEdit {
  enabled?: boolean
}

interface RoutingDraft {
  default_strategy: string
  default_execution_mode: string
}

// AI 网关分层拓扑（只读可视化；密钥解析只接环境变量引用，绝不展示明文）
function GatewayTopology() {
  const box = (x: number, label: string, sub: string, fill = '#16213e', stroke = '#3b82f6') => (
    <g>
      <rect x={x} y={54} width={96} height={44} rx={8} fill={fill} stroke={stroke} strokeWidth={1.5} />
      <text x={x + 48} y={76} textAnchor="middle" fontSize={12.5} fontWeight={600} fill="#dbe7ff">{label}</text>
      <text x={x + 48} y={92} textAnchor="middle" fontSize={9.5} fill="#7f93b8">{sub}</text>
    </g>
  )
  const arrow = (x1: number, x2: number) => (
    <line x1={x1} y1={76} x2={x2} y2={76} stroke="#5b7bbf" strokeWidth={1.6} markerEnd="url(#ah)" />
  )
  return (
    <svg viewBox="0 0 700 210" width="100%" role="img" aria-label="AI 网关拓扑">
      <defs>
        <marker id="ah" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" fill="#5b7bbf" />
        </marker>
        <marker id="af" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" fill="#a855f7" />
        </marker>
      </defs>

      {/* 主干：业务 → 智能体 → AI 网关 → 模型路由 → 注册表 → 模型+适配器运行时 */}
      {box(16, '业务层', 'Business')}
      {box(130, '智能体层', 'Agent')}
      {box(244, 'AI 网关', 'AI Gateway')}
      {box(358, '模型路由', 'Model Router')}
      {box(472, '注册表层', 'Provider/Model Registry')}
      {box(586, '运行时', 'Model + Adapter RT')}
      {arrow(112, 130)}
      {arrow(226, 244)}
      {arrow(340, 358)}
      {arrow(454, 472)}
      {arrow(568, 586)}

      {/* 侧边供给：配置加载器 → 注册表；密钥解析器(环境变量) → 运行时 */}
      <rect x={250} y={150} width={120} height={34} rx={8} fill="#0f2a22" stroke="#22c55e" strokeWidth={1.4} />
      <text x={310} y={171} textAnchor="middle" fontSize={11} fill="#a7f3d0">配置加载器 Config Loader</text>
      <line x1={310} y1={150} x2={520} y2={98} stroke="#a855f7" strokeWidth={1.5} markerEnd="url(#af)" />

      <rect x={470} y={150} width={140} height={34} rx={8} fill="#2a1840" stroke="#a855f7" strokeWidth={1.4} />
      <text x={540} y={171} textAnchor="middle" fontSize={11} fill="#e9d5ff">密钥解析器(env)</text>
      <line x1={540} y1={150} x2={634} y2={98} stroke="#a855f7" strokeWidth={1.5} markerEnd="url(#af)" />
    </svg>
  )
}

interface ProbeResult {
  ok: boolean
  message: string
  http_status?: number | null
  latency_ms?: number | null
  model_available?: boolean | null
  models_count?: number | null
  secret_source?: string
}

export default function PlatformConsole() {
  const [data, setData] = useState<PlatformConfig | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReload] = useState(0)

  // 编辑态（merge-by-id：只下发被改字段，未展示字段原样保留）
  const [providerEdits, setProviderEdits] = useState<Record<string, ProviderEdit>>({})
  const [modelEdits, setModelEdits] = useState<Record<string, ModelEdit>>({})
  const [routingDraft, setRoutingDraft] = useState<RoutingDraft>({ default_strategy: '', default_execution_mode: '' })
  const [saving, setSaving] = useState<string | null>(null)
  // 连通性探测：一次性密钥仅用于验证，绝不写入配置
  const [probeKey, setProbeKey] = useState<Record<string, string>>({})
  const [probeResult, setProbeResult] = useState<Record<string, ProbeResult>>({})
  const [probing, setProbing] = useState<string | null>(null)
  const [editErr, setEditErr] = useState('')

  useEffect(() => {
    let alive = true
    setError(null)
    api.aiPlatformConfig()
      .then((d) => { if (alive) setData(d as unknown as PlatformConfig) })
      .catch((e) => { notify((e as Error).message, 'err'); if (alive) setError((e as Error).message) })
    return () => { alive = false }
  }, [reloadKey])

  useEffect(() => {
    if (!data) return
    const pe: Record<string, ProviderEdit> = {}
    ;(data.providers || []).forEach((p) => {
      pe[p.provider_id] = { enabled: !!p.enabled, api_key_ref: p.secret_ref || '', base_url: p.base_url || '' }
    })
    setProviderEdits(pe)
    const me: Record<string, ModelEdit> = {}
    ;(data.models || []).forEach((m) => { me[m.model_id] = { enabled: !!m.enabled } })
    setModelEdits(me)
    setRoutingDraft({
      default_strategy: data.routing?.default_strategy || '',
      default_execution_mode: data.routing?.default_execution_mode || '',
    })
  }, [data])

  const setProvider = (id: string, patch: Partial<ProviderEdit>) =>
    setProviderEdits((s) => ({ ...s, [id]: { ...s[id], ...patch } }))
  const setModel = (id: string, patch: Partial<ModelEdit>) =>
    setModelEdits((s) => ({ ...s, [id]: { ...s[id], ...patch } }))

  async function probeProvider(p: ProviderInfo) {
    const e = providerEdits[p.provider_id] || {}
    setProbing(p.provider_id)
    try {
      const r = await api.aiPlatformProbe({
        provider_id: p.provider_id,
        base_url: e.base_url || undefined,
        api_key: probeKey[p.provider_id] || undefined,
      })
      setProbeResult((s) => ({ ...s, [p.provider_id]: r }))
    } catch (err) {
      setProbeResult((s) => ({
        ...s,
        [p.provider_id]: {
          ok: false,
          message: err instanceof Error ? err.message : '探测失败',
        },
      }))
    } finally {
      setProbing(null)
    }
  }

  const saveProviders = async () => {
    setSaving('providers'); setEditErr('')
    try {
      for (const [id, e] of Object.entries(providerEdits)) {
        const v = (e.api_key_ref || '').trim()
        if (v && !REF_PATTERN.test(v)) {
          setEditErr(`Provider ${id} 的密钥引用格式非法，须为 env:/vault:/file: 前缀`)
          setSaving(null); return
        }
      }
      const payload: UnknownRecord = {
        providers: Object.entries(providerEdits).map(([id, e]) => ({
          id, enabled: !!e.enabled, api_key_ref: (e.api_key_ref || '').trim(), base_url: e.base_url || '',
        })),
      }
      const resp = await api.aiPlatformUpdate('providers', payload)
      setData(resp as unknown as PlatformConfig); notify('Provider 配置已保存并热重载', 'ok')
    } catch (e) { notify((e as Error).message, 'err'); setEditErr((e as Error).message) }
    finally { setSaving(null) }
  }

  const saveModels = async () => {
    setSaving('models'); setEditErr('')
    try {
      const payload: UnknownRecord = {
        models: Object.entries(modelEdits).map(([id, e]) => ({ id, enabled: !!e.enabled })),
      }
      const resp = await api.aiPlatformUpdate('models', payload)
      setData(resp as unknown as PlatformConfig); notify('Model 配置已保存并热重载', 'ok')
    } catch (e) { notify((e as Error).message, 'err'); setEditErr((e as Error).message) }
    finally { setSaving(null) }
  }

  const saveRouting = async () => {
    setSaving('routing'); setEditErr('')
    try {
      const payload: UnknownRecord = {}
      if (routingDraft.default_strategy) payload.default_strategy = routingDraft.default_strategy
      if (routingDraft.default_execution_mode) payload.default_execution_mode = routingDraft.default_execution_mode
      const resp = await api.aiPlatformUpdate('routing', payload)
      setData(resp as unknown as PlatformConfig); notify('Routing 配置已保存并热重载', 'ok')
    } catch (e) { notify((e as Error).message, 'err'); setEditErr((e as Error).message) }
    finally { setSaving(null) }
  }

  if (error) {
    return (
      <>
        <PageTitle title="🧠 AI 平台配置台" sub="只读展示 AI 分层装配现状（Provider / Model / Routing）" />
        <Panel title="装配失败">
          <EmptyBlock compact>⚠️ {error}</EmptyBlock>
          <button className="btn ghost pc-mt8"  onClick={() => setReload((k) => k + 1)}>重试</button>
        </Panel>
      </>
    )
  }
  if (!data) return <LoadingBlock />

  const { summary, config, providers = [], models = [], routing = {}, notes = [] } = data

  return (
    <>
      <PageTitle
        title="🧠 AI 平台配置台"
        sub="Provider / Model / Routing 分层装配现状；密钥仅展示引用名与是否已配置；admin 可写回"
        extra={<button className="btn ghost" onClick={() => setReload((k) => k + 1)}>刷新</button>}
      />

      <StatGrid cols={4}>
        <StatCard label="Provider（启用/总数）"
          value={`${summary.providers_enabled} / ${summary.providers_total}`}
          icon="🔌" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="Model（启用/总数）"
          value={`${summary.models_enabled} / ${summary.models_total}`}
          icon="🧩" bg="var(--ic-purple)" tone="primary" />
        <StatCard label="密钥未就绪 Provider"
          value={summary.unresolved_secret_providers.length}
          icon="🔑" bg="var(--ic-red)" tone={summary.unresolved_secret_providers.length ? 'up' : 'down'} />
        <StatCard label="路由能力项" value={Object.keys(routing.capabilities || {}).length}
          icon="🧭" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      {summary.unresolved_secret_providers.length > 0 && (
        <Panel title="⚠️ 已启用但密钥未就绪">
          <div className="pc-sm">
            以下 Provider 已启用，但其 <code>api_key_ref</code> 指向的环境变量当前为空：
            {' '}{summary.unresolved_secret_providers.join('、')} —— 调用会失败或降级为模拟。
          </div>
        </Panel>
      )}

      <Panel title="AI 网关拓扑（Gateway Topology）">
        <GatewayTopology />
        <div className="pc-meta">
          请求流：业务 → 智能体 → AI 网关 → 模型路由 → Provider/Model 注册表 → 模型 + 适配器运行时；
          配置加载器装配注册表，密钥解析器只从环境变量读取引用，明文密钥永不入库。
        </div>
      </Panel>

      <Panel title="生效配置">
        <div className="mini-stat"><span>配置目录</span><span className="ms-v">{config.config_dir}</span></div>
        <div className="mini-stat"><span>providers 文件</span><span className="ms-v">{config.files.providers}</span></div>
        <div className="mini-stat"><span>models 文件</span><span className="ms-v">{config.files.models}</span></div>
        <div className="mini-stat"><span>routing 文件</span><span className="ms-v">{config.files.routing}</span></div>
        <div className="mini-stat"><span>运行环境</span><span className="ms-v">{config.env}</span></div>
      </Panel>

      {/* ── 写入收口：admin 可写回（merge-by-id，密钥永不入库） ── */}
      {editErr && (
        <Panel title="保存出错">
          <EmptyBlock compact>⚠️ {editErr}</EmptyBlock>
        </Panel>
      )}

      <Panel title={`Provider 配置写入（${providers.length}）`}>
        <div className="pc-scroll">
          <table>
            <thead>
              <tr><th>ID</th><th>名称</th><th>Base URL</th><th>密钥引用 (env:/vault:/file:)</th><th>启用</th><th>连通性测试</th></tr>
            </thead>
            <tbody>
              {providers.map((p) => {
                const e = providerEdits[p.provider_id] || {}
                return (
                  <tr key={p.provider_id}>
                    <td><code>{p.provider_id}</code></td>
                    <td>{p.display_name}</td>
                    <td>
                      <input className="inp pc-w240"
                        value={e.base_url || ''}
                        placeholder="https://..."
                        disabled={saving === 'providers'}
                        onChange={(ev) => setProvider(p.provider_id, { base_url: ev.target.value })} />
                    </td>
                    <td>
                      <input className="inp pc-w220"
                        value={e.api_key_ref || ''}
                        placeholder="env:VAR_NAME"
                        disabled={saving === 'providers'}
                        onChange={(ev) => setProvider(p.provider_id, { api_key_ref: ev.target.value })} />
                    </td>
                    <td>
                      <input type="checkbox" checked={!!e.enabled}
                        disabled={saving === 'providers'}
                        onChange={(ev) => setProvider(p.provider_id, { enabled: ev.target.checked })} />
                    </td>
                    <td>
                      <div className="pc-row">
                        <input className="inp pc-w220" type="password"
                          placeholder="临时密钥（仅测试，不保存）"
                          value={probeKey[p.provider_id] || ''}
                          onChange={(ev) => setProbeKey((s) => ({ ...s, [p.provider_id]: ev.target.value }))} />
                        <button className="btn ghost"
                          disabled={probing === p.provider_id}
                          onClick={() => probeProvider(p)}>
                          {probing === p.provider_id ? '测试中…' : '测试连接'}
                        </button>
                      </div>
                      {(() => {
                        const pr = probeResult[p.provider_id]
                        if (!pr) return null
                        return (
                          <div className={`pc-probe${pr.ok ? ' ok' : ' bad'}`}>
                            {pr.ok ? '✓ ' : '✕ '}
                            {pr.message}
                            {pr.latency_ms != null && (
                              <span className="pc-dim">（耗时 {pr.latency_ms} ms）</span>
                            )}
                          </div>
                        )
                      })()}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <button className="btn primary pc-mt8"
          disabled={saving === 'providers'}
          onClick={saveProviders}>
          {saving === 'providers' ? '保存中…' : '保存 Provider 配置'}
        </button>
      </Panel>

      <Panel title={`Model 配置写入（${models.length}）`}>
        <div className="pc-scroll">
          <table>
            <thead><tr><th>model_id</th><th>Provider</th><th>名称</th><th>启用</th></tr></thead>
            <tbody>
              {models.map((m) => {
                const e = modelEdits[m.model_id] || {}
                return (
                  <tr key={m.model_id}>
                    <td><code>{m.model_id}</code></td>
                    <td>{m.provider_id}</td>
                    <td>{m.display_name}</td>
                    <td>
                      <input type="checkbox" checked={!!e.enabled}
                        disabled={saving === 'models'}
                        onChange={(ev) => setModel(m.model_id, { enabled: ev.target.checked })} />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <button className="btn primary pc-mt8"
          disabled={saving === 'models'}
          onClick={saveModels}>
          {saving === 'models' ? '保存中…' : '保存 Model 配置'}
        </button>
      </Panel>

      <Panel title="Routing 配置写入">
        <div className="pc-row">
          <label className="pc-sm2">默认策略
            <select className="inp pc-ml6"
              value={routingDraft.default_strategy}
              disabled={saving === 'routing'}
              onChange={(ev) => setRoutingDraft((s) => ({ ...s, default_strategy: ev.target.value }))}>
              <option value="">（不变）</option>
              <option value="cost_aware">cost_aware</option>
              <option value="latency_first">latency_first</option>
              <option value="quality_first">quality_first</option>
              <option value="balanced">balanced</option>
            </select>
          </label>
          <label className="pc-sm3">默认执行模式
            <select className="inp pc-ml6"
              value={routingDraft.default_execution_mode}
              disabled={saving === 'routing'}
              onChange={(ev) => setRoutingDraft((s) => ({ ...s, default_execution_mode: ev.target.value }))}>
              <option value="">（不变）</option>
              <option value="internal_model">internal_model</option>
              <option value="external_ai">external_ai</option>
            </select>
          </label>
          <button className="btn primary"
            disabled={saving === 'routing'}
            onClick={saveRouting}>
            {saving === 'routing' ? '保存中…' : '保存 Routing 配置'}
          </button>
        </div>
      </Panel>

      <Panel title={`Provider（${providers.length}）`}>
        <table>
            <thead>
              <tr>
                <th>ID</th><th>名称</th><th>适配器</th><th>Base URL</th>
                <th>能力</th><th>模型数</th><th>密钥引用</th><th>状态</th>
              </tr>
            </thead>
            <tbody>
              {providers.map((p) => (
                <tr key={p.provider_id}>
                  <td><code>{p.provider_id}</code></td>
                  <td>{p.display_name}</td>
                  <td><Tag tone={ADAPTER_TONE[p.adapter || ''] || 'gray'}>{p.adapter}</Tag></td>
                  <td className="pc-clip">
                    {p.base_url || '—'}
                  </td>
                  <td className="pc-clip-sm">{(p.capabilities || []).join(', ') || '—'}</td>
                  <td>{p.model_count}</td>
                  <td><code className="pc-sm4">{p.secret_ref || '—'}</code></td>
                  <td>
                    {p.enabled ? <Tag tone="green">已启用</Tag> : <Tag tone="gray">停用</Tag>}
                    {' '}
                    {p.secret_configured === true && <Tag tone="blue">密钥就绪</Tag>}
                    {p.secret_configured === false && <Tag tone="red">密钥缺失</Tag>}
                    {p.secret_configured === null && <Tag tone="amber">密钥未知</Tag>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
      </Panel>

      <Panel title={`Model（${models.length}）`}>
        <table>
            <thead>
              <tr>
                <th>model_id</th><th>Provider</th><th>名称</th><th>上下文</th>
                <th>能力</th><th>单价（入/出 1K）</th><th>标签</th><th>状态</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model_id}>
                  <td><code>{m.model_id}</code></td>
                  <td>{m.provider_id}</td>
                  <td>{m.display_name}</td>
                  <td>{m.context_window ?? '—'}</td>
                  <td className="pc-clip-sm">{(m.capabilities || []).join(', ') || '—'}</td>
                  <td>{m.input_cost ?? '—'} / {m.output_cost ?? '—'}</td>
                  <td className="pc-sm5">{(m.tags || []).join(', ') || '—'}</td>
                  <td>{m.enabled ? <Tag tone="green">启用</Tag> : <Tag tone="gray">停用</Tag>}</td>
                </tr>
              ))}
            </tbody>
          </table>
      </Panel>

      <Panel title="Routing（能力 → 模型映射）">
        <div className="mini-stat"><span>默认策略</span><span className="ms-v">{routing.default_strategy || '—'}</span></div>
        <div className="mini-stat"><span>默认执行模式</span><span className="ms-v">{routing.default_execution_mode || '—'}</span></div>
        {Object.entries(routing.capabilities || {}).map(([cap, cfg]) => (
          <div key={cap} className="pc-row-sep">
            <div className="pc-row-between">
              <strong className="pc-sm6">{cap}</strong>
              <span className="pc-sub">
                主 {cfg.primary || '—'} · 降级 {cfg.degraded || '—'}
              </span>
            </div>
            <div className="pc-sub2">
              备选：{(cfg.fallback || []).join(' → ') || '—'}
              {cfg.execution_mode ? ` · 模式 ${cfg.execution_mode}` : ''}
            </div>
          </div>
        ))}
        {Object.keys(routing.capabilities || {}).length === 0 && (
          <EmptyBlock compact>暂无路由能力配置</EmptyBlock>
        )}
      </Panel>

      {notes.length > 0 && (
        <Panel title="说明">
          {notes.map((n) => (
            <div key={n} className="pc-row-pad">· {n}</div>
          ))}
        </Panel>
      )}
    </>
  )
}
