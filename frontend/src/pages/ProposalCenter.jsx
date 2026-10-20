import React, { useState, useEffect } from 'react'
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
  const [projectId, setProjectId] = useState('1')
  const [tasks, setTasks] = useState([])
  const [executionHistory, setExecutionHistory] = useState([])
  const [draftResults, setDraftResults] = useState([])
  const [qualityReports, setQualityReports] = useState([])
  const [reviews, setReviews] = useState([])
  const [workbuddyStatus, setWorkbuddyStatus] = useState('connected') // connected, connecting, disconnected, mock
  
  // Mock data for initial development
  const mockTasks = [
    {
      id: 1,
      name: '招标文件解析',
      status: 'completed',
      agent: 'Tender Analysis Agent',
      priority: 'high',
      startTime: '2026-10-14 10:00',
      endTime: '2026-10-14 10:30'
    },
    {
      id: 2,
      name: '评分策略分析',
      status: 'completed',
      agent: 'Score Strategy Agent',
      priority: 'high',
      startTime: '2026-10-14 10:35',
      endTime: '2026-10-14 11:00'
    },
    {
      id: 3,
      name: '方案章节生成',
      status: 'in_progress',
      agent: 'Solution Writer Agent',
      priority: 'high',
      startTime: '2026-10-14 11:05'
    },
    {
      id: 4,
      name: '产品选型匹配',
      status: 'pending',
      agent: 'Product Selection Agent',
      priority: 'medium'
    },
    {
      id: 5,
      name: '合规风险检查',
      status: 'pending',
      agent: 'Compliance Agent',
      priority: 'medium'
    }
  ]
  
  const mockExecutionHistory = [
    {
      id: 1,
      taskId: 1,
      agent: 'Bid Commander Agent',
      status: 'success',
      startTime: '2026-10-14 09:50',
      endTime: '2026-10-14 09:55',
      output: '项目阶段划分完成，共分为5个任务'
    },
    {
      id: 2,
      taskId: 2,
      agent: 'Tender Analysis Agent',
      status: 'success',
      startTime: '2026-10-14 10:00',
      endTime: '2026-10-14 10:30',
      output: '解析出120条条款，发现3项风险点'
    },
    {
      id: 3,
      taskId: 3,
      agent: 'Score Strategy Agent',
      status: 'success',
      startTime: '2026-10-14 10:35',
      endTime: '2026-10-14 11:00',
      output: '评分策略分析完成，得分预测为85分'
    }
  ]
  
  const mockDraftResults = [
    {
      id: 1,
      taskId: 3,
      chapter: '技术方案',
      status: 'draft',
      progress: 65,
      contentPreview: '本项目采用微服务架构，基于低代码平台构建...',
      evidenceCount: 12,
      relatedCases: ['智慧园区综合管控平台']
    },
    {
      id: 2,
      taskId: 3,
      chapter: '商务方案',
      status: 'pending',
      progress: 0,
      evidenceCount: 0,
      relatedCases: []
    }
  ]
  
  const mockQualityReports = [
    {
      id: 1,
      taskId: 3,
      status: 'pending',
      scoreCoverage: 85,
      indicatorResponse: 90,
      requirementCoverage: 80,
      knowledgeIntegrity: 95,
      forbiddenItems: 0,
      suggestions: '建议补充3项评分点的详细论证'
    }
  ]
  
  const mockReviews = [
    {
      id: 1,
      draftId: 1,
      status: 'pending',
      submittedAt: '2026-10-14 11:05',
      reviewer: '项目经理',
      comments: ''
    }
  ]
  
  useEffect(() => {
    loadMockData()
  }, [])
  
  const loadMockData = () => {
    setTasks(mockTasks)
    setExecutionHistory(mockExecutionHistory)
    setDraftResults(mockDraftResults)
    setQualityReports(mockQualityReports)
    setReviews(mockReviews)
  }
  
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
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">方案编制任务列表</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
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
                  <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                    执行
                  </button>
                  <button className="text-gray-600 hover:text-gray-900 mr-3">
                    详情
                  </button>
                  <button className="text-red-600 hover:text-red-800">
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
        <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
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
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Settings className="h-4 w-4 mr-1" /> 配置
          </button>
          {workbuddyStatus === 'connected' ? (
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-green-600 hover:bg-green-700">
              <CheckCircle className="h-4 w-4 mr-1" /> 已连接
            </button>
          ) : workbuddyStatus === 'disconnected' ? (
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-red-600 hover:bg-red-700">
              <XCircle className="h-4 w-4 mr-1" /> 未连接
            </button>
          ) : workbuddyStatus === 'mock' ? (
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-purple-600 hover:bg-purple-700">
              <Brain className="h-4 w-4 mr-1" /> Mock 模式
            </button>
          ) : (
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-yellow-600 hover:bg-yellow-700">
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
}
