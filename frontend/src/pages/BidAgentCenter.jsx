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
  AlertTriangle,
  Settings,
  Play,
  Pause,
  RefreshCw,
  Clock
} from 'lucide-react'

export default function BidAgentCenter() {
  const [activeTab, setActiveTab] = useState('team')
  const [projectId, setProjectId] = useState('1')
  const [agents, setAgents] = useState([])
  const [tasks, setTasks] = useState([])
  const [executions, setExecutions] = useState([])
  const [risks, setRisks] = useState([])
  
  // Mock data for initial development
  const mockAgents = [
    {
      id: 1,
      name: 'Bid Commander Agent',
      type: 'commander',
      status: 'active',
      description: '项目整体规划、任务拆分与Agent调度',
      currentTask: '项目阶段1任务规划'
    },
    {
      id: 2,
      name: 'Tender Analysis Agent',
      type: 'tender',
      status: 'active',
      description: '招标文件解析、条款识别与风险发现',
      currentTask: '解析最新招标文件'
    },
    {
      id: 3,
      name: 'Score Strategy Agent',
      type: 'score',
      status: 'idle',
      description: '评分点分析、得分预测与策略生成',
      currentTask: ''
    },
    {
      id: 4,
      name: 'Solution Writer Agent',
      type: 'solution',
      status: 'idle',
      description: '方案章节生成、历史模板复用与评分项绑定',
      currentTask: ''
    },
    {
      id: 5,
      name: 'Product Selection Agent',
      type: 'product',
      status: 'active',
      description: '产品匹配、指标符合分析与成本影响',
      currentTask: '产品方案匹配分析'
    },
    {
      id: 6,
      name: 'Compliance Agent',
      type: 'compliance',
      status: 'active',
      description: '废标风险、合规检查与响应检查',
      currentTask: '招标文件合规检查'
    }
  ]
  
  const mockTasks = [
    {
      id: 1,
      name: '招标文件解析',
      status: 'completed',
      agentId: 2,
      priority: 'high',
      startTime: '2026-10-14 10:00',
      endTime: '2026-10-14 10:30'
    },
    {
      id: 2,
      name: '评分策略分析',
      status: 'in_progress',
      agentId: 3,
      priority: 'high',
      startTime: '2026-10-14 10:35'
    },
    {
      id: 3,
      name: '产品选型匹配',
      status: 'pending',
      agentId: 5,
      priority: 'medium',
      startTime: ''
    },
    {
      id: 4,
      name: '合规风险检查',
      status: 'pending',
      agentId: 6,
      priority: 'medium',
      startTime: ''
    },
    {
      id: 5,
      name: '方案章节生成',
      status: 'pending',
      agentId: 4,
      priority: 'low',
      startTime: ''
    }
  ]
  
  const mockExecutions = [
    {
      id: 1,
      agentId: 1,
      agentName: 'Bid Commander Agent',
      status: 'success',
      startTime: '2026-10-14 09:50',
      endTime: '2026-10-14 09:55',
      task: '项目初始化与任务规划',
      output: '项目阶段划分完成，共分为5个任务'
    },
    {
      id: 2,
      agentId: 2,
      agentName: 'Tender Analysis Agent',
      status: 'success',
      startTime: '2026-10-14 10:00',
      endTime: '2026-10-14 10:30',
      task: '招标文件解析',
      output: '解析出120条条款，发现3项风险点'
    }
  ]
  
  const mockRisks = [
    {
      id: 1,
      type: 'compliance',
      level: 'high',
      description: '招标文件第15条要求提供近3年财务报告，可能需要补充材料',
      relatedTask: '招标文件解析',
      suggestedAction: '检查历史项目是否有类似要求，提前准备材料'
    },
    {
      id: 2,
      type: 'time',
      level: 'medium',
      description: '投标截止时间距当前还有15天，时间紧张',
      relatedTask: '整体进度',
      suggestedAction: '优化任务执行顺序，并行处理高优先级任务'
    }
  ]
  
  useEffect(() => {
    loadMockData()
  }, [])
  
  const loadMockData = () => {
    setAgents(mockAgents)
    setTasks(mockTasks)
    setExecutions(mockExecutions)
    setRisks(mockRisks)
  }
  
  const getAgentIcon = (type) => {
    switch(type) {
      case 'commander':
        return <Brain className="h-5 w-5 text-purple-600" />
      case 'tender':
        return <FileText className="h-5 w-5 text-blue-600" />
      case 'score':
        return <BarChart className="h-5 w-5 text-green-600" />
      case 'solution':
        return <Book className="h-5 w-5 text-indigo-600" />
      case 'product':
        return <BarChart className="h-5 w-5 text-cyan-600" />
      case 'compliance':
        return <AlertTriangle className="h-5 w-5 text-orange-600" />
      default:
        return <Brain className="h-5 w-5 text-gray-600" />
    }
  }
  
  const getAgentBgColor = (type) => {
    switch(type) {
      case 'commander':
        return 'bg-purple-100'
      case 'tender':
        return 'bg-blue-100'
      case 'score':
        return 'bg-green-100'
      case 'solution':
        return 'bg-indigo-100'
      case 'product':
        return 'bg-cyan-100'
      case 'compliance':
        return 'bg-orange-100'
      default:
        return 'bg-gray-100'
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
      case 'failed':
        return 'bg-red-100 text-red-800'
      default:
        return 'bg-gray-100 text-gray-800'
    }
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
  
  const renderAgentTeam = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">投标 Agent 团队</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-transparent text-sm font-medium rounded-md shadow-sm text-white bg-indigo-600 hover:bg-indigo-700">
          <Plus className="h-4 w-4 mr-1" /> 注册 Agent
        </button>
      </div>
      
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {agents.map(agent => (
          <div key={agent.id} className="bg-white shadow rounded-lg p-4 border border-gray-200 hover:shadow-md transition-shadow">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center">
                <div className={`rounded-full p-2 mr-2 ${getAgentBgColor(agent.type)}`}>
                  {getAgentIcon(agent.type)}
                </div>
                <h4 className="text-md font-semibold text-gray-900">{agent.name}</h4>
              </div>
              <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getStatusColor(agent.status)}`}>
                {agent.status === 'active' ? '运行中' : agent.status === 'in_progress' ? '执行中' : '空闲'}
              </span>
            </div>
            
            <div className="mt-2 text-sm text-gray-600">
              {agent.description}
            </div>
            
            <div className="mt-3 flex justify-between items-center">
              <div className="text-xs text-gray-500">
                当前任务: {agent.currentTask || '空闲'}
              </div>
              <div className="flex space-x-1">
                <button className="text-indigo-600 hover:text-indigo-800 p-1">
                  <Settings className="h-4 w-4" />
                </button>
                <button className="text-green-600 hover:text-green-800 p-1">
                  <Play className="h-4 w-4" />
                </button>
                <button className="text-red-600 hover:text-red-800 p-1">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
  
  const renderCurrentTasks = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">当前任务队列</h3>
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
                  <div className="text-sm text-gray-500">
                    {agents.find(a => a.id === task.agentId)?.name || '未知Agent'}
                  </div>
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
                      {task.endTime || task.startTime}
                    </div>
                  ) : '未开始'}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                  <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                    执行
                  </button>
                  <button className="text-gray-600 hover:text-gray-900">
                    详情
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
  
  const renderExecutionHistory = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">Agent 执行历史</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
          <RefreshCw className="h-4 w-4 mr-1" /> 刷新
        </button>
      </div>
      
      <div className="space-y-4">
        {executions.map(execution => (
          <div key={execution.id} className="bg-white shadow rounded-lg p-4 border border-gray-200">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center">
                <div className={`rounded-full p-2 mr-2 ${getAgentBgColor(agents.find(a => a.id === execution.agentId)?.type)}`}>
                  {getAgentIcon(agents.find(a => a.id === execution.agentId)?.type)}
                </div>
                <div>
                  <h4 className="text-md font-semibold text-gray-900 ml-2">{execution.agentName}</h4>
                  <div className="text-sm text-gray-500">任务: {execution.task}</div>
                </div>
              </div>
              <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${execution.status === 'success' ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}`}>
                {execution.status === 'success' ? '成功' : '失败'}
              </span>
            </div>
            
            <div className="mt-2 text-sm text-gray-700">
              <p className="mb-1">执行时间: {execution.startTime} - {execution.endTime}</p>
              <p className="mb-1">输出结果: {execution.output}</p>
            </div>
            
            <div className="mt-3 flex justify-end">
              <button className="text-indigo-600 hover:text-indigo-800 px-3 py-1.5 rounded-md text-sm font-medium">
                查看详情
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
  
  const renderRiskCenter = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">风险中心</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-transparent text-sm font-medium rounded-md shadow-sm text-white bg-red-600 hover:bg-red-700">
          <AlertTriangle className="h-4 w-4 mr-1" /> 处理风险
        </button>
      </div>
      
      <div className="space-y-4">
        {risks.map(risk => (
          <div key={risk.id} className={`bg-white shadow rounded-lg p-4 border ${
            risk.level === 'high' ? 'border-red-200' : 'border-yellow-200'
          }`}>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center">
                <AlertTriangle className={`h-5 w-5 mr-2 ${risk.level === 'high' ? 'text-red-500' : 'text-yellow-500'}`} />
                <h4 className="text-md font-semibold text-gray-900">
                  {risk.level === 'high' ? '高风险' : '中风险'}: {risk.type === 'compliance' ? '合规风险' : '时间风险'}
                </h4>
              </div>
              <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${
                risk.level === 'high' ? 'bg-red-100 text-red-800' : 'bg-yellow-100 text-yellow-800'
              }`}>
                {risk.level === 'high' ? '高' : '中'}
              </span>
            </div>
            
            <div className="mt-2 text-sm text-gray-700">
              <p className="mb-1"><span className="font-medium">描述:</span> {risk.description}</p>
              <p className="mb-1"><span className="font-medium">关联任务:</span> {risk.relatedTask}</p>
              <p className="mb-1"><span className="font-medium">建议:</span> {risk.suggestedAction}</p>
            </div>
            
            <div className="mt-3 flex justify-end space-x-2">
              <button className="text-indigo-600 hover:text-indigo-800 px-3 py-1.5 rounded-md text-sm font-medium">
                忽略
              </button>
              <button className="bg-indigo-600 hover:bg-indigo-700 text-white px-3 py-1.5 rounded-md text-sm font-medium">
                处理
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
  
  const renderReviewCenter = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">审核中心</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-transparent text-sm font-medium rounded-md shadow-sm text-white bg-green-600 hover:bg-green-700">
          <CheckCircle className="h-4 w-4 mr-1" /> 批量审核
        </button>
      </div>
      
      <div className="bg-white shadow rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">任务名称</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Agent</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">生成时间</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">状态</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            <tr>
              <td className="px-6 py-4 whitespace-nowrap">
                <div className="text-sm font-medium text-gray-900">招标文件解析报告</div>
              </td>
              <td className="px-6 py-4 whitespace-nowrap">
                <div className="text-sm text-gray-500">Tender Analysis Agent</div>
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">2026-10-14 10:30</td>
              <td className="px-6 py-4 whitespace-nowrap">
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-yellow-100 text-yellow-800">
                  待审核
                </span>
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                  查看
                </button>
                <button className="text-green-600 hover:text-green-800 mr-3">
                  通过
                </button>
                <button className="text-red-600 hover:text-red-800">
                  驳回
                </button>
              </td>
            </tr>
            <tr>
              <td className="px-6 py-4 whitespace-nowrap">
                <div className="text-sm font-medium text-gray-900">评分策略分析结果</div>
              </td>
              <td className="px-6 py-4 whitespace-nowrap">
                <div className="text-sm text-gray-500">Score Strategy Agent</div>
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">2026-10-14 11:30</td>
              <td className="px-6 py-4 whitespace-nowrap">
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-yellow-100 text-yellow-800">
                  待审核
                </span>
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                  查看
                </button>
                <button className="text-green-600 hover:text-green-800 mr-3">
                  通过
                </button>
                <button className="text-red-600 hover:text-red-800">
                  驳回
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  )
  
  const renderExecutionFlow = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">Agent 执行流程图</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
          <RefreshCw className="h-4 w-4 mr-1" /> 刷新
        </button>
      </div>
      
      <div className="bg-white shadow rounded-lg p-6">
        <div className="relative">
          <div className="flex items-center justify-between mb-8">
            <div className="text-center">
              <div className="w-16 h-16 bg-purple-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <Brain className="h-8 w-8 text-purple-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">项目规划</div>
            </div>
            <div className="flex-1 border-t-2 border-gray-300 mx-4 mt-8"></div>
            <div className="text-center">
              <div className="w-16 h-16 bg-blue-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <FileText className="h-8 w-8 text-blue-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">招标文件解析</div>
            </div>
            <div className="flex-1 border-t-2 border-gray-300 mx-4 mt-8"></div>
            <div className="text-center">
              <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <BarChart className="h-8 w-8 text-green-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">评分策略分析</div>
            </div>
          </div>
          
          <div className="flex items-center justify-between">
            <div className="text-center">
              <div className="w-16 h-16 bg-indigo-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <Book className="h-8 w-8 text-indigo-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">方案生成</div>
            </div>
            <div className="flex-1 border-t-2 border-gray-300 mx-4 mt-8"></div>
            <div className="text-center">
              <div className="w-16 h-16 bg-cyan-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <BarChart className="h-8 w-8 text-cyan-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">产品选型</div>
            </div>
            <div className="flex-1 border-t-2 border-gray-300 mx-4 mt-8"></div>
            <div className="text-center">
              <div className="w-16 h-16 bg-orange-100 rounded-full flex items-center justify-center mx-auto mb-2">
                <AlertTriangle className="h-8 w-8 text-orange-600" />
              </div>
              <div className="text-sm font-medium text-gray-900">合规检查</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
  
  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between mb-6">
          <h1 className="text-2xl font-bold text-gray-900">投标 Agent 协同作战中心</h1>
          <div className="flex space-x-2">
            <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
              <Filter className="h-4 w-4 mr-1" /> 筛选
            </button>
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
              <Plus className="h-4 w-4 mr-1" /> 新建任务
            </button>
          </div>
        </div>
        
        <div className="border-b border-gray-200">
          <nav className="-mb-px flex space-x-8">
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'team' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('team')}
            >
              Agent团队
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'tasks' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('tasks')}
            >
              当前任务
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'flow' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('flow')}
            >
              执行流程图
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'risks' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('risks')}
            >
              风险中心
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'reviews' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('reviews')}
            >
              审核中心
            </button>
          </nav>
        </div>
      </div>
    </div>
  )
}