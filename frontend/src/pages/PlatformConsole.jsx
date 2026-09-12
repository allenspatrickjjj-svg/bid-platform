import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify } from '../components.jsx'
import { api } from '../api.js'

const ADAPTER_TONE = { openai_compat: 'blue', anthropic: 'purple', doubao: 'amber', relay: 'gray', custom: 'gray' }

export default function PlatformConsole() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [reloadKey, setReload] = useState(0)

  useEffect(() => {
    let alive = true
    setError(null)
    api.aiPlatformConfig()
      .then((d) => alive && setData(d))
      .catch((e) => { notify(e.message, 'err'); alive && setError(e.message) })
    return () => { alive = false }
  }, [reloadKey])

  if (error) {
    return (
      <>
        <PageTitle title="🧠 AI 平台配置台" sub="只读展示 AI 分层装配现状（Provider / Model / Routing）" />
        <Panel title="装配失败">
          <div className="empty" style={{ padding: 12 }}>⚠️ {error}</div>
          <button className="btn ghost" style={{ marginTop: 8 }} onClick={() => setReload((k) => k + 1)}>重试</button>
        </Panel>
      </>
    )
  }
  if (!data) return <div className="empty">加载中…</div>

  const { summary, config, providers = [], models = [], routing = {}, notes = [] } = data

  return (
    <>
      <PageTitle
        title="🧠 AI 平台配置台"
        sub="Provider / Model / Routing 分层装配现状（只读）；密钥仅展示引用名与是否已配置，绝不返回密钥值"
        extra={<button className="btn ghost" onClick={() => setReload((k) => k + 1)}>刷新</button>}
      />

      <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(4,1fr)' }}>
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
      </div>

      {summary.unresolved_secret_providers.length > 0 && (
        <Panel title="⚠️ 已启用但密钥未就绪">
          <div style={{ fontSize: 12.5 }}>
            以下 Provider 已启用，但其 <code>api_key_ref</code> 指向的环境变量当前为空：
            {' '}{summary.unresolved_secret_providers.join('、')} —— 调用会失败或降级为模拟。
          </div>
        </Panel>
      )}

      <Panel title="生效配置">
        <div className="mini-stat"><span>配置目录</span><span className="ms-v">{config.config_dir}</span></div>
        <div className="mini-stat"><span>providers 文件</span><span className="ms-v">{config.files.providers}</span></div>
        <div className="mini-stat"><span>models 文件</span><span className="ms-v">{config.files.models}</span></div>
        <div className="mini-stat"><span>routing 文件</span><span className="ms-v">{config.files.routing}</span></div>
        <div className="mini-stat"><span>运行环境</span><span className="ms-v">{config.env}</span></div>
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
                  <td><Tag tone={ADAPTER_TONE[p.adapter] || 'gray'}>{p.adapter}</Tag></td>
                  <td style={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {p.base_url || '—'}
                  </td>
                  <td style={{ maxWidth: 200, fontSize: 12 }}>{(p.capabilities || []).join(', ') || '—'}</td>
                  <td>{p.model_count}</td>
                  <td><code style={{ fontSize: 11.5 }}>{p.secret_ref || '—'}</code></td>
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
                  <td style={{ maxWidth: 200, fontSize: 12 }}>{(m.capabilities || []).join(', ') || '—'}</td>
                  <td>{m.input_cost ?? '—'} / {m.output_cost ?? '—'}</td>
                  <td style={{ fontSize: 12 }}>{(m.tags || []).join(', ') || '—'}</td>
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
          <div key={cap} style={{ padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <strong style={{ fontSize: 12.5 }}>{cap}</strong>
              <span style={{ fontSize: 12, color: 'var(--text-2)' }}>
                主 {cfg.primary || '—'} · 降级 {cfg.degraded || '—'}
              </span>
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 2 }}>
              备选：{(cfg.fallback || []).join(' → ') || '—'}
              {cfg.execution_mode ? ` · 模式 ${cfg.execution_mode}` : ''}
            </div>
          </div>
        ))}
        {Object.keys(routing.capabilities || {}).length === 0 && (
          <div className="empty" style={{ padding: 12 }}>暂无路由能力配置</div>
        )}
      </Panel>

      {notes.length > 0 && (
        <Panel title="说明">
          {notes.map((n) => (
            <div key={n} style={{ fontSize: 12, color: 'var(--text-2)', padding: '3px 0' }}>· {n}</div>
          ))}
        </Panel>
      )}
    </>
  )
}
