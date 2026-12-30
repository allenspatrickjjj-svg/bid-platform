import React, { useState, useEffect } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api.js'
import { useProjectScope } from '../hooks/useProjectScope'
import { 
  Book, 
  CheckCircle, 
  XCircle, 
  FileText, 
  BarChart, 
  Brain, 
  Search, 
  Plus, 
  Filter, 
  Edit, 
  Trash2, 
  Settings,
  Play,
  RefreshCw,
  Clock,
  AlertTriangle,
  CheckSquare
} from 'lucide-react'

export default function ProposalCenter() {
  const [activeTab, setActiveTab] = useState('tasks')
  // 项目上下文统一：以路由 :projectId 为唯一来源，写回 projectStore；
  // 原先硬编码 '1' 会让任意项目页都显示/查询 1 号项目。
  const { projectId: routeProjectId } = useParams()
  const { projectId: scopedId } = useProjectScope(Number(routeProjectId) || undefined)
  const projectId = String(scopedId ?? routeProjectId ?? '')
  const [tasks, setTasks] = useState([])
  const [executionHistory, setExecutionHistory] = useState([])
  const [draftResults, setDraftResults] = useState([])
  const [qualityReports, setQualityReports] = useState([])
  const [reviews, setReviews] = useState([])
  // 未接入任何 WorkBuddy 健康探测端点时不得声称「已连接」——默认未接入（诚实）。
  const [workbuddyStatus, setWorkbuddyStatus] = useState('disconnected') // connected, connecting, disconnected, mock
  const [plans, setPlans] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  
  // 真实数据来源：canonical 方案生成（/api/proposal-generation/*）。
  // 原实现在此处定义 5 组写死的 mock 业务数据并直接灌进 state
  // （任务/执行历史/草稿结果/质量报告/评审），向用户展示完全虚构的内容 ——
  // 正式使用属伪造数据，已全部移除：无数据即显示空态。
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    api
      .get('/api/proposal-generation/plans')
      .then((rows) => {
        if (cancelled) return
        const list = Array.isArray(rows) ? rows : []
        setPlans(list)
        // 任务视图以方案计划为权威来源（计划即一条生成任务）
        setTasks(
          list.map((p) => ({
            id: p.plan_id,
            name: `方案计划 #${p.plan_id}`,
            status: p.status,
            agent: p.generation_strategy === 'internal' ? '内部生成' : '外部 Agent',
            priority: 'medium',
            startTime: (p.created_at || '').replace('T', ' ').slice(0, 16),
            endTime: '',
          })),
        )
        // 执行历史 / 草稿结果 / 评审：canonical 侧尚无对应列表端点，
        // 置空（诚实空态），绝不回填 mock。
        setExecutionHistory([])
        setDraftResults([])
        setReviews([])
        // 质量报告取首个计划的质量端点
        if (list.length > 0) {
          return api.get(`/api/proposal-generation/plans/${list[0].plan_id}/quality`)
        }
        return null
      })
      .then((q) => {
        if (cancelled) return
        setQualityReports(q ? [q] : [])
      })
      .catch((e) => {
        if (cancelled) return
        setPlans([])
        setTasks([])
        setExecutionHistory([])
        setDraftResults([])
        setQualityReports([])
        setReviews([])
        setError(e instanceof Error ? e.message : '加载失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  
  
  const getPriorityColor = (priority) => {
    switch(priority) {
      case 'high':
        return 'text-red-600'
      case 'medium':
        return 'text-yellow-600'
      case 'low':
        return 'text-green-600'
      default:
        return 'text-gray-600'
    }
  }
  
  const getStatusColor = (status) => {
    switch(status) {
      case 'active':
        return 'bg-green-100 text-green-800'
      case 'idle':
        return 'bg-gray-100 text-gray-800'
      case 'pending':
        return 'bg-yellow-100 text-yellow-800'
      case 'in_progress':
        return 'bg-blue-100 text-blue-800'
      case 'completed':
        return 'bg-indigo-100 text-indigo-800'
      case 'draft':
        return 'bg-purple-100 text-purple-800'
      default:
        return 'bg-gray-100 text-gray-800'
    }
  }
  
  const renderTaskList = () => (
    <div className="space-y-4">
      {/* 说明：本页原实现只定义了 renderTaskList，主组件**从未 return 任何 JSX**
          （且 useEfect 灌的是写死 mock），因此整页长期渲染为空 —— 属未完工残留。
          现补齐顶层渲染：真实方案计划 + 诚实空态。 */}
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">方案编制任务列表</h3>
        <div className="flex space-x-2">
          <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Plus className="h-4 w-4 mr-1" /> 新建任务
          </button>
        </div>
      </div>
      
      <div className="bg-white shadow rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">任务名称</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Agent</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">优先级</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">状态</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">时间</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            {tasks.map(task => (
              <tr key={task.id}>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{task.name}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm text-gray-500">{task.agent}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getPriorityColor(task.priority) === 'text-red-600' ? 'bg-red-100 text-red-800' : getPriorityColor(task.priority) === 'text-yellow-600' ? 'bg-yellow-100 text-yellow-800' : 'bg-green-100 text-green-800'}`}>
                    {task.priority === 'high' ? '高' : task.priority === 'medium' ? '中' : '低'}
                  </span>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getStatusColor(task.status)}`}>
                    {task.status === 'completed' ? '已完成' : task.status === 'in_progress' ? '执行中' : task.status === 'pending' ? '待执行' : task.status}
                  </span>
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                  {task.status !== 'pending' ? (
                    <div className="flex items-center">
                      <Clock className="h-4 w-4 mr-1 text-gray-400" />
                      {task.endTime ? `${task.startTime} - ${task.endTime}` : task.startTime}
                    </div>
                  ) : '未开始'}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                  <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="text-indigo-600 hover:text-indigo-800 mr-3">
                    执行
                  </button>
                  <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="text-gray-600 hover:text-gray-900 mr-3">
                    详情
                  </button>
                  <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="text-red-600 hover:text-red-800">
                    取消
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
  
  const renderAgentExecutionStatus = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">Agent 执行状态</h3>
        <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
          <RefreshCw className="h-4 w-4 mr-1" /> 刷新
        </button>
      </div>
      
      <div className="bg-white shadow rounded-lg p-4">
        <div className="space-y-4">
          {executionHistory.map(execution => (
            <div key={execution.id} className="flex items-center justify-between p-3 border border-gray-200 rounded-lg">
              <div className="flex items-center">
                <div className={`rounded-full p-2 mr-2 ${execution.status === 'success' ? 'bg-green-100' : 'bg-red-100'}`}>
                  {execution.status === 'success' ? (
                    <CheckCircle className="h-5 w-5 text-green-600" />
                  ) : (
                    <XCircle className="h-5 w-5 text-red-600" />
                  )}
                </div>
                <div>
                  <h4 className="text-md font-semibold text-gray-900">{execution.agent}</h4>
                  <div className="text-sm text-gray-500">任务: {execution.output}</div>
                </div>
              </div>
              <div className="text-sm text-gray-500">
                {execution.startTime} - {execution.endTime}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
  
  const renderWorkBuddyConnection = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">WorkBuddy 连接状态</h3>
        <div className="flex space-x-2">
          <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Settings className="h-4 w-4 mr-1" /> 配置
          </button>
          {workbuddyStatus === 'connected' ? (
            <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-green-600 hover:bg-green-700">
              <CheckCircle className="h-4 w-4 mr-1" /> 已连接
            </button>
          ) : workbuddyStatus === 'disconnected' ? (
            <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-red-600 hover:bg-red-700">
              <XCircle className="h-4 w-4 mr-1" /> 未连接
            </button>
          ) : workbuddyStatus === 'mock' ? (
            <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-purple-600 hover:bg-purple-700">
              <Brain className="h-4 w-4 mr-1" /> Mock 模式
            </button>
          ) : (
            <button disabled title="功能待接入：该按钮尚未绑定业务动作，已禁用以免误以为可用" className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-yellow-600 hover:bg-yellow-700">
              <RefreshCw className="h-4 w-4 mr-1" /> 连接中
            </button>
          )}
        </div>
      </div>
      
      <div className="bg-white shadow rounded-lg p-4">
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center">
              <div className="w-3 h-3 rounded-full bg-green-500 mr-3"></div>
              <span className="text-sm font-medium text-gray-900">连接状态: {workbuddyStatus === 'connected' ? '已连接' : workbuddyStatus === 'disconnected' ? '未连接' : workbuddyStatus === 'mock' ? 'Mock 模式' : '连接中'}</span>
            </div>
          </div>
          <div className="flex items-center justify-between">
            <div className="flex items-center">
              <div className="w-3 h-3 rounded-full bg-blue-500 mr-3"></div>
              <span className="text-sm font-medium text-gray-900">模式: {workbuddyStatus === 'mock' ? '模拟模式' : '实时模式'}</span>
            </div>
          </div>
          <div className="flex items-center justify-between">
            <div className="flex items-center">
              <div className="w-3 h-3 rounded-full bg-purple-500 mr-3"></div>
              <span className="text-sm font-medium text-gray-900">API 版本: v1.0</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  )

  // 顶层渲染（原实现缺失，导致整页空白）
  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 px-4">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold text-gray-900">方案中心</h1>
            <p className="text-sm text-gray-500 mt-1">
              数据来自 canonical 方案生成服务（/api/proposal-generation）· 项目 #{projectId}
            </p>
          </div>
        </div>

        {loading && (
          <div className="bg-white shadow rounded-lg p-6 text-sm text-gray-500">加载中…</div>
        )}

        {!loading && error && (
          <div className="bg-white shadow rounded-lg p-6 text-sm text-red-600">
            加载失败：{error}
          </div>
        )}

        {!loading && !error && tasks.length === 0 && (
          <div className="bg-white shadow rounded-lg p-6">
            <h3 className="text-lg font-semibold text-gray-900 mb-2">方案生成任务</h3>
            <p className="text-sm text-gray-500">
              暂无方案生成计划。方案计划需由「方案生成工作台」发起，AI 不得自行创建或伪造。
            </p>
          </div>
        )}

        {!loading && !error && tasks.length > 0 && (
          <>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
              <div className="bg-white shadow rounded-lg p-4">
                <div className="text-sm text-gray-500">方案计划数</div>
                <div className="text-2xl font-bold text-indigo-600">{tasks.length}</div>
              </div>
              <div className="bg-white shadow rounded-lg p-4">
                <div className="text-sm text-gray-500">就绪（READY）</div>
                <div className="text-2xl font-bold text-green-600">
                  {plans.filter((p) => p.status === 'READY').length}
                </div>
              </div>
              <div className="bg-white shadow rounded-lg p-4">
                <div className="text-sm text-gray-500">质量报告</div>
                <div className="text-2xl font-bold text-purple-600">{qualityReports.length}</div>
              </div>
            </div>

            <div className="bg-white shadow rounded-lg overflow-hidden">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">计划</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">策略</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">状态</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">版本</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">创建时间</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-200">
                  {plans.map((p) => (
                    <tr key={p.plan_id}>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                        #{p.plan_id} · 招标 {p.bid_id}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                        {p.generation_strategy === 'internal' ? '内部生成' : '外部 Agent'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-green-100 text-green-800">
                          {p.status}
                        </span>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">v{p.version}</td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                        {(p.created_at || '').replace('T', ' ').slice(0, 16)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
