import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type UnknownRecord } from '../api'
import { PageTitle, Panel, Tag, notify, EmptyBlock, LoadingBlock } from '../components'

/* ------------------------------------------------------------------
 * Phase 10.2 — 可视化流程编排工作台
 *
 * 画布布局仅为「展示」用途（按当前连边做容错分层）。
 * 权威校验与试运行一律走服务端 /api/workflow/validate|run —— 前端不复制
 * DAG 规则，也绕不过服务端校验。
 * ------------------------------------------------------------------ */

const CARD_W = 186
const CARD_H = 98
const COL_GAP = 254
const ROW_GAP = 130
const PAD = 26

const STATUS_TONE: Record<string, string> = { completed: 'green', skipped: 'gray', failed: 'red', blocked: 'amber' }
const STATUS_LABEL: Record<string, string> = { completed: '完成', skipped: '跳过', failed: '失败', blocked: '阻断' }

const DEFAULT_INPUT = JSON.stringify(
  { text: 'hello', flag: true, required: ['a'], fields: { a: '1' } }, null, 2)

interface WfNode {
  node_id: string
  action: string
  depends_on?: string[]
  condition?: string | null
  config?: UnknownRecord
}

interface WorkflowDef {
  workflow_id: string
  name: string
  nodes: WfNode[]
}

interface ActionInfo {
  name: string
  label?: string
  description?: string
}

interface ConditionInfo {
  name: string
}

interface WorkflowCatalog {
  actions?: ActionInfo[]
  conditions?: ConditionInfo[]
}

interface TemplateInfo {
  template_id: string
  name?: string
  node_count?: number
}

interface RunNode {
  node_id: string
  status: string
  error?: string
  output?: { json?: string }
}

interface ValidateResult {
  node_count: number
  layers: string[][]
}

interface RunResult {
  succeeded?: boolean
  run_id?: string
  nodes?: RunNode[]
}

interface TemplateInstantiateResult {
  workflow_id: string
  name: string
  node_count?: number
  definition: { nodes: WfNode[] }
}

function emptyWorkflow(): WorkflowDef {
  return {
    workflow_id: 'wf-demo',
    name: '未命名流程',
    nodes: [{ node_id: 'start', action: 'input.echo', depends_on: [], condition: null, config: {} }],
  }
}

/** 容错分层：缺失依赖按已满足处理（服务端会给出真实报错），出现环则余下归为一层。 */
function computeLayers(nodes: WfNode[]): string[][] {
  const byId = new Map<string, WfNode>(nodes.map((n) => [n.node_id, n] as [string, WfNode]))
  const remaining = new Set<string>(nodes.map((n) => n.node_id))
  const done = new Set<string>()
  const layers: string[][] = []
  let guard = 0
  while (remaining.size && guard++ <= nodes.length + 1) {
    const ready = [...remaining]
      .filter((id) => (byId.get(id)?.depends_on || []).every((d) => done.has(d) || !byId.has(d)))
      .sort()
    if (!ready.length) { layers.push([...remaining].sort()); break }
    layers.push(ready)
    ready.forEach((id) => { remaining.delete(id); done.add(id) })
  }
  return layers
}

function uniqueId(nodes: WfNode[], prefix = 'node'): string {
  let i = nodes.length + 1
  const used = new Set<string>(nodes.map((n) => n.node_id))
  let id = `${prefix}${i}`
  while (used.has(id)) { i += 1; id = `${prefix}${i}` }
  return id
}

function download(filename: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

interface NodeConfigEditorProps {
  action: string
  config?: UnknownRecord
  onChange: (cfg: UnknownRecord) => void
}

/**
 * Phase 10.4-F — 节点参数（config）编辑器。
 * `agent.invoke_tool` 用结构化表单；其余动作退化为通用 JSON 编辑。
 * 非法 JSON 不落库（不覆盖已有 config），并在本组件内提示。
 */
function NodeConfigEditor({ action, config, onChange }: NodeConfigEditorProps) {
  const [text, setText] = useState(() => JSON.stringify(config || {}, null, 2))
  const [jsonErr, setJsonErr] = useState('')
  const serialized = JSON.stringify(config || {})

  useEffect(() => {
    setText(JSON.stringify(config || {}, null, 2))
    setJsonErr('')
  }, [serialized, action])

  const patch = (part: UnknownRecord) => onChange({ ...(config || {}), ...part })

  if (action === 'agent.invoke_tool') {
    return (
      <>
        <label className="field">
          <span className="f-label">Agent ID</span>
          <input value={String(config?.agent_id || '')} placeholder="如 bid-assistant"
            onChange={(e) => patch({ agent_id: e.target.value })} />
        </label>
        <label className="field">
          <span className="f-label">工具名 Tool</span>
          <input value={String(config?.tool_name || '')} placeholder="如 bid.project.lookup"
            onChange={(e) => patch({ tool_name: e.target.value })} />
        </label>
        <div className="field">
          <span className="f-label">工具入参 arguments（JSON 对象）</span>
          <textarea className="wf-input" rows={4} spellCheck={false} value={text}
            onChange={(e) => {
              setText(e.target.value)
              try {
                const parsed = e.target.value.trim() ? JSON.parse(e.target.value) : {}
                if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                  setJsonErr('arguments 必须是 JSON 对象'); return
                }
                setJsonErr('')
                patch({ arguments: parsed })
              } catch {
                setJsonErr('JSON 语法错误（未写入）')
              }
            }} />
          {jsonErr && <div className="wf-hint" style={{ color: 'var(--red)' }}>{jsonErr}</div>}
        </div>
        <div className="wf-hint">
          以身份桥解析出的 TenantUser 主体调用工具；主体未绑定或工具门禁不通过，
          该节点会失败（服务端权威判定，前端不代判）。
        </div>
      </>
    )
  }

  return (
    <div className="field">
      <span className="f-label">节点参数 config（JSON 对象，可选）</span>
      <textarea className="wf-input" rows={4} spellCheck={false} value={text}
        onChange={(e) => {
          setText(e.target.value)
          try {
            const parsed = e.target.value.trim() ? JSON.parse(e.target.value) : {}
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
              setJsonErr('config 必须是 JSON 对象'); return
            }
            setJsonErr('')
            onChange(parsed)
          } catch {
            setJsonErr('JSON 语法错误（未写入）')
          }
        }} />
      {jsonErr && <div className="wf-hint" style={{ color: 'var(--red)' }}>{jsonErr}</div>}
      <div className="wf-hint">服务端限额 2000 字符；非法 config 会被校验/试运行拒绝（400）。</div>
    </div>
  )
}

export default function WorkflowDesigner() {
  const [catalog, setCatalog] = useState<WorkflowCatalog | null>(null)
  const [wf, setWf] = useState<WorkflowDef>(emptyWorkflow)
  const [selected, setSelected] = useState<string | null>('start')
  const [inputText, setInputText] = useState(DEFAULT_INPUT)
  const [check, setCheck] = useState<ValidateResult | null>(null)
  const [run, setRun] = useState<RunResult | null>(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [templateId, setTemplateId] = useState('')
  const fileRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    api.getWorkflowCatalog().then((d) => setCatalog(d as unknown as WorkflowCatalog)).catch((e) => setErr((e as Error).message))
    api.getWorkflowTemplates()
      .then((r) => setTemplates(((r as unknown) as { templates?: TemplateInfo[] }).templates || []))
      .catch(() => setTemplates([]))
  }, [])

  const actionMap = useMemo(() => {
    const m: Record<string, ActionInfo> = {}
    ;(catalog?.actions || []).forEach((a) => { m[a.name] = a })
    return m
  }, [catalog])

  const actionOptions = useMemo(() => (catalog?.actions || []).map((a) => a.name), [catalog])
  const conditionOptions = useMemo(() => (catalog?.conditions || []).map((c) => c.name), [catalog])

  const layers = useMemo(() => computeLayers(wf.nodes), [wf.nodes])

  const layout = useMemo(() => {
    const pos: Record<string, { x: number; y: number }> = {}
    layers.forEach((layer, li) => layer.forEach((id, ri) => {
      pos[id] = { x: PAD + li * COL_GAP, y: PAD + ri * ROW_GAP }
    }))
    return pos
  }, [layers])

  const canvasW = PAD * 2 + Math.max(layers.length, 1) * COL_GAP
  const canvasH = PAD * 2 + Math.max(1, ...layers.map((l) => l.length)) * ROW_GAP

  const statusOf = useMemo(() => {
    const m: Record<string, RunNode> = {}
    ;(run?.nodes || []).forEach((n) => { m[n.node_id] = n })
    return m
  }, [run])

  const setNode = useCallback((id: string, patch: Partial<WfNode>) => {
    setWf((w) => ({ ...w, nodes: w.nodes.map((n) => (n.node_id === id ? { ...n, ...patch } : n)) }))
  }, [])

  const addNode = useCallback((action: string) => {
    setWf((w) => {
      const id = uniqueId(w.nodes)
      setSelected(id)
      return { ...w, nodes: [...w.nodes, { node_id: id, action, depends_on: [], condition: null, config: {} }] }
    })
  }, [])

  const removeNode = useCallback((id: string) => {
    setWf((w) => {
      const nodes = w.nodes
        .filter((n) => n.node_id !== id)
        .map((n) => ({ ...n, depends_on: (n.depends_on || []).filter((d) => d !== id) }))
      return { ...w, nodes: nodes.length ? nodes : emptyWorkflow().nodes }
    })
    setSelected((s) => (s === id ? null : s))
    setRun(null)
    setCheck(null)
  }, [])

  const renameNode = useCallback((oldId: string, rawId: string) => {
    const id = String(rawId || '').trim()
    if (!id || id === oldId) return
    setWf((w) => ({
      ...w,
      nodes: w.nodes.map((n) => {
        if (n.node_id === oldId) return { ...n, node_id: id }
        return { ...n, depends_on: (n.depends_on || []).map((d) => (d === oldId ? id : d)) }
      }),
    }))
    setSelected(id)
  }, [])

  const payload = useCallback((): UnknownRecord => ({
    workflow_id: wf.workflow_id.trim(),
    name: wf.name.trim(),
    nodes: wf.nodes.map((n) => ({
      node_id: n.node_id,
      action: n.action,
      depends_on: n.depends_on || [],
      condition: n.condition || null,
      // Phase 10.4-F：节点级参数（服务端限额 2000 字符，非法一律 400）
      config: n.config || {},
    })),
  }), [wf])

  const doValidate = async () => {
    setErr(''); setCheck(null); setBusy('validate')
    try {
      const r = await api.validateWorkflow(payload()) as unknown as ValidateResult
      setCheck(r)
      notify(`校验通过 · ${r.node_count} 个节点 · ${r.layers.length} 层`)
    } catch (e) {
      setErr((e as Error).message)
      notify('校验失败', 'err')
    } finally { setBusy('') }
  }

  const doRun = async () => {
    setErr(''); setBusy('run')
    let input: unknown
    try {
      input = inputText.trim() ? JSON.parse(inputText) : {}
    } catch {
      setBusy(''); setErr('运行入参不是合法 JSON'); notify('运行入参不是合法 JSON', 'err'); return
    }
    try {
      const r = await api.runWorkflow({ ...payload(), input }) as unknown as RunResult
      setRun(r)
      setCheck(null)
      notify(r.succeeded ? '试运行完成' : '试运行存在失败节点', r.succeeded ? 'ok' : 'err')
    } catch (e) {
      setErr((e as Error).message)
      notify('试运行失败', 'err')
    } finally { setBusy('') }
  }

  const doExport = () => {
    download(`${wf.workflow_id || 'workflow'}.json`, JSON.stringify(payload(), null, 2))
    notify('已导出流程定义')
  }

  const doImport = (file: File) => {
    const reader = new FileReader()
    reader.onload = () => {
      try {
        const data = JSON.parse(String(reader.result))
        if (!data || typeof data !== 'object' || !Array.isArray(data.nodes) || !data.nodes.length) {
          throw new Error('缺少 nodes 数组')
        }
        const nodes: WfNode[] = data.nodes.map((n: UnknownRecord) => ({
          node_id: String(n.node_id || ''),
          action: String(n.action || ''),
          depends_on: Array.isArray(n.depends_on) ? n.depends_on.map(String) : [],
          condition: (n.condition as string) || null,
          config: (n.config && typeof n.config === 'object' && !Array.isArray(n.config)) ? n.config as UnknownRecord : {},
        }))
        if (nodes.some((n) => !n.node_id || !n.action)) throw new Error('节点缺少 node_id 或 action')
        setWf({ workflow_id: String(data.workflow_id || 'wf-imported'),
          name: String(data.name || '导入的流程'), nodes })
        setSelected(nodes[0]?.node_id ?? null)
        setRun(null); setCheck(null); setErr('')
        notify('已导入流程定义')
      } catch (e) {
        notify(`导入失败：${(e as Error).message}`, 'err')
      }
    }
    reader.readAsText(file)
  }

  const doClear = () => { setWf(emptyWorkflow()); setSelected('start'); setRun(null); setCheck(null); setErr('') }

  // Phase 10.3：模板由服务端实例化，节点结构不可由前端篡改。
  const doLoadTemplate = async (id: string) => {
    setTemplateId(id)
    if (!id) return
    setErr(''); setBusy('template')
    try {
      const r = await api.instantiateWorkflowTemplate(id, {}) as unknown as TemplateInstantiateResult
      const nodes: WfNode[] = r.definition.nodes.map((n) => ({
        node_id: n.node_id,
        action: n.action,
        depends_on: n.depends_on || [],
        condition: n.condition || null,
        config: (n.config && typeof n.config === 'object' && !Array.isArray(n.config)) ? n.config : {},
      }))
      setWf({ workflow_id: r.workflow_id, name: r.name, nodes })
      setSelected(nodes[0]?.node_id || null)
      setRun(null); setCheck(null)
      notify(`已载入模板「${r.name}」· ${r.node_count} 个节点`)
    } catch (e) {
      setErr((e as Error).message)
      notify('载入模板失败', 'err')
    } finally { setBusy('') }
  }

  const node = wf.nodes.find((n) => n.node_id === selected) || null

  return (
    <div>
      <PageTitle
        title="流程编排工作台"
        sub="Phase 10.3 · 投标流程模板 + DAG 编排（服务端权威校验 + 确定性试运行）"
        extra={
          <>
            <button className="btn ghost" onClick={doExport}>导出 JSON</button>
            <button className="btn ghost" onClick={() => fileRef.current?.click()}>导入 JSON</button>
            <button className="btn ghost" onClick={doClear}>清空</button>
            <button className="btn ghost" onClick={doValidate} disabled={!!busy}>
              {busy === 'validate' && <span className="spin" />}校验
            </button>
            <button className="btn" onClick={doRun} disabled={!!busy}>
              {busy === 'run' && <span className="spin" />}试运行
            </button>
            <input ref={fileRef} type="file" accept=".json,application/json" style={{ display: 'none' }}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) doImport(f); e.target.value = '' }} />
          </>
        }
      />

      {err && <div className="wf-banner err">✕ {err}</div>}
      {check && (
        <div className="wf-banner ok">
          ✓ 服务端校验通过 · 节点 {check.node_count} · 执行分层：
          {check.layers.map((l, i) => <span key={i} className="wf-layer-chip">L{i + 1} {l.join(' → ')}</span>)}
        </div>
      )}

      <div className="wf-layout">
        {/* 调色板 */}
        <Panel title="动作调色板" style={{ width: 236, flexShrink: 0 }}>
          <select
            className="wf-template-select"
            value={templateId}
            disabled={!!busy || !templates.length}
            onChange={(e) => doLoadTemplate(e.target.value)}
            title="模板由服务端实例化，节点结构不可篡改"
          >
            <option value="">
              {templates.length ? '从投标流程模板新建…' : '模板加载中…'}
            </option>
            {templates.map((t) => (
              <option key={t.template_id} value={t.template_id}>
                {t.name}（{t.node_count} 节点）
              </option>
            ))}
          </select>
          {!catalog && <LoadingBlock />}
          {catalog && actionOptions.map((name) => (
            <button key={name} className="wf-palette" onClick={() => addNode(name)} title={actionMap[name]?.description}>
              <span className="wf-palette-name">{actionMap[name]?.label || name}</span>
              <code>{name}</code>
            </button>
          ))}
          <div className="wf-hint">点击动作即新增节点；连线由「上游依赖」决定。</div>
        </Panel>

        {/* 画布 */}
        <Panel title="编排画布" style={{ flex: 1, minWidth: 0 }}
          extra={<span className="wf-hint">{wf.nodes.length} 节点 / {layers.length} 层</span>}>
          <div className="wf-canvas-wrap">
            <div className="wf-canvas" style={{ width: canvasW, height: canvasH }}>
              <svg className="wf-edges" width={canvasW} height={canvasH}>
                <defs>
                  <marker id="wf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
                    <path d="M0,0 L10,5 L0,10 z" fill="var(--primary)" />
                  </marker>
                </defs>
                {wf.nodes.flatMap((n) => (n.depends_on || []).map((dep) => {
                  const from = layout[dep]
                  const to = layout[n.node_id]
                  if (!from || !to) return null
                  const x1 = from.x + CARD_W
                  const y1 = from.y + CARD_H / 2
                  const x2 = to.x
                  const y2 = to.y + CARD_H / 2
                  const mx = (x1 + x2) / 2
                  return (
                    <path key={`${dep}->${n.node_id}`}
                      d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`}
                      fill="none" stroke="var(--primary)" strokeWidth="1.6"
                      strokeOpacity="0.65" markerEnd="url(#wf-arrow)" />
                  )
                }))}
              </svg>

              {wf.nodes.map((n) => {
                const p = layout[n.node_id]
                if (!p) return null
                const st = statusOf[n.node_id]
                return (
                  <button key={n.node_id}
                    className={`wf-node${selected === n.node_id ? ' sel' : ''}${st ? ` st-${st.status}` : ''}`}
                    style={{ left: p.x, top: p.y, width: CARD_W, height: CARD_H }}
                    onClick={() => setSelected(n.node_id)}>
                    <div className="wf-node-top">
                      <span className="wf-node-id">{n.node_id}</span>
                      {st && <Tag tone={STATUS_TONE[st.status] || 'gray'}>{STATUS_LABEL[st.status] || st.status}</Tag>}
                    </div>
                    <div className="wf-node-action">{actionMap[n.action]?.label || n.action}</div>
                    <div className="wf-node-meta">
                      {n.condition ? `条件 ${n.condition}` : '无条件'}
                      {(n.depends_on || []).length ? ` · ↑${(n.depends_on || []).length}` : ''}
                      {n.config && Object.keys(n.config).length ? ' · ⚙参数' : ''}
                    </div>
                  </button>
                )
              })}
              {!wf.nodes.length && <EmptyBlock>点击左侧动作新增节点</EmptyBlock>}
            </div>
          </div>
        </Panel>

        {/* 属性 / 结果 */}
        <div style={{ width: 320, flexShrink: 0, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <Panel title={node ? `节点属性 · ${node.node_id}` : '节点属性'}>
            {!node && <EmptyBlock>在画布中选择一个节点</EmptyBlock>}
            {node && (
              <div className="wf-form">
                <label className="field">
                  <span className="f-label">节点 ID</span>
                  <input defaultValue={node.node_id} key={node.node_id}
                    onBlur={(e) => renameNode(node.node_id, e.target.value)} />
                </label>
                <label className="field">
                  <span className="f-label">动作 Action</span>
                  <select value={node.action} onChange={(e) => setNode(node.node_id, { action: e.target.value })}>
                    {actionOptions.map((a) => <option key={a} value={a}>{actionMap[a]?.label || a}（{a}）</option>)}
                  </select>
                </label>
                <label className="field">
                  <span className="f-label">条件 Condition（可选）</span>
                  <select value={node.condition || ''} onChange={(e) => setNode(node.node_id, { condition: e.target.value || null })}>
                    <option value="">无条件（总是执行）</option>
                    {conditionOptions.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </label>
                <NodeConfigEditor action={node.action} config={node.config || {}}
                  onChange={(cfg) => setNode(node.node_id, { config: cfg })} />
                <div className="field">
                  <span className="f-label">上游依赖（执行顺序）</span>
                  <div className="wf-deps">
                    {wf.nodes.filter((n) => n.node_id !== node.node_id).map((n) => {
                      const on = (node.depends_on || []).includes(n.node_id)
                      return (
                        <label key={n.node_id} className={`wf-dep${on ? ' on' : ''}`}>
                          <input type="checkbox" checked={on} onChange={() => {
                            const next = on
                              ? (node.depends_on || []).filter((d) => d !== n.node_id)
                              : [...(node.depends_on || []), n.node_id]
                            setNode(node.node_id, { depends_on: next })
                          }} />
                          {n.node_id}
                        </label>
                      )
                    })}
                    {wf.nodes.length < 2 && <div className="wf-hint">暂无可依赖的其他节点</div>}
                  </div>
                </div>
                <button className="btn ghost" onClick={() => removeNode(node.node_id)}>删除该节点</button>
              </div>
            )}
          </Panel>

          <Panel title="运行入参（JSON）">
            <textarea className="wf-input" rows={6} value={inputText} spellCheck={false}
              onChange={(e) => setInputText(e.target.value)} />
            <div className="wf-hint">试运行时作为 input 传给全部节点；服务端会校验大小与类型。</div>
          </Panel>

          <Panel title="运行结果">
            {!run && <EmptyBlock>尚未试运行</EmptyBlock>}
            {run && (
              <div className="wf-results">
                <div className="wf-run-head">
                  <Tag tone={run.succeeded ? 'green' : 'red'}>{run.succeeded ? '全部通过' : '存在失败/阻断'}</Tag>
                  <code>run {String(run.run_id).slice(0, 8)}</code>
                </div>
                {(run.nodes || []).map((n) => (
                  <div key={n.node_id} className="wf-result-row">
                    <div className="wf-result-top">
                      <b>{n.node_id}</b>
                      <Tag tone={STATUS_TONE[n.status] || 'gray'}>{STATUS_LABEL[n.status] || n.status}</Tag>
                    </div>
                    {n.error && <div className="wf-result-err">{n.error}</div>}
                    {n.output && <pre className="wf-result-out">{n.output.json}</pre>}
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}
