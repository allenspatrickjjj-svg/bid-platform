import { useEffect, useState, type FormEvent } from 'react'
import {
  api,
  type AgentChatResponse,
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
    <details style={{ marginTop: 10 }}>
      <summary style={{ cursor: 'pointer', color: 'var(--cyan)', fontSize: 12.5 }}>
        查看 {response.tool_call_count} 次服务端工具调用
      </summary>
      <div style={{ display: 'grid', gap: 8, marginTop: 8 }}>
        {response.tool_calls.map((call, index) => (
          <div key={`${call.tool}-${index}`} style={{ padding: 10, border: '1px solid var(--border)', borderRadius: 8 }}>
            <div><Tag tone="blue">{call.tool}</Tag></div>
            <pre style={{ margin: '8px 0 0', whiteSpace: 'pre-wrap', fontSize: 11.5, color: 'var(--text-2)' }}>
              {JSON.stringify({ arguments: call.arguments, result: call.result }, null, 2)}
            </pre>
          </div>
        ))}
      </div>
    </details>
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
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(260px, 1fr)', gap: 14 }}>
          <Panel title="对话">
            <label className="field" style={{ marginBottom: 12 }}>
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

            <div style={{ minHeight: 260, display: 'grid', alignContent: 'start', gap: 10, marginBottom: 12 }}>
              {history.length === 0 && (
                <EmptyBlock>选择授权任务后，可让助手查询项目、产品或进行成本测算。</EmptyBlock>
              )}
              {history.map((item) => (
                <div key={item.id} style={{
                  padding: 12,
                  borderRadius: 10,
                  border: '1px solid var(--border)',
                  background: item.role === 'user' ? 'rgba(47,198,247,.08)' : 'var(--panel-2)',
                }}>
                  <div style={{ marginBottom: 6 }}>
                    <Tag tone={item.role === 'user' ? 'blue' : 'amber'}>
                      {item.role === 'user' ? '你' : 'AI Recommendation'}
                    </Tag>
                    {item.response && <span style={{ marginLeft: 8, color: 'var(--text-3)', fontSize: 12 }}>非 Final</span>}
                  </div>
                  <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.7 }}>{item.text}</div>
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
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 10 }}>
                <span style={{ color: 'var(--text-3)', fontSize: 12 }}>不会直接产生 Final；写操作仍需可信人工确认</span>
                <button className="btn" type="submit" disabled={!taskId || !message.trim() || sending}>
                  {sending ? '处理中…' : '发送'}
                </button>
              </div>
            </form>
          </Panel>

          <Panel title={`可用工具（${tools.length}）`}>
            {tools.length === 0 && <EmptyBlock>当前无可用工具</EmptyBlock>}
            <div style={{ display: 'grid', gap: 9 }}>
              {tools.map((tool) => (
                <div key={tool.name} style={{ padding: 10, border: '1px solid var(--border)', borderRadius: 8 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                    <strong style={{ fontSize: 12.5 }}>{tool.name}</strong>
                    <Tag tone={toneForRisk(tool.risk)}>{tool.risk}</Tag>
                  </div>
                  <div style={{ color: 'var(--text-2)', fontSize: 12, lineHeight: 1.6, marginTop: 5 }}>
                    {tool.description}
                  </div>
                </div>
              ))}
            </div>
          </Panel>
        </div>
      )}
    </>
  )
}
