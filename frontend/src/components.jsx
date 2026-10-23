import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from './api.js'
import { KPI_DEFAULT_COLS, EMPTY_PADDING, EMPTY_PADDING_COMPACT, EMPTY_ROW_PADDING, EMPTY_ROW_PADDING_COMPACT, LOADING_TEXT, ICON_BG } from './theme'

export function Tag({ tone = 'gray', children }) {
  return <span className={`tag ${tone}`}>{children}</span>
}

export function Bar({ value, tone = '', style }) {
  return <div className={`bar ${tone}`} style={{ flex: 1, ...style }}><i style={{ width: `${Math.min(100, Math.max(0, value))}%` }} /></div>
}

export function Panel({ title, extra, children, style, className }) {
  return (
    <div className={`panel ${className || ''}`.trim()} style={style}>
      <div className="panel-h"><span className="t">{title}</span>{extra && <span className="more">{extra}</span>}</div>
      <div className="panel-b">{children}</div>
    </div>
  )
}

export function PageTitle({ title, sub, extra }) {
  return (
    <div style={{ marginBottom: 16, display: 'flex', alignItems: 'flex-end', gap: 12 }}>
      <div>
        <div style={{ fontSize: 18, fontWeight: 700 }}>{title}</div>
        {sub && <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginTop: 2 }}>{sub}</div>}
      </div>
      {extra && <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>{extra}</div>}
    </div>
  )
}

export function StatCard({ label, value, tone = '', icon, bg }) {
  return (
    <div className={`kpi ${tone}`}>
      <span className="k-label">{label}</span>
      <div className="k-value">{value}</div>
      {icon && <div className="k-ic" style={{ background: bg || ICON_BG.neutral }}>{icon}</div>}
    </div>
  )
}

/* ------------------------------------------------------------------ 设计系统（Phase 13.4） */

/**
 * KPI 栅格：统一取代各页散写的 `<div className="kpi-grid" style={{gridTemplateColumns:'repeat(N,1fr)'}}>`。
 * cols 默认取设计令牌 KPI_DEFAULT_COLS（与 CSS .kpi-grid 默认一致）。
 */
export function StatGrid({ cols = KPI_DEFAULT_COLS, children, style }) {
  return (
    <div className="kpi-grid" style={{ gridTemplateColumns: `repeat(${cols}, 1fr)`, ...style }}>
      {children}
    </div>
  )
}

/** 空态：统一取代各页散写的「.empty 空态 div」（含手写的内联内边距）。 */
export function EmptyBlock({ children = '暂无数据', compact = false, style }) {
  return (
    <div className="empty" style={{ padding: compact ? EMPTY_PADDING_COMPACT : EMPTY_PADDING, ...style }}>
      {children}
    </div>
  )
}

/** 加载态：统一取代各页散写的「加载中…」文本块。 */
export function LoadingBlock({ compact = false, text = LOADING_TEXT, style }) {
  return <EmptyBlock compact={compact} style={style}>{text}</EmptyBlock>
}

/**
 * 表格空态：统一取代各页散写的 `<div className="empty-row">`（含手写
 * `<tr><td colSpan={n}>` 包裹）。传 cols 时自动渲染 tr/td 包裹。
 */
export function EmptyRow({ children = '暂无数据', cols, compact = false, style }) {
  const inner = (
    <div className="empty-row" style={{ padding: compact ? EMPTY_ROW_PADDING_COMPACT : EMPTY_ROW_PADDING, ...style }}>
      {children}
    </div>
  )
  return cols ? <tr><td colSpan={cols}>{inner}</td></tr> : inner
}

/* ------------------------------------------------------------------ 数据钩子 */

export function useProjects(reloadKey = 0) {
  const [projects, setProjects] = useState([])
  useEffect(() => {
    api.getProjects().then(setProjects).catch(console.error)
  }, [reloadKey])
  return projects
}

export function useDashboard(id, reloadKey = 0) {
  const [d, setD] = useState(null)
  useEffect(() => {
    if (!id) return
    setD(null)
    api.getDashboard(id).then(setD).catch(console.error)
  }, [id, reloadKey])
  return d
}

/** 返回一个自增的刷新信号，写操作后调用 bump() 即可重新拉取数据。 */
export function useReload() {
  const [k, setK] = useState(0)
  return [k, () => setK((x) => x + 1)]
}

/**
 * 项目选择器状态：优先取 URL 上的 ?project=，否则取第一个项目。
 * 支持从全局搜索结果跳转时自动预选对应项目。
 */
export function useProjectParam(projects) {
  const [params] = useSearchParams()
  const [pid, setPid] = useState(null)
  const qid = Number(params.get('project'))
  const valid = qid && projects.some((p) => p.id === qid) ? qid : null
  return [pid ?? valid ?? projects[0]?.id, setPid]
}

export function ProjectSelect({ projects, value, onChange }) {
  return (
    <select
      value={value || ''}
      onChange={(e) => onChange(Number(e.target.value))}
      style={{ padding: '6px 10px', border: '1px solid var(--border)', borderRadius: 8, background: 'var(--panel-2)', fontSize: 13, color: 'var(--text)', maxWidth: 340 }}
    >
      {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select>
  )
}

/* ------------------------------------------------------------------ 轻提示 */

const toastListeners = new Set()

export function notify(message, tone = 'ok') {
  toastListeners.forEach((fn) => fn({ message, tone, key: Date.now() }))
}

export function ToastHost() {
  const [toast, setToast] = useState(null)
  useEffect(() => {
    let timer
    const fn = (t) => {
      setToast(t)
      clearTimeout(timer)
      timer = setTimeout(() => setToast(null), 2600)
    }
    toastListeners.add(fn)
    return () => { toastListeners.delete(fn); clearTimeout(timer) }
  }, [])
  return <div className={`toast ${toast ? 'show' : ''} ${toast?.tone === 'err' ? 'err' : ''}`}>{toast?.message}</div>
}

/* ------------------------------------------------------------------ 弹窗 / 表单 */

export function Modal({ title, onClose, children, footer, width = 560 }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="mask" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div className="modal" style={{ width }}>
        <div className="modal-h">
          <span className="t">{title}</span>
          <button className="x" onClick={onClose}>✕</button>
        </div>
        <div className="modal-b">{children}</div>
        {footer && <div className="modal-f">{footer}</div>}
      </div>
    </div>
  )
}

/**
 * 配置式表单弹窗。
 * fields: [{ key, label, type: text|number|textarea|select|date, options, required, half, placeholder, default }]
 */
export function FormModal({ title, fields, initial = {}, onSubmit, onClose, width = 620, submitText = '保存' }) {
  const [form, setForm] = useState(() => {
    const s = {}
    fields.forEach((f) => {
      const v = initial[f.key]
      s[f.key] = (v === null || v === undefined) ? (f.default ?? '') : v
    })
    return s
  })
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState('')

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))

  const submit = async () => {
    const missing = fields.filter((f) => f.required && String(form[f.key] ?? '').trim() === '')
    if (missing.length) {
      setErr(`请填写：${missing.map((f) => f.label).join('、')}`)
      return
    }
    setErr('')
    setSaving(true)
    try {
      await onSubmit(form)
    } catch (e) {
      setErr(e.message || '保存失败')
      setSaving(false)
      return
    }
    setSaving(false)
  }

  return (
    <Modal
      title={title}
      onClose={onClose}
      width={width}
      footer={
        <>
          {err && <span style={{ marginRight: 'auto', color: 'var(--red)', fontSize: 12.5 }}>{err}</span>}
          <button className="btn ghost" onClick={onClose}>取消</button>
          <button className="btn" onClick={submit} disabled={saving}>
            {saving && <span className="spin" />}{saving ? '保存中…' : submitText}
          </button>
        </>
      }
    >
      <div className="form-grid">
        {fields.map((f) => (
          <label key={f.key} className={`field ${f.half ? 'half' : ''} ${f.type === 'textarea' ? 'full' : ''}`}>
            <span className="f-label">{f.label}{f.required && <i className="req">*</i>}</span>
            {f.type === 'select' ? (
              <select value={form[f.key]} onChange={(e) => set(f.key, e.target.value)}>
                {(f.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : f.type === 'textarea' ? (
              <textarea rows={f.rows || 3} value={form[f.key]} placeholder={f.placeholder || ''}
                onChange={(e) => set(f.key, e.target.value)} />
            ) : (
              <input
                type={f.type || 'text'}
                value={form[f.key]}
                placeholder={f.placeholder || ''}
                onChange={(e) => set(f.key, f.type === 'number' ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value)}
              />
            )}
            {f.hint && <span className="f-hint">{f.hint}</span>}
          </label>
        ))}
      </div>
    </Modal>
  )
}

/** 删除确认（带名称提示，避免误删）。 */
export function confirmDelete(label) {
  return window.confirm(`确定要删除「${label}」吗？此操作不可撤销。`)
}

/* ------------------------------------------------------------------ AI 引擎设置 */

/** AI 解析引擎状态徽标：真实大模型 / 规则模拟。 */
export function EngineBadge({ engine }) {
  const isLLM = engine === 'llm'
  return (
    <Tag tone={isLLM ? 'green' : 'gray'}>
      {isLLM ? '✦ 真实大模型解析' : '⚙ 规则化模拟解析'}
    </Tag>
  )
}

/**
 * AI 引擎设置弹窗（可复用）。
 * props: onClose, onSaved
 */
export function AISettingsModal({ onClose, onSaved }) {
  const [cfg, setCfg] = useState(null)
  const [form, setForm] = useState({ provider: 'deepseek', base_url: '', api_key: '', model: '', enabled: false })
  const [testing, setTesting] = useState(false)
  const [msg, setMsg] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api.getAIConfig().then((c) => {
      setCfg(c)
      setForm({ provider: c.provider, base_url: c.base_url, api_key: '', model: c.model, enabled: c.enabled })
    }).catch(console.error)
  }, [])

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))

  // V1.0-38 — 容器化部署下，127.0.0.1/localhost 指向容器自身而非宿主机，
  // 访问宿主机服务（如 WorkBuddyManager 本地 API）必须用 host.docker.internal。
  // 优先用后端对已保存配置的判定（local_address_hint），再叠加表单实时判定。
  const formLoopback = cfg?.containerized && /^https?:\/\/(127\.|localhost)/i.test(form.base_url || '')
  const addressHint = cfg?.local_address_hint
    || (formLoopback
      ? '后端运行在 Docker 容器内，127.0.0.1/localhost 指向容器自身；访问宿主机上的服务请改用 http://host.docker.internal:<端口>'
      : '')

  const pickPreset = (key) => {
    const p = (cfg?.presets || {})[key]
    setForm((f) => ({
      ...f, provider: key,
      base_url: p?.base_url ?? f.base_url,
      model: p?.model ?? f.model,
    }))
  }

  const test = async () => {
    setTesting(true); setMsg('')
    try {
      await save({ silent: true })
      const r = await api.testAI()
      setMsg(r.message)
      notify(r.message, r.ok ? 'ok' : 'err')
    } catch (e) {
      setMsg(e.message || '测试失败')
    } finally {
      setTesting(false)
    }
  }

  const save = async (opts = {}) => {
    setSaving(true)
    try {
      const payload = { ...form }
      if (!payload.api_key) delete payload.api_key      // 留空表示不修改已保存的 Key
      const c = await api.saveAIConfig(payload)
      setCfg(c)
      if (!opts.silent) {
        notify('AI 引擎配置已保存')
        onSaved?.(c)
        onClose?.()
      }
      return c
    } catch (e) {
      if (!opts.silent) setMsg(e.message || '保存失败')
      throw e
    } finally {
      setSaving(false)
    }
  }

  if (!cfg) return <Modal title="AI 引擎设置" onClose={onClose} width={600}><LoadingBlock /></Modal>

  return (
    <Modal
      title="⚙️ AI 引擎设置"
      onClose={onClose}
      width={640}
      footer={
        <>
          {msg && <span style={{ marginRight: 'auto', fontSize: 12.5, color: msg.startsWith('连接成功') ? 'var(--green)' : 'var(--red)' }}>{msg}</span>}
          <button className="btn ghost" onClick={onClose}>取消</button>
          <button className="btn ghost" onClick={test} disabled={testing}>{testing && <span className="spin" />}测试连接</button>
          <button className="btn" onClick={() => save()} disabled={saving}>{saving ? '保存中…' : '保存配置'}</button>
        </>
      }
    >
      <div style={{ fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.7, background: 'var(--panel-2)', border: '1px solid var(--border-2)', borderRadius: 10, padding: '10px 12px', marginBottom: 14 }}>
        <b style={{ color: 'var(--primary)' }}>企业投标智能中枢</b> · 当前引擎：<b>{cfg.enabled && cfg.configured ? '真实大模型' : '规则化模拟（回退模式）'}</b>
        {cfg.api_key_masked && <> · 已保存 Key：<code>{cfg.api_key_masked}</code></>}
        {cfg.containerized && <> · 运行环境：Docker 容器（配置持久化于 /data/llm_config.json）</>}
        <br />支持任何 OpenAI 兼容接口（DeepSeek / 通义千问 / 智谱 GLM / Kimi / OpenAI / 本地部署）。未配置或调用失败时，系统自动回退到规则化模拟解析，不影响使用。
      </div>
      <div className="form-grid">
        <label className="field half">
          <span className="f-label">服务商预设</span>
          <select value={form.provider} onChange={(e) => pickPreset(e.target.value)}>
            {Object.entries(cfg.presets || {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        <label className="field half">
          <span className="f-label">模型名称</span>
          <input value={form.model} onChange={(e) => set('model', e.target.value)} placeholder="如 deepseek-chat / qwen-plus" />
        </label>
        <label className="field">
          <span className="f-label">Base URL（API 地址）</span>
          <input value={form.base_url} onChange={(e) => set('base_url', e.target.value)} placeholder="https://api.deepseek.com/v1" />
          {addressHint && (
            <span className="f-hint" style={{ color: 'var(--red)' }}>⚠ {addressHint}</span>
          )}
        </label>
        <label className="field">
          <span className="f-label">API Key</span>
          <input type="password" value={form.api_key} onChange={(e) => set('api_key', e.target.value)}
            placeholder={cfg.configured ? '已保存，留空表示不修改' : 'sk-...'} />
          <span className="f-hint">仅保存在后端配置文件（容器部署时位于持久卷 /data，重建不丢），不会下发到前端明文展示</span>
        </label>
        <label className="field" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <input type="checkbox" checked={form.enabled} onChange={(e) => set('enabled', e.target.checked)} style={{ width: 'auto' }} />
          <span style={{ fontSize: 13 }}>启用大模型解析（关闭则始终使用规则化模拟）</span>
        </label>
      </div>
    </Modal>
  )
}

/* ------------------------------------------------------------------ 通用按钮 */

export function AddButton({ onClick, children = '＋ 新增' }) {
  return <button className="btn" onClick={onClick}>{children}</button>
}

const taskTag = { '已完成': 'green', '进行中': 'amber', '未开始': 'gray' }
const matchTag = { '满足': 'green', '优于': 'blue', '需确认': 'amber', '偏差': 'amber', '不满足': 'red', '暂无': 'gray' }

export const toneOf = {
  task: (s) => taskTag[s] || 'gray',
  match: (s) => matchTag[s] || 'gray',
}

export const NUMS = (v, d = 0) => (Number.isFinite(Number(v)) ? Number(v) : d)
