import { useEffect, useState, type FormEvent } from 'react'
import {
  api,
  type AgentChatResponse,
  type AgentConfirmationIssued,
  type AgentExecutionResponse,
  type AgentTaskScope,
  type AgentTool,
} from '../api'
import { EmptyBlock, LoadingBlock, PageTitle, Panel, Tag, notify } from '../components'

const AGENT_ID = 'bid-assistant'

interface ChatItem {
  id: number
  role: 'user' | 'assistant'
  text: string
  response?: AgentChatResponse
}

function toneForRisk(risk: AgentTool['risk']): string {
  if (risk === 'write') return 'amber'
  if (risk === 'external') return 'red'
  return 'green'
}

function ToolAudit({ response }: { response: AgentChatResponse }) {
  if (!response.tool_calls.length) return null
  return (
    <details className="as-audit">
      <summary className="as-audit-summary">
        查看 {response.tool_call_count} 次服务端工具调用
      </summary>
      <div className="as-audit-list">
        {response.tool_calls.map((call, index) => (
          <div key={`${call.tool}-${index}`} className="as-card">
            <div><Tag tone="blue">{call.tool}</Tag></div>
            <pre className="as-pre audit">
              {JSON.stringify({ arguments: call.arguments, result: call.result }, null, 2)}
            </pre>
          </div>
        ))}
      </div>
    </details>
  )
}

const ARGUMENTS_MAX_CHARS = 8000

// 具名导出仅用于单测（SSR 下整页停在加载态，无法经默认导出触达本面板）
export function ConfirmationPanel({ tools, taskId }: { tools: AgentTool[]; taskId: string }) {
  const writeTools = tools.filter((tool) => tool.risk !== 'read')
  const [confTool, setConfTool] = useState('')
  const [confArgs, setConfArgs] = useState('{}')
  const [issuing, setIssuing] = useState(false)
  const [issued, setIssued] = useState<AgentConfirmationIssued | null>(null)
  const [executing, setExecuting] = useState(false)
  const [execResult, setExecResult] = useState<AgentExecutionResponse | null>(null)

  const selected = writeTools.find((tool) => tool.name === confTool)

  const parseArgs = (): Record<string, unknown> | null => {
    try {
      const parsed: unknown = JSON.parse(confArgs)
      if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
        notify('参数必须是 JSON 对象', 'err')
        return null
      }
      return parsed as Record<string, unknown>
    } catch {
      notify('参数不是合法 JSON', 'err')
      return null
    }
  }

  const issue = async () => {
    if (!selected || !taskId || issuing) return
    const args = parseArgs()
    if (args === null) return
    setIssuing(true)
    setExecResult(null)
    try {
      const record = await api.issueAgentConfirmation(AGENT_ID, selected.name, taskId, args)
      setIssued(record)
      notify(`确认凭据已签发，${record.ttl_seconds} 秒内单次有效`, 'ok')
    } catch (cause: unknown) {
      notify(cause instanceof Error ? cause.message : '确认凭据签发失败', 'err')
    } finally {
      setIssuing(false)
    }
  }

  const execute = async () => {
    if (!issued || executing) return
    setExecuting(true)
    try {
      const result = await api.executeAgentConfirmation(AGENT_ID, issued.confirmation_id)
      setExecResult(result)
      notify('已按凭据快照完成一次服务端执行', 'ok')
    } catch (cause: unknown) {
      notify(cause instanceof Error ? cause.message : '凭据执行失败', 'err')
      // 单次使用：无论成败凭据均已消费，本地状态复位避免误以为仍可执行
      setIssued(null)
    } finally {
      setExecuting(false)
    }
  }

  const discard = () => {
    setIssued(null)
    setExecResult(null)
  }

  return (
    <Panel title="✍ 写工具人工确认">
      {writeTools.length === 0 && <EmptyBlock>当前无可用写工具</EmptyBlock>}
      {writeTools.length > 0 && (
        <div className="as-stack">
          <div className="as-note">
            签发前由服务端重验身份 / 权限 / 任务范围 / 参数 Schema；参数快照固化后执行阶段不可改写，
            凭据 10 分钟内单次有效。执行阶段客户端只回传凭据编号。
          </div>
          <label className="field">
            <span className="f-label">写工具（授权任务：{taskId || '未选择'}）</span>
            <select value={confTool} onChange={(event) => { setConfTool(event.target.value); discard() }}>
              <option value="">选择写工具…</option>
              {writeTools.map((tool) => (
                <option key={tool.name} value={tool.name}>{tool.name}（{tool.risk}）</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="f-label">调用参数（JSON 对象，≤8000 字符）</span>
            <textarea rows={4} maxLength={ARGUMENTS_MAX_CHARS} value={confArgs}
              onChange={(event) => setConfArgs(event.target.value)} />
          </label>
          <div className="as-actions">
            <button className="btn" type="button" disabled={!confTool || !taskId || issuing} onClick={() => void issue()}>
              {issuing ? '签发中…' : '① 签发确认凭据'}
            </button>
            <button className="btn ghost" type="button" disabled={!issued || executing} onClick={() => void execute()}>
              {executing ? '执行中…' : '② 确认执行（单次）'}
            </button>
          </div>

          {issued && (
            <div className="as-card-amber">
              <div className="as-box-head">
                <Tag tone="amber">凭据已签发</Tag>
                <span className="as-box-meta">
                  {issued.tool_name} · 过期 {issued.expires_at}
                </span>
              </div>
              <div className="as-box-label">参数快照（服务端固化，不可改写）</div>
              <pre className="as-pre">
                {JSON.stringify(issued.arguments, null, 2)}
              </pre>
            </div>
          )}

          {execResult && (
            <div className="as-card">
              <div className="as-box-head">
                <Tag tone="blue">执行结果（AI Recommendation，非 Final）</Tag>
              </div>
              <pre className="as-pre">
                {JSON.stringify(execResult.result, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </Panel>
  )
}

export default function Assistant() {
  const [tools, setTools] = useState<AgentTool[]>([])
  const [tasks, setTasks] = useState<AgentTaskScope[]>([])
  const [taskId, setTaskId] = useState('')
  const [message, setMessage] = useState('')
  const [history, setHistory] = useState<ChatItem[]>([])
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    Promise.all([api.getAgentTools(AGENT_ID), api.getAgentTasks(AGENT_ID)])
      .then(([catalog, scopes]) => {
        if (!alive) return
        setTools(catalog.tools || [])
        setTasks(scopes.tasks || [])
        setTaskId(scopes.tasks?.[0]?.task_id || '')
      })
      .catch((cause: unknown) => {
        if (!alive) return
        setError(cause instanceof Error ? cause.message : '智能助手加载失败')
      })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const text = message.trim()
    if (!text || !taskId || sending) return
    const userItem: ChatItem = { id: Date.now(), role: 'user', text }
    setHistory((items) => [...items, userItem])
    setMessage('')
    setSending(true)
    try {
      const response = await api.chatWithAgent(AGENT_ID, text, taskId)
      setHistory((items) => [...items, {
        id: Date.now() + 1,
        role: 'assistant',
        text: response.reply,
        response,
      }])
    } catch (cause: unknown) {
      notify(cause instanceof Error ? cause.message : '助手响应失败', 'err')
    } finally {
      setSending(false)
    }
  }

  return (
    <>
      <PageTitle
        title="✦ 投标智能助手"
        sub="在明确的任务范围内生成建议；所有工具调用由服务端校验，AI Recommendation ≠ Final"
      />

      {loading && <LoadingBlock />}
      {error && <Panel title="暂不可用"><EmptyBlock>{error}</EmptyBlock></Panel>}

      {!loading && !error && (
        <div className="as-layout">
          <Panel title="对话">
            <label className="field as-field-lead">
              <span className="f-label">授权任务范围</span>
              <select value={taskId} onChange={(event) => setTaskId(event.target.value)}>
                {tasks.length === 0 && <option value="">暂无可用任务范围</option>}
                {tasks.map((task) => (
                  <option key={task.task_id} value={task.task_id}>
                    {task.objective || '未命名任务'} · {task.status || 'unknown'}
                  </option>
                ))}
              </select>
            </label>

            <div className="as-thread">
              {history.length === 0 && (
                <EmptyBlock>选择授权任务后，可让助手查询项目、产品或进行成本测算。</EmptyBlock>
              )}
              {history.map((item) => (
                <div key={item.id}
                  className={`as-bubble ${item.role === 'user' ? 'as-bubble-user' : 'as-bubble-ai'}`}>
                  <div className="as-box-head">
                    <Tag tone={item.role === 'user' ? 'blue' : 'amber'}>
                      {item.role === 'user' ? '你' : 'AI Recommendation'}
                    </Tag>
                    {item.response && <span className="as-box-meta">非 Final</span>}
                  </div>
                  <div className="as-msg-text">{item.text}</div>
                  {item.response && <ToolAudit response={item.response} />}
                </div>
              ))}
            </div>

            <form onSubmit={(event) => void submit(event)}>
              <label className="field">
                <span className="f-label">你的问题</span>
                <textarea rows={4} maxLength={8000} value={message}
                  placeholder="例如：查询当前项目并给出资格条款核对建议"
                  onChange={(event) => setMessage(event.target.value)} />
              </label>
              <div className="as-form-foot">
                <span className="as-note">不会直接产生 Final；写操作仍需可信人工确认</span>
                <button className="btn" type="submit" disabled={!taskId || !message.trim() || sending}>
                  {sending ? '处理中…' : '发送'}
                </button>
              </div>
            </form>
          </Panel>

          <div className="as-side">
            <Panel title={`可用工具（${tools.length}）`}>
              {tools.length === 0 && <EmptyBlock>当前无可用工具</EmptyBlock>}
              <div className="as-tool-list">
                {tools.map((tool) => (
                  <div key={tool.name} className="as-card">
                    <div className="as-row-between">
                      <strong className="as-tool-name">{tool.name}</strong>
                      <Tag tone={toneForRisk(tool.risk)}>{tool.risk}</Tag>
                    </div>
                    <div className="as-tool-desc">
                      {tool.description}
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
            <ConfirmationPanel tools={tools} taskId={taskId} />
          </div>
        </div>
      )}
    </>
  )
}
