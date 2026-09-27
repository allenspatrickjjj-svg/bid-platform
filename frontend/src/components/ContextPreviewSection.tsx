import { useEffect, useMemo, useState } from 'react'
import { api, type BusinessAIContextPreview, type BusinessAILaunchResponse, type BusinessAITaskType } from '../api'
import { EmptyBlock, LoadingBlock, Panel, Tag, notify } from '../components'
import ContextPreviewPanel from '../components/ContextPreviewPanel'

/**
 * Phase 37.2.1 — Business AI Context Preview（只读，非 execution）。
 *
 * 指令八/十七：本区块只做 PREVIEW，严格停在「Request Context Preview →
 * 渲染 ContextPreviewPanel」，**不**出现 Run AI / Execute / Submit to WorkBuddy /
 * Create AIJob / AITaskPackage / ExternalDispatch / Claim / Retry 等执行入口。
 *
 * 指令九：Task Type 列表来自服务端 GET /api/business-ai/task-types
 * （Registry projection），前端不复制第二份 8-Task-Type authority matrix、
 * 不 hardcode 权限/required-input authority。
 *
 * 指令十：Execution Mode 只显示当前 Task Type allowlist 中的值（不允许自由构造）。
 * 指令十一：business target inputs 由 Registry required/optional inputs 动态生成；
 * 不接受 tenant_id / actor / system_prompt / SQL / MCP path / secret / digest。
 * 指令十二：Preview 真实调用 POST /api/business-ai/context-preview（不 mock）。
 * 指令十四：missing required → 真实渲染 BLOCKED（ContextPreviewPanel 负责）。
 */

// 指令十一：target 引用键（ID 类，数值输入）。其余 optional 键按文本处理。
const ID_INPUT_KEYS = new Set([
  'tender_id', 'solution_id', 'score_card_id', 'strategy_id',
  'selection_version_id', 'quote_version_id', 'assembly_version_id', 'document_id',
])

// 输入键中文标签（展示用，不构成 authority）。
const INPUT_LABEL: Record<string, string> = {
  tender_id: '招标 ID',
  solution_id: '方案 ID',
  score_card_id: '评分卡 ID',
  strategy_id: '策略 ID',
  selection_version_id: '选型版本 ID',
  quote_version_id: '报价版本 ID',
  assembly_version_id: '组装版本 ID',
  document_id: '授权文档 ID',
  section_key: '章节 Key',
  instruction: '业务说明',
  review_dimensions: '评审维度',
  candidate_ids: '候选 ID 列表',
}

export default function ContextPreviewSection() {
  const [taskTypes, setTaskTypes] = useState<BusinessAITaskType[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [taskType, setTaskType] = useState('')
  const [execMode, setExecMode] = useState('')
  const [inputs, setInputs] = useState<Record<string, string>>({})
  const [requesting, setRequesting] = useState(false)
  const [preview, setPreview] = useState<BusinessAIContextPreview | null>(null)
  const [previewError, setPreviewError] = useState('')
  // Phase 37.3 — Launch 状态（仅在 Preview READY 后可执行）
  const [launchIdem, setLaunchIdem] = useState('')
  const [launching, setLaunching] = useState(false)
  const [launched, setLaunched] = useState<BusinessAILaunchResponse | null>(null)
  const [launchError, setLaunchError] = useState('')

  // 指令十二/九：加载服务端 Registry projection（只读）。
  useEffect(() => {
    let alive = true
    api.listBusinessAITaskTypes()
      .then((r) => {
        if (!alive) return
        const list = r.task_types || []
        setTaskTypes(list)
        const first = list[0]
        if (first) setTaskType(first.task_type)
      })
      .catch((e: unknown) => {
        if (!alive) return
        setLoadError(e instanceof Error ? e.message : '加载 Task Type 失败')
        setTaskTypes([])
      })
    return () => { alive = false }
  }, [])

  const current = useMemo(
    () => (taskTypes || []).find((t) => t.task_type === taskType) || null,
    [taskTypes, taskType],
  )

  // 指令十：切换 Task Type 时，执行方式收敛到该类型 allowlist 第一项，重置预览。
  useEffect(() => {
    if (!current) { setExecMode(''); return }
    const modes = current.allowed_execution_modes || []
    setExecMode((prev) => (modes.includes(prev) ? prev : (modes[0] || '')))
    setInputs({})
    setPreview(null)
    setPreviewError('')
  }, [current])

  if (taskTypes === null) return <Panel title="🧭 Business AI 上下文预览"><LoadingBlock /></Panel>
  if (loadError) return <Panel title="🧭 Business AI 上下文预览"><EmptyBlock>{loadError}</EmptyBlock></Panel>

  const requiredKeys = current?.required_authoritative_inputs || []
  const optionalKeys = (current?.optional_inputs || []).filter((k) => k !== 'instruction')

  const setInput = (key: string, value: string) =>
    setInputs((prev) => ({ ...prev, [key]: value }))

  // 构造 business_refs：只含 Registry 声明的键；ID 类转 number；空值省略。
  const buildRefs = (): Record<string, unknown> => {
    const refs: Record<string, unknown> = {}
    for (const key of [...requiredKeys, ...optionalKeys]) {
      const raw = (inputs[key] ?? '').trim()
      if (!raw) continue
      if (ID_INPUT_KEYS.has(key)) {
        const n = Number(raw)
        if (!Number.isInteger(n)) throw new Error(`${INPUT_LABEL[key] || key} 必须是整数 ID`)
        refs[key] = n
      } else {
        refs[key] = raw
      }
    }
    return refs
  }

  const missingRequired = requiredKeys.filter((k) => !(inputs[k] ?? '').trim())

  const requestPreview = async () => {
    if (!current || !execMode || requesting) return
    let refs: Record<string, unknown>
    try {
      refs = buildRefs()
    } catch (e) {
      notify(e instanceof Error ? e.message : '输入不合法', 'err')
      return
    }
    setRequesting(true)
    setPreview(null)
    setPreviewError('')
    // 每次成功预览生成一个幂等键，供「确认并执行」复用（双击/重发 → 一次执行）。
    const idem = (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`)
    try {
      const result = await api.previewBusinessAIContext({
        task_type: current.task_type,
        execution_mode: execMode,
        business_refs: refs,
        instruction: (inputs.instruction ?? '').trim(),
      })
      setPreview(result)
      setLaunchIdem(idem)
      setLaunched(null)
      setLaunchError('')
    } catch (e: unknown) {
      setPreviewError(e instanceof Error ? e.message : '上下文预览请求失败')
    } finally {
      setRequesting(false)
    }
  }

  // Phase 37.3 — 确认并执行：复用既有 execution authority（PLATFORM_AI=AIJob /
  // WORKBUDDY=ExternalDispatch），不建第二套；服务端重算 context 防 TOCTOU。
  const previewReady = !!preview && preview.context_readiness === 'READY'
  const doLaunch = async () => {
    if (!current || !execMode || !previewReady || launching || !launchIdem) return
    let refs: Record<string, unknown>
    try {
      refs = buildRefs()
    } catch (e) {
      notify(e instanceof Error ? e.message : '输入不合法', 'err')
      return
    }
    setLaunching(true)
    setLaunchError('')
    try {
      const result = await api.executeBusinessAI({
        task_type: current.task_type,
        execution_mode: execMode,
        business_refs: refs,
        instruction: (inputs.instruction ?? '').trim(),
        preview_manifest_digest: preview!.manifest_digest,
        idempotency_key: launchIdem,
      })
      setLaunched(result)
      notify(
        result.idempotent ? '执行已存在（幂等复用）' : '已发起执行',
        'ok',
      )
    } catch (e: unknown) {
      setLaunchError(e instanceof Error ? e.message : '执行请求失败')
    } finally {
      setLaunching(false)
    }
  }

  const renderInput = (key: string, required: boolean) => (
    <label className="field" key={key}>
      <span className="f-label">
        {INPUT_LABEL[key] || key}{required ? '（必需）' : '（可选）'}
      </span>
      <input
        type="text"
        value={inputs[key] ?? ''}
        placeholder={ID_INPUT_KEYS.has(key) ? '整数 ID' : ''}
        onChange={(e) => setInput(key, e.target.value)}
      />
    </label>
  )

  return (
    <Panel
      title="🧭 Business AI 上下文预览"
      extra={<Tag tone="blue">只读 · 不执行任务</Tag>}
    >
      <p className="ait-sub">
        预览本次 AI 将获得的信息类别与范围（不含 prompt / 密钥 / 内部任务包）。
        本操作只读，不创建 AIJob / 任务包 / 外部派发。
      </p>

      <label className="field">
        <span className="f-label">Task Type（服务端 Registry）</span>
        <select value={taskType} onChange={(e) => setTaskType(e.target.value)}>
          {(taskTypes || []).map((t) => (
            <option key={t.task_type} value={t.task_type}>
              {t.task_type} · {t.business_domain}
            </option>
          ))}
        </select>
      </label>
      {current?.description && <p className="ait-sub">{current.description}</p>}

      <label className="field">
        <span className="f-label">执行方式（该 Task 允许的模式）</span>
        <select value={execMode} onChange={(e) => setExecMode(e.target.value)}>
          {(current?.allowed_execution_modes || []).map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
      </label>

      {requiredKeys.length > 0 && (
        <div className="ctx-inputs">
          <div className="f-label">必需业务目标输入</div>
          {requiredKeys.map((k) => renderInput(k, true))}
        </div>
      )}
      {optionalKeys.length > 0 && (
        <div className="ctx-inputs">
          <div className="f-label">可选输入</div>
          {optionalKeys.map((k) => renderInput(k, false))}
        </div>
      )}

      <label className="field">
        <span className="f-label">业务说明（可选，仅业务级，不改变权限/范围）</span>
        <textarea
          rows={2}
          maxLength={2000}
          value={inputs.instruction ?? ''}
          onChange={(e) => setInput('instruction', e.target.value)}
        />
      </label>

      {missingRequired.length > 0 && (
        <p className="ait-warning">
          尚需填写必需输入：{missingRequired.map((k) => INPUT_LABEL[k] || k).join('、')}
        </p>
      )}

      <div className="ait-btn-row">
        <button
          className="btn ait-btn-sm"
          type="button"
          disabled={!current || !execMode || requesting || missingRequired.length > 0}
          onClick={() => void requestPreview()}
        >
          {requesting ? '请求中…' : '请求上下文预览'}
        </button>
      </div>

      {previewError && <EmptyBlock>{previewError}</EmptyBlock>}
      {preview && <ContextPreviewPanel preview={preview} />}

      {preview && (
        <div className="ait-btn-row">
          <button
            className="btn ait-btn-sm ait-launch-btn"
            type="button"
            disabled={!previewReady || launching}
            onClick={() => void doLaunch()}
            title={
              previewReady
                ? '确认已预览的上下文并发起执行（服务端将重算校验）'
                : '上下文未就绪（BLOCKED）时不可执行'
            }
          >
            {launching ? '执行中…' : `确认并执行（${execMode === 'PLATFORM_AI' ? '平台 AI' : 'WorkBuddy'}）`}
          </button>
          {!previewReady && (
            <span className="ait-warning">上下文未就绪（BLOCKED），无法发起执行</span>
          )}
        </div>
      )}

      {launchError && <EmptyBlock>{launchError}</EmptyBlock>}

      {launched && (
        <Panel
          title="已发起执行"
          extra={<Tag tone={launched.idempotent ? 'amber' : 'green'}>
            {launched.idempotent ? '幂等复用' : '新建'}
          </Tag>}
        >
          <div className="bl-result">
            <div className="bl-result-row">
              <span className="bl-k">执行模式</span>
              <span className="bl-v">{launched.mode === 'PLATFORM_AI' ? '平台 AI' : 'WorkBuddy'}</span>
            </div>
            <div className="bl-result-row">
              <span className="bl-k">Execution ID</span>
              <span className="bl-v">{launched.execution_id}</span>
            </div>
            <div className="bl-result-row">
              <span className="bl-k">状态</span>
              <span className="bl-v">{launched.ux_state || launched.status}</span>
            </div>
            {launched.manifest_digest && (
              <div className="bl-result-row">
                <span className="bl-k">Context Digest</span>
                <span className="bl-v bl-mono">{launched.manifest_digest.slice(0, 16)}…</span>
              </div>
            )}
            <p className="bl-note">
              已在「业务 AI 执行」列表中按 Execution ID 投影（Phase 37.1 只读投影，
              统一 UX，不反向修改底层执行 authority）。
            </p>
          </div>
        </Panel>
      )}
    </Panel>
  )
}
