import React, { useState, useEffect, useCallback } from 'react'
import {
  Shield,
  ShieldCheck,
  ShieldAlert,
  Activity,
  Package,
  Send,
  XCircle,
  RefreshCw,
  FileText,
  CheckCircle,
  AlertTriangle,
  Eye,
  Download,
  Server,
  Clock,
} from 'lucide-react'
import { api } from '../api.js'

/**
 * Agent Collaboration Console — /settings/bid-agent-collaboration
 *
 * TASK-AI-BID-005 Phase3 前端控制台，覆盖 8 个面板：
 *   1. Provider Status       — 外部 Agent 提供商健康状态
 *   2. Context Package Review — Context Package 内容审阅（Gate A 前置）
 *   3. Gate A Approval        — 外发前人工审批
 *   4. Task Monitor           — 任务状态监控
 *   5. Result Preview         — 结果预览
 *   6. Validation Findings    — 验证发现
 *   7. Gate B Review          — 结果人工审核
 *   8. Import as Draft        — 导入为草稿（Draft-only）
 *
 * 红线条例（前端同步遵守）：
 *   - AI 推荐 ≠ 已批准：Gate A/B 均须人工显式操作
 *   - Import 只生成 Draft，绝不直写正式业务数据
 */

const TASK_STATUS_LABELS = {
  DRAFT: '草稿',
  WAITING_HUMAN_APPROVAL: '待 Gate A 审批',
  APPROVED_FOR_DISPATCH: '已批准待发',
  QUEUED: '已排队',
  RUNNING: '执行中',
  SUCCEEDED: '已成功',
  WAITING_RESULT_REVIEW: '待 Gate B 审核',
  ACCEPTED: '已接受',
  REJECTED: '已拒绝',
  FAILED: '失败',
  TIMED_OUT: '超时',
  CANCELLED: '已取消',
}

const STATUS_COLORS = {
  WAITING_HUMAN_APPROVAL: 'bg-amber-100 text-amber-800',
  APPROVED_FOR_DISPATCH: 'bg-blue-100 text-blue-800',
  QUEUED: 'bg-indigo-100 text-indigo-800',
  RUNNING: 'bg-cyan-100 text-cyan-800',
  WAITING_RESULT_REVIEW: 'bg-amber-100 text-amber-800',
  ACCEPTED: 'bg-emerald-100 text-emerald-800',
  REJECTED: 'bg-rose-100 text-rose-800',
  FAILED: 'bg-rose-100 text-rose-800',
  TIMED_OUT: 'bg-rose-100 text-rose-800',
  CANCELLED: 'bg-gray-200 text-gray-700',
  DRAFT: 'bg-gray-100 text-gray-700',
  SUCCEEDED: 'bg-emerald-100 text-emerald-800',
}

function StatusTag({ status }) {
  const cls = STATUS_COLORS[status] || 'bg-gray-100 text-gray-700'
  const label = TASK_STATUS_LABELS[status] || status
  return (
    <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${cls}`}>
      {label}
    </span>
  )
}

function Panel({ title, icon: Icon, children, actions }) {
  return (
    <section className="bg-white rounded-lg shadow-sm border border-gray-200 mb-4">
      <header className="flex items-center justify-between px-4 py-3 border-b border-gray-100">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-800">
          {Icon && <Icon size={16} className="text-indigo-600" />}
          {title}
        </h2>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}

function EmptyBlock({ text }) {
  return <div className="text-sm text-gray-400 py-6 text-center">{text}</div>
}

export default function BidAgentCollaboration() {
  const [providers, setProviders] = useState([])
  const [tasks, setTasks] = useState([])
  const [statusFilter, setStatusFilter] = useState('')
  const [selectedTask, setSelectedTask] = useState(null)
  const [taskResult, setTaskResult] = useState(null)
  const [contextPackage, setContextPackage] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadProviders = useCallback(async () => {
    try {
      const data = await api.get('/api/bid-agents/providers')
      setProviders(Array.isArray(data) ? data : [])
    } catch (e) {
      // provider 列表为空时静默（无任务时返回空数组）
      setProviders([])
    }
  }, [])

  const loadTasks = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : ''
      const data = await api.get(`/api/bid-agents/tasks${qs}`)
      setTasks(Array.isArray(data) ? data : [])
    } catch (e) {
      setError(e.message || '任务加载失败')
    } finally {
      setLoading(false)
    }
  }, [statusFilter])

  useEffect(() => {
    loadProviders()
  }, [loadProviders])

  useEffect(() => {
    loadTasks()
  }, [loadTasks])

  const selectTask = async (task) => {
    setSelectedTask(task)
    setTaskResult(null)
    setContextPackage(null)
    // 拉取 Context Package（Gate A 审阅内容）
    if (task.context_package_id) {
      try {
        const cp = await api.get(`/api/bid-agents/context-packages/${task.context_package_id}`)
        setContextPackage(cp)
      } catch {
        setContextPackage(null)
      }
    }
    // 拉取结果（若已进入 Gate B 阶段）
    if (['WAITING_RESULT_REVIEW', 'SUCCEEDED', 'ACCEPTED', 'REJECTED'].includes(task.status)) {
      try {
        const r = await api.get(`/api/bid-agents/tasks/${task.task_id}/result`)
        setTaskResult(r)
      } catch {
        setTaskResult(null)
      }
    }
  }

  const approveGateA = async () => {
    if (!selectedTask) return
    const notes = window.prompt('Gate A 审批：确认外发此任务？请输入审批意见（操作者：' + '当前用户' + '）')
    if (notes === null) return
    try {
      await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/approve`, { notes })
      setNotice('Gate A 审批通过，任务可派发')
      loadTasks()
      selectTask({ ...selectedTask, status: 'APPROVED_FOR_DISPATCH' })
    } catch (e) {
      setError(e.message || 'Gate A 审批失败')
    }
  }

  const dispatchTask = async () => {
    if (!selectedTask) return
    if (!window.confirm('确认派发任务到外部 Agent？')) return
    try {
      await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/dispatch`, {})
      setNotice('任务已派发')
      loadTasks()
    } catch (e) {
      setError(e.message || '派发失败')
    }
  }

  const cancelTask = async () => {
    if (!selectedTask) return
    const reason = window.prompt('请输入取消原因')
    if (!reason) return
    try {
      await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/cancel`, { reason })
      setNotice('任务已取消')
      loadTasks()
    } catch (e) {
      setError(e.message || '取消失败')
    }
  }

  const retryTask = async () => {
    if (!selectedTask) return
    try {
      await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/retry`, {})
      setNotice('任务已重新排队（重试）')
      loadTasks()
    } catch (e) {
      setError(e.message || '重试失败')
    }
  }

  const reviewGateB = async (approved) => {
    if (!selectedTask) return
    const notes = window.prompt(
      approved ? 'Gate B 审核通过：请输入审核意见' : 'Gate B 审核拒绝：请输入拒绝原因'
    )
    if (notes === null) return
    try {
      await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/result/review`, {
        approved,
        notes,
      })
      setNotice(approved ? '结果已被 Gate B 接受' : '结果已被 Gate B 拒绝')
      loadTasks()
    } catch (e) {
      setError(e.message || 'Gate B 审核失败')
    }
  }

  const importDraft = async () => {
    if (!selectedTask) return
    if (!window.confirm('导入结果将仅生成 Draft（草稿），不会直接写入正式业务数据。确认继续？')) return
    try {
      const r = await api.post(`/api/bid-agents/tasks/${selectedTask.task_id}/result/import-draft`, {})
      setNotice(`已导入为草稿（result_id=${r.result_id ?? '-'}）`)
    } catch (e) {
      setError(e.message || '导入失败')
    }
  }

  const waitingGateA = tasks.filter((t) => t.status === 'WAITING_HUMAN_APPROVAL')
  const waitingGateB = tasks.filter((t) => t.status === 'WAITING_RESULT_REVIEW')

  return (
    <div className="p-6 max-w-7xl mx-auto">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h1 className="text-xl font-bold text-gray-900 flex items-center gap-2">
            <Shield className="text-indigo-600" size={22} />
            Agent 协作控制台
          </h1>
          <p className="text-sm text-gray-500 mt-1">
            外部 Agent 协作全流程管控：Context Package 审阅 → Gate A 审批 → 派发监控 → 结果验证 → Gate B 审核 → Draft 导入
          </p>
        </div>
        <button
          onClick={() => { loadTasks(); loadProviders() }}
          className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md border border-gray-300 hover:bg-gray-50"
        >
          <RefreshCw size={14} /> 刷新
        </button>
      </div>

      {error && (
        <div className="mb-3 px-3 py-2 rounded-md bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-center gap-2">
          <AlertTriangle size={14} /> {error}
        </div>
      )}
      {notice && (
        <div className="mb-3 px-3 py-2 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm flex items-center gap-2">
          <CheckCircle size={14} /> {notice}
        </div>
      )}

      {/* 1. Provider Status */}
      <Panel title="Provider 状态" icon={Server}>
        {providers.length === 0 ? (
          <EmptyBlock text="暂无外部 Agent Provider 记录（创建任务后自动出现）" />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {providers.map((p) => (
              <div key={p.provider_name} className="border border-gray-200 rounded-md p-3">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-sm text-gray-800">{p.provider_name}</span>
                  <Activity size={14} className="text-emerald-500" />
                </div>
                <div className="text-xs text-gray-500 mt-1">
                  能力：{(p.capabilities || []).join(', ') || '-'}
                </div>
                <div className="text-xs text-gray-500">任务数：{p.task_count ?? 0}</div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div>
          {/* 4. Task Monitor */}
          <Panel
            title="任务监控"
            icon={Activity}
            actions={
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="text-xs border border-gray-300 rounded px-2 py-1"
              >
                <option value="">全部状态</option>
                {Object.entries(TASK_STATUS_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
            }
          >
            {loading ? (
              <EmptyBlock text="加载中…" />
            ) : tasks.length === 0 ? (
              <EmptyBlock text="暂无 Agent 协作任务" />
            ) : (
              <div className="space-y-2 max-h-96 overflow-y-auto">
                {tasks.map((t) => (
                  <button
                    key={t.task_id}
                    onClick={() => selectTask(t)}
                    className={`w-full text-left border rounded-md p-2.5 hover:border-indigo-400 transition ${
                      selectedTask?.task_id === t.task_id
                        ? 'border-indigo-500 bg-indigo-50'
                        : 'border-gray-200'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-gray-800">
                        任务 #{t.task_id} · {t.capability || '-'}
                      </span>
                      <StatusTag status={t.status} />
                    </div>
                    <div className="text-xs text-gray-500 mt-1 flex items-center gap-3">
                      <span>Provider: {t.provider || '-'}</span>
                      <span className="flex items-center gap-1">
                        <Clock size={11} />
                        {t.created_at ? new Date(t.created_at).toLocaleString('zh-CN') : '-'}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Panel>

          {/* 3. Gate A Approval */}
          <Panel title={`Gate A 外发审批（待审 ${waitingGateA.length}）`} icon={ShieldCheck}>
            {waitingGateA.length === 0 ? (
              <EmptyBlock text="当前无待 Gate A 审批的任务" />
            ) : (
              <div className="space-y-2">
                {waitingGateA.map((t) => (
                  <div key={t.task_id} className="border border-amber-200 bg-amber-50 rounded-md p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">任务 #{t.task_id}</span>
                      <button
                        onClick={() => selectTask(t)}
                        className="text-xs px-2 py-1 rounded bg-amber-600 text-white hover:bg-amber-700"
                      >
                        审阅并审批
                      </button>
                    </div>
                    <div className="text-xs text-gray-600 mt-1">{t.task_instruction || t.capability}</div>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          {/* 7. Gate B Review */}
          <Panel title={`Gate B 结果审核（待审 ${waitingGateB.length}）`} icon={ShieldAlert}>
            {waitingGateB.length === 0 ? (
              <EmptyBlock text="当前无待 Gate B 审核的结果" />
            ) : (
              <div className="space-y-2">
                {waitingGateB.map((t) => (
                  <div key={t.task_id} className="border border-indigo-200 bg-indigo-50 rounded-md p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">任务 #{t.task_id} 结果</span>
                      <button
                        onClick={() => selectTask(t)}
                        className="text-xs px-2 py-1 rounded bg-indigo-600 text-white hover:bg-indigo-700"
                      >
                        预览并审核
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </div>

        <div>
          {/* 2. Context Package Review */}
          <Panel title="Context Package 审阅" icon={Package}>
            {!selectedTask ? (
              <EmptyBlock text="从左侧任务列表选择任务后显示" />
            ) : !contextPackage ? (
              <EmptyBlock text="Context Package 不可用或未加载" />
            ) : (
              <div className="text-sm space-y-2">
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="text-gray-500">Package ID</div>
                  <div className="font-mono">{contextPackage.context_package_id}</div>
                  <div className="text-gray-500">关联标书</div>
                  <div>{contextPackage.bid_id}</div>
                  <div className="text-gray-500">Content Hash</div>
                  <div className="font-mono truncate" title={contextPackage.content_hash}>
                    {(contextPackage.content_hash || '').slice(0, 16)}…
                  </div>
                </div>
                <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded p-2">
                  Gate A 红线：审批基于当前 content_hash；审批后内容变更将使审批自动失效。
                </div>
              </div>
            )}
          </Panel>

          {/* 5. Result Preview + 6. Validation Findings */}
          <Panel title="结果预览与验证发现" icon={Eye}>
            {!selectedTask ? (
              <EmptyBlock text="选择任务后显示" />
            ) : !taskResult ? (
              <EmptyBlock text="该任务尚未产生可预览的结果" />
            ) : (
              <div className="text-sm space-y-2">
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="text-gray-500">Result ID</div>
                  <div className="font-mono">{taskResult.result_id ?? '-'}</div>
                  <div className="text-gray-500">验证状态</div>
                  <div>
                    <StatusTag status={taskResult.validation_status || 'UNKNOWN'} />
                  </div>
                  <div className="text-gray-500">审核人</div>
                  <div>{taskResult.reviewed_by ?? '未审核'}</div>
                </div>
                {taskResult.validation_findings && (
                  <div className="mt-2">
                    <div className="text-xs font-medium text-gray-700 mb-1">验证发现：</div>
                    <pre className="text-xs bg-gray-50 border border-gray-200 rounded p-2 whitespace-pre-wrap max-h-40 overflow-y-auto">
                      {taskResult.validation_findings}
                    </pre>
                  </div>
                )}
              </div>
            )}
          </Panel>

          {/* 8. Actions */}
          <Panel title="操作" icon={Send}>
            {!selectedTask ? (
              <EmptyBlock text="选择任务后可执行操作" />
            ) : (
              <div className="flex flex-wrap gap-2">
                {selectedTask.status === 'WAITING_HUMAN_APPROVAL' && (
                  <button
                    onClick={approveGateA}
                    className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-amber-600 text-white hover:bg-amber-700"
                  >
                    <ShieldCheck size={14} /> Gate A 批准外发
                  </button>
                )}
                {selectedTask.status === 'APPROVED_FOR_DISPATCH' && (
                  <button
                    onClick={dispatchTask}
                    className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-blue-600 text-white hover:bg-blue-700"
                  >
                    <Send size={14} /> 派发任务
                  </button>
                )}
                {['QUEUED', 'RUNNING'].includes(selectedTask.status) && (
                  <button
                    onClick={cancelTask}
                    className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-rose-600 text-white hover:bg-rose-700"
                  >
                    <XCircle size={14} /> 取消任务
                  </button>
                )}
                {selectedTask.status === 'FAILED' && (
                  <button
                    onClick={retryTask}
                    className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-gray-600 text-white hover:bg-gray-700"
                  >
                    <RefreshCw size={14} /> 重试
                  </button>
                )}
                {selectedTask.status === 'WAITING_RESULT_REVIEW' && (
                  <>
                    <button
                      onClick={() => reviewGateB(true)}
                      className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-emerald-600 text-white hover:bg-emerald-700"
                    >
                      <CheckCircle size={14} /> Gate B 接受
                    </button>
                    <button
                      onClick={() => reviewGateB(false)}
                      className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-rose-600 text-white hover:bg-rose-700"
                    >
                      <XCircle size={14} /> Gate B 拒绝
                    </button>
                  </>
                )}
                {selectedTask.status === 'ACCEPTED' && (
                  <button
                    onClick={importDraft}
                    className="flex items-center gap-1 px-3 py-1.5 text-sm rounded-md bg-indigo-600 text-white hover:bg-indigo-700"
                  >
                    <Download size={14} /> 导入为 Draft
                  </button>
                )}
              </div>
            )}
            <div className="mt-3 text-xs text-gray-500 border-t border-gray-100 pt-2">
              红线：AI 推荐 ≠ 已批准；导入仅生成 Draft（草稿），需人工确认后方可进入正式业务数据。
            </div>
          </Panel>
        </div>
      </div>
    </div>
  )
}
