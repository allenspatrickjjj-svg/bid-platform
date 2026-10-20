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
  DollarSign,
  Target,
  Percent,
  TrendingUp,
  TrendingDown,
  Clock as ClockIcon
} from 'lucide-react'

/**
 * AI投标成本报价智能分析系统 V1.0
 * AI_GENERATED | DRAFT_ONLY | HUMAN_REVIEW_REQUIRED
 *
 * 安全边界：
 * - 仅前端UI展示，无后端/API/数据库变更
 * - 使用模拟数据，不生成真实报价
 * - 所有功能仅作为草案，需人工审核
 * - 不执行最终投标报价操作
 */
export default function PricingCenter() {
  const [activeTab, setActiveTab] = useState('pricing-analysis')
  const [projectId, setProjectId] = useState('1')
  const [pricingData, setPricingData] = useState([])
  const [costModels, setCostModels] = useState([])
  const [historicalQuotes, setHistoricalQuotes] = useState([])
  const [competitiveAnalysis, setCompetitiveAnalysis] = useState([])
  const [riskChecks, setRiskChecks] = useState([])
  const [reviews, setReviews] = useState([])

  // Mock data for initial development (AI_GENERATED)
  const mockPricingData = [
    {
      id: 1,
      itemId: 'ITEM-001',
      itemName: '网络交换机',
      quantity: 2,
      unitPrice: 15000,
      totalPrice: 30000,
      costBreakdown: {
        hardwareCost: 26000,
        installationCost: 3000,
        maintenanceCost: 1000,
        profitMargin: 5000
      },
      margin: 16.7,
      status: 'draft',
      lastUpdated: '2026-10-14 14:30'
    },
    {
      id: 2,
      itemId: 'ITEM-002',
      itemName: '服务器',
      quantity: 1,
      unitPrice: 45000,
      totalPrice: 45000,
      costBreakdown: {
        hardwareCost: 38000,
        installationCost: 5000,
        maintenanceCost: 2000,
        profitMargin: 8000
      },
      margin: 17.8,
      status: 'pending',
      lastUpdated: '2026-10-14 15:00'
    }
  ]

  const mockCostModels = [
    {
      id: 1,
      name: '标准硬件成本模型',
      type: 'hardware',
      baseRate: 100,
      markupPercentage: 15,
      laborRate: 50,
      materialCostMultiplier: 1.2,
      applicableCategories: ['交换机', '路由器', '服务器'],
      status: 'active',
      lastModified: '2026-09-20'
    },
    {
      id: 2,
      name: '软件授权成本模型',
      type: 'software',
      baseRate: 80,
      markupPercentage: 20,
      laborRate: 60,
      materialCostMultiplier: 1.1,
      applicableCategories: ['软件', '授权', '服务'],
      status: 'active',
      lastModified: '2026-09-25'
    }
  ]

  const mockHistoricalQuotes = [
    {
      id: 1,
      quoteYear: '2025',
      customer: '某科技公司',
      projectValue: 1500000,
      bidWinRate: 0.65,
      overallMargin: 18.5,
      notes: '项目利润率较高，成本控制良好',
      confidenceScore: 90,
      relatedProject: '园区网络建设'
    },
    {
      id: 2,
      quoteYear: '2024',
      customer: '某政府机构',
      projectValue: 2200000,
      bidWinRate: 0.45,
      overallMargin: 15.2,
      notes: '竞争激烈，利润率较低',
      confidenceScore: 85,
      relatedProject: '数据中心建设'
    }
  ]

  const mockCompetitiveAnalysis = [
    {
      id: 1,
      itemName: '网络交换机',
      ourPrice: 15000,
      competitorA: 14800,
      competitorB: 15500,
      competitorC: 14500,
      ourMargin: 16.7,
      competitorAMargin: 15.2,
      competitorBMargin: 18.3,
      competitorCMargin: 14.0,
      priceGap: 200,
      position: 'middle' // lower, middle, higher
    },
    {
      id: 2,
      itemName: '服务器',
      ourPrice: 45000,
      competitorA: 44500,
      competitorB: 46000,
      competitorC: 43800,
      ourMargin: 17.8,
      competitorAMargin: 16.8,
      competitorBMargin: 19.6,
      competitorCMargin: 15.5,
      priceGap: 500,
      position: 'higher'
    }
  ]

  const mockRiskChecks = [
    {
      id: 1,
      itemName: '网络交换机',
      riskType: 'price_competitive',
      riskLevel: 'medium',
      description: '竞争对手C报价更低，价格竞争力不足',
      impact: '可能降低中标概率约10%',
      recommendation: '建议调整报价策略，维持合理利润空间'
    },
    {
      id: 2,
      itemName: '服务器',
      riskType: 'margin',
      riskLevel: 'low',
      description: '当前利润率符合项目要求',
      impact: '无重大风险',
      recommendation: '继续维持当前成本结构'
    },
    {
      id: 3,
      itemName: '整体报价',
      riskType: 'strategy',
      riskLevel: 'high',
      description: '总成本估算可能偏低',
      impact: '可能导致项目亏损',
      recommendation: '建议进行全面成本重算和验证'
    }
  ]

  const mockReviews = [
    {
      id: 1,
      quoteId: 1,
      status: 'pending',
      reviewer: '财务审核',
      submittedAt: '2026-10-14 15:30',
      comments: '',
      requestedChanges: []
    },
    {
      id: 2,
      quoteId: 2,
      status: 'pending',
      reviewer: '技术审核',
      submittedAt: '2026-10-14 16:00',
      comments: '',
      requestedChanges: []
    }
  ]

  useEffect(() => {
    loadMockData()
  }, [])

  const loadMockData = () => {
    setPricingData(mockPricingData)
    setCostModels(mockCostModels)
    setHistoricalQuotes(mockHistoricalQuotes)
    setCompetitiveAnalysis(mockCompetitiveAnalysis)
    setRiskChecks(mockRiskChecks)
    setReviews(mockReviews)
  }

  const getRiskLevelColor = (level) => {
    switch(level) {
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
      case 'draft':
        return 'bg-purple-100 text-purple-800'
      case 'pending':
        return 'bg-yellow-100 text-yellow-800'
      case 'under_review':
        return 'bg-blue-100 text-blue-800'
      case 'approved':
        return 'bg-green-100 text-green-800'
      case 'rejected':
        return 'bg-red-100 text-red-800'
      default:
        return 'bg-gray-100 text-gray-800'
    }
  }

  const getPositionColor = (position) => {
    switch(position) {
      case 'lower':
        return 'text-green-600'
      case 'middle':
        return 'text-yellow-600'
      case 'higher':
        return 'text-red-600'
      default:
        return 'text-gray-600'
    }
  }

  const renderPricingAnalysis = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">报价分析</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Plus className="h-4 w-4 mr-1" /> 新增报价项
          </button>
        </div>
      </div>

      <div className="bg-white shadow rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">产品名称</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">数量</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">单价(元)</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">总价(元)</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">利润率</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">状态</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            {pricingData.map(item => (
              <tr key={item.id}>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{item.itemName}</div>
                  <div className="text-sm text-gray-500">{item.itemId}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm text-gray-900">{item.quantity}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">¥{item.unitPrice.toLocaleString()}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">¥{item.totalPrice.toLocaleString()}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className={`text-sm ${item.margin >= 15 ? 'text-green-600' : item.margin >= 10 ? 'text-yellow-600' : 'text-red-600'}`}>
                    {item.margin}%
                  </div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getStatusColor(item.status)}`}>
                    {item.status === 'draft' ? '草稿' : item.status === 'pending' ? '待审核' : item.status === 'approved' ? '已批准' : item.status}
                  </span>
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                  <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                    详情
                  </button>
                  <button className="text-gray-600 hover:text-gray-900 mr-3">
                    编辑
                  </button>
                  <button className="text-red-600 hover:text-red-900">
                    删除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )

  const renderCostModel = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">成本模型管理</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Plus className="h-4 w-4 mr-1" /> 新建模型
          </button>
        </div>
      </div>

      <div className="bg-white shadow rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">模型名称</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">类型</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">基准费率</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">利润率(%)</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">适用类别</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">状态</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            {costModels.map(model => (
              <tr key={model.id}>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{model.name}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm text-gray-500">{model.type === 'hardware' ? '硬件' : '软件'}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{model.baseRate}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{model.markupPercentage}%</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm text-gray-500">{model.applicableCategories.join(', ')}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${model.status === 'active' ? 'bg-green-100 text-green-800' : 'bg-gray-100 text-gray-800'}`}>
                    {model.status === 'active' ? '活跃' : '非活跃'}
                  </span>
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                  <button className="text-indigo-600 hover:text-indigo-800 mr-3">
                    详情
                  </button>
                  <button className="text-gray-600 hover:text-gray-900 mr-3">
                    编辑
                  </button>
                  <button className="text-red-600 hover:text-red-900">
                    删除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 sm:px-6 lg:px-8">
        <div className="px-4 py-6 sm:px-0">
          <div className="border-b border-gray-200">
            <nav className="-mb-px flex space-x-8">
              <button
                onClick={() => setActiveTab('pricing-analysis')}
                className={`
                  ${activeTab === 'pricing-analysis' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                报价分析
              </button>
              <button
                onClick={() => setActiveTab('cost-model')}
                className={`
                  ${activeTab === 'cost-model' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                成本模型
              </button>
              <button
                onClick={() => setActiveTab('historical-quotes')}
                className={`
                  ${activeTab === 'historical-quotes' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                历史报价
              </button>
              <button
                onClick={() => setActiveTab('competitive-analysis')}
                className={`
                  ${activeTab === 'competitive-analysis' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                竞争分析
              </button>
              <button
                onClick={() => setActiveTab('risk-check')}
                className={`
                  ${activeTab === 'risk-check' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                风险检查
              </button>
              <button
                onClick={() => setActiveTab('review-center')}
                className={`
                  ${activeTab === 'review-center' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}
                  whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm
                `}
              >
                审核中心
              </button>
            </nav>
          </div>

          <div className="mt-6">
            {activeTab === 'pricing-analysis' && renderPricingAnalysis()}
            {activeTab === 'cost-model' && renderCostModel()}
            {activeTab === 'historical-quotes' && (
              <div className="space-y-4">
                <div className="bg-white shadow rounded-lg p-6">
                  <h3 className="text-lg font-semibold text-gray-900 mb-4">历史报价分析</h3>
                  <div className="text-sm text-gray-500">历史报价模块内容（AI_GENERATED | DRAFT_ONLY）</div>
                </div>
              </div>
            )}
            {activeTab === 'competitive-analysis' && (
              <div className="space-y-4">
                <div className="bg-white shadow rounded-lg p-6">
                  <h3 className="text-lg font-semibold text-gray-900 mb-4">竞争分析</h3>
                  <div className="text-sm text-gray-500">竞争分析模块内容（AI_GENERATED | DRAFT_ONLY）</div>
                </div>
              </div>
            )}
            {activeTab === 'risk-check' && (
              <div className="space-y-4">
                <div className="bg-white shadow rounded-lg p-6">
                  <h3 className="text-lg font-semibold text-gray-900 mb-4">风险检查</h3>
                  <div className="text-sm text-gray-500">风险检查模块内容（AI_GENERATED | DRAFT_ONLY）</div>
                </div>
              </div>
            )}
            {activeTab === 'review-center' && (
              <div className="space-y-4">
                <div className="bg-white shadow rounded-lg p-6">
                  <h3 className="text-lg font-semibold text-gray-900 mb-4">审核中心</h3>
                  <div className="text-sm text-gray-500">审核中心模块内容（AI_GENERATED | DRAFT_ONLY）</div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}