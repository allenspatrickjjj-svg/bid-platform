import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock } from '../components'
import { api, defaultTenant, type Id } from '../api'

const TENANT = defaultTenant()

const ATTEMPT_TONE: Record<string, string> = {
  DISPATCHED: 'gray', CLAIMED: 'amber', RUNNING: 'blue', SUBMITTED: 'green',
  FAILED: 'red', EXPIRED: 'red', READY: 'gray', CANCELLED: 'gray',
}
const ATTEMPT_LABEL: Record<string, string> = {
  DISPATCHED: '已派发', CLAIMED: '已认领', RUNNING: '执行中', SUBMITTED: '已提交',
  FAILED: '失败', EXPIRED: '过期', READY: '就绪', CANCELLED: '已取消',
}

interface Attempt extends Record<string, unknown> {
  id: Id
  attempt_no: number
  status: string
  executor?: string | null
}
interface Dispatch extends Record<string, unknown> {
  id: Id
  task_id: string
  status: string
  requested_by: string
  attempts?: Attempt[]
}

export default function ExternalDispatchCenter() {
  const [dispatches, setDispatches] = useState<Dispatch[] | null>(null)
  const [taskId, setTaskId] = useState('')
  const [requestedBy, setRequestedBy] = useState('human')
  const [reloadKey, setReloadKey] = useState(0)
  const reload = useCallback(() => setReloadKey((k) => k + 1), [])

  useEffect(() => {
    api.listExternalDispatches(TENANT)
      .then((rows) => setDispatches(rows as unknown as Dispatch[]))
      .catch((e) => { notify(e instanceof Error ? e.message : '加载失败', 'err'); setDispatches([]) })
  }, [reloadKey])

  const allAttempts = (dispatches || []).flatMap((d) => d.attempts || [])
  const wbAttempts = allAttempts.filter((a) => a.executor === 'WorkBuddy')
  // 真实 WorkBuddy 验收标志：存在 executor=WorkBuddy 且生命周期达到 SUBMITTED
  const wbReachedSubmitted = wbAttempts.some((a) => a.status === 'SUBMITTED')
  const wbActive = wbAttempts.some((a) => a.status === 'CLAIMED' || a.status === 'RUNNING')

  const createDispatch = async () => {
    if (!taskId.trim()) { notify('请填写 task_id', 'err'); return }
    try {
      await api.createExternalDispatch({
        tenant_id: TENANT,
        task_id: taskId.trim(),
        requested_by: requestedBy.trim() || 'human',
      })
      notify('已发起外部派发（attempt 进入 DISPATCHED，可供 WorkBuddy 认领）')
      setTaskId('')
      reload()
    } catch (e) {
      notify(e instanceof Error ? e.message : '创建失败', 'err')
    }
  }

  if (!dispatches) return <LoadingBlock />

  return (
    <>
      <PageTitle
        title="🔗 外部执行调度（Phase 28 · WorkBuddy）"
        sub="将真实 WorkBuddy Desktop 经 MCP 接入作为 External Executor；executor 恒为 WorkBuddy，不得直接访问数据库、不得绕过 tenant/RBAC/task scope、不得自行 Human Accept。"
      />

      <StatGrid cols={4}>
        <StatCard label="派发总数" value={dispatches.length} icon="🔗" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="WorkBuddy Attempt" value={wbAttempts.length} icon="🤖" bg="var(--ic-purple)" tone="primary" />
        <StatCard label="真实已提交" value={wbReachedSubmitted ? 1 : 0} icon="✅" bg="var(--ic-green)" tone="down" />
        <StatCard label="认领/执行中" value={wbActive ? wbAttempts.length : 0} icon="⏳" bg="var(--ic-amber)" tone="warn" />
      </StatGrid>

      <Panel title="REAL WORKBUDDY E2E 验收状态">
        {wbReachedSubmitted ? (
          <Tag tone="green">REAL WORKBUDDY E2E = VERIFIED（executor=WorkBuddy 已真实提交）</Tag>
        ) : wbActive ? (
          <Tag tone="amber">WORKBUDDY 已接入并认领/执行中 — 等待真实提交</Tag>
        ) : (
          <Tag tone="gray">PENDING — 连接 WorkBuddy Desktop 并认领 dispatch 以开始真实执行</Tag>
        )}
        <p className="ait-sub">真实验收要求：executor=WorkBuddy、simulated=false，且生命周期经历 DISPATCHED → CLAIMED → RUNNING → SUBMITTED。</p>
      </Panel>

      <Panel title="发起外部派发">
        <div className="ait-row-sep">
          <input className="ed-input" placeholder="task_id（已存在的任务包）" value={taskId}
            onChange={(e) => setTaskId(e.target.value)} />
          <input className="ed-input" placeholder="requested_by" value={requestedBy}
            onChange={(e) => setRequestedBy(e.target.value)} />
          <button className="btn" onClick={() => void createDispatch()}>发起派发</button>
        </div>
        <p className="ait-sub">发起后 attempt 进入 DISPATCHED；WorkBuddy 经 MCP claim_dispatch 认领后执行，结果经 submit_dispatch_result 回写。</p>
      </Panel>

      <Panel title="派发与 Attempt 状态">
        {dispatches.length === 0 && <EmptyBlock>暂无外部派发任务</EmptyBlock>}
        {dispatches.map((d) => (
          <div key={d.id} className="ait-row-sep">
            <div>
              <Tag tone="blue">{d.status}</Tag> Dispatch #{String(d.id)} · Task {d.task_id} · 发起人 {d.requested_by}
            </div>
            <div className="ait-sub">
              Attempts：{(d.attempts || []).map((a) => (
                <span key={a.id} className="ed-attempt">
                  <Tag tone={ATTEMPT_TONE[a.status] || 'gray'}>{ATTEMPT_LABEL[a.status] || a.status}</Tag>
                  {a.executor ? ` @${String(a.executor)}` : ''}
                </span>
              )).join('  ') || '—'}
            </div>
          </div>
        ))}
      </Panel>

      <Panel title="生命周期与边界">
        <p className="ait-sub">DISPATCHED → CLAIMED → RUNNING → SUBMITTED →（平台侧）AI Review → Score Simulation → Human Accept → Final → Knowledge Deposit。</p>
        <p className="ait-sub">安全边界：WorkBuddy 经 MCP 接入，不得直接访问 PostgreSQL；不得绕过 tenant/RBAC/task scope；不得自行产生 Human Accept 或写入 Final/Knowledge。</p>
      </Panel>
    </>
  )
}
