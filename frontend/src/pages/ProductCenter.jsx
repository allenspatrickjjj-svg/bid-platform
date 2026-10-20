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
  Compare,
  DollarSign,
  Target
} from 'lucide-react'

export default function ProductCenter() {
  const [activeTab, setActiveTab] = useState('inventory')
  const [projectId, setProjectId] = useState('1')
  const [products, setProducts] = useState([])
  const [sourcingTasks, setSourcingTasks] = useState([])
  const [comparisonResults, setComparisonResults] = useState([])
  const [costAnalysis, setCostAnalysis] = useState([])
  const [complianceMatrix, setComplianceMatrix] = useState([])
  const [searchResults, setSearchResults] = useState([])
  
  // Mock data for initial development
  const mockProducts = [
    {
      id: 1,
      productId: 'PROD-001',
      brand: '华为',
      model: 'CE6881',
      manufacturer: '华为技术有限公司',
      category: '交换机',
      specifications: {
        '接口数量': '48x10G SFP+',
        '交换容量': '2.56 Tbps',
        '转发性能': '1.26 Bps',
        '功率': '400W'
      },
      certifications: ['ISO27001', 'CE', 'ROHS'],
      applications: ['数据中心', '园区网', '云计算'],
      estimatedCost: 15000,
      confidenceScore: 95,
      evidenceSource: '华为官方资料'
    },
    {
      id: 2,
      productId: 'PROD-002',
      brand: '新华三',
      model: 'S5560',
      manufacturer: '新华三技术有限公司',
      category: '交换机',
      specifications: {
        '接口数量': '48x10G SFP+',
        '交换容量': '2.4 Tbps',
        '转发性能': '1.2 Bps',
        '功率': '380W'
      },
      certifications: ['ISO27001', 'CE', 'ROHS'],
      applications: ['数据中心', '园区网'],
      estimatedCost: 14500,
      confidenceScore: 92,
      evidenceSource: '新华三官方资料'
    },
    {
      id: 3,
      productId: 'PROD-003',
      brand: '思科',
      model: 'Nexus 9300',
      manufacturer: '思科系统公司',
      category: '交换机',
      specifications: {
        '接口数量': '48x10G SFP+',
        '交换容量': '3.2 Tbps',
        '转发性能': '1.6 Bps',
        '功率': '450W'
      },
      certifications: ['ISO27001', 'CE', 'FCC'],
      applications: ['数据中心', '云计算', '金融'],
      estimatedCost: 18000,
      confidenceScore: 98,
      evidenceSource: '思科官方资料'
    }
  ]
  
  const mockSourcingTasks = [
    {
      id: 1,
      name: '交换机产品寻源',
      status: 'in_progress',
      priority: 'high',
      targetSpec: '48x10G交换机，交换容量≥2.5Tbps',
      assignedTo: 'Product Selection Agent',
      startTime: '2026-10-14 11:00'
    },
    {
      id: 2,
      name: '服务器产品匹配',
      status: 'pending',
      priority: 'medium',
      targetSpec: '2U机架式服务器，2颗银牌CPU',
      assignedTo: 'Product Selection Agent',
      startTime: ''
    }
  ]
  
  const mockComparisonResults = [
    {
      id: 1,
      taskId: 1,
      productA: '华为 CE6881',
      productB: '新华三 S5560',
      productC: '思科 Nexus 9300',
      metrics: {
        performance: { huawei: 95, h3c: 90, cisco: 98 },
        cost: { huawei: 15000, h3c: 14500, cisco: 18000 },
        power: { huawei: 400, h3c: 380, cisco: 450 },
        reliability: { huawei: 92, h3c: 90, cisco: 95 }
      },
      recommendation: '华为 CE6881，性能与成本综合最优'
    }
  ]
  
  const mockCostAnalysis = [
    {
      id: 1,
      productId: 1,
      productName: '华为 CE6881',
      estimatedCost: 15000,
      priceRange: '¥14000 - ¥16000',
      budgetImpact: '符合预算',
      risk: '价格波动风险低',
      relatedStrategy: '采用标准产品配置'
    }
  ]
  
  const mockComplianceMatrix = [
    {
      id: 1,
      requirement: '接口数量≥48个10G',
      productMatches: [
        { productId: 1, match: '满足', details: '48x10G SFP+' },
        { productId: 2, match: '满足', details: '48x10G SFP+' },
        { productId: 3, match: '满足', details: '48x10G SFP+' }
      ]
    },
    {
      id: 2,
      requirement: '交换容量≥2.5Tbps',
      productMatches: [
        { productId: 1, match: '满足', details: '2.56 Tbps' },
        { productId: 2, match: '部分满足', details: '2.4 Tbps，差0.1T' },
        { productId: 3, match: '满足', details: '3.2 Tbps' }
      ]
    },
    {
      id: 3,
      requirement: '支持IPv6',
      productMatches: [
        { productId: 1, match: '满足', details: '原生支持' },
        { productId: 2, match: '满足', details: '原生支持' },
        { productId: 3, match: '满足', details: '原生支持' }
      ]
    }
  ]
  
  useEffect(() => {
    loadMockData()
  }, [])
  
  const loadMockData = () => {
    setProducts(mockProducts)
    setSourcingTasks(mockSourcingTasks)
    setComparisonResults(mockComparisonResults)
    setCostAnalysis(mockCostAnalysis)
    setComplianceMatrix(mockComplianceMatrix)
    setSearchResults(mockProducts)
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
      default:
        return 'bg-gray-100 text-gray-800'
    }
  }
  
  const renderProductInventory = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">产品知识资产库</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Plus className="h-4 w-4 mr-1" /> 新增产品
          </button>
        </div>
      </div>
      
      <div className="bg-white shadow rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">产品ID</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">品牌/型号</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">类别</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">价格</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">置信度</th>
              <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            {products.map(product => (
              <tr key={product.id}>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">{product.productId}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="flex items-center">
                    <div>
                      <div className="text-sm font-medium text-gray-900">{product.brand} - {product.model}</div>
                      <div className="text-sm text-gray-500">{product.manufacturer}</div>
                    </div>
                  </div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-800">
                    {product.category}
                  </span>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="text-sm font-medium text-gray-900">¥{product.estimatedCost}</div>
                </td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="flex items-center">
                    <div className={`text-sm ${product.confidenceScore >= 95 ? 'text-green-600' : product.confidenceScore >= 90 ? 'text-yellow-600' : 'text-red-600'}`}>
                      {product.confidenceScore}%
                    </div>
                  </div>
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
  
  const renderProductSourcing = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">智能产品寻源</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Search className="h-4 w-4 mr-1" /> 开始寻源
          </button>
        </div>
      </div>
      
      <div className="bg-white shadow rounded-lg p-4">
        <div className="space-y-4">
          {sourcingTasks.map(task => (
            <div key={task.id} className="border border-gray-200 rounded-lg p-4">
              <div className="flex justify-between items-start mb-2">
                <div>
                  <h4 className="text-md font-semibold text-gray-900">{task.name}</h4>
                  <div className="text-sm text-gray-500">目标规格: {task.targetSpec}</div>
                </div>
                <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getStatusColor(task.status)}`}>
                  {task.status === 'completed' ? '已完成' : task.status === 'in_progress' ? '执行中' : task.status === 'pending' ? '待执行' : task.status}
                </span>
              </div>
              
              <div className="flex justify-between items-center mt-3">
                <div className="flex items-center">
                  <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${getPriorityColor(task.priority) === 'text-red-600' ? 'bg-red-100 text-red-800' : getPriorityColor(task.priority) === 'text-yellow-600' ? 'bg-yellow-100 text-yellow-800' : 'bg-green-100 text-green-800'}`}>
                    {task.priority === 'high' ? '高' : task.priority === 'medium' ? '中' : '低'}优先级
                  </span>
                  <div className="ml-4 text-sm text-gray-500">
                    分配给: {task.assignedTo}
                  </div>
                </div>
                
                <div className="flex space-x-2">
                  <button className="text-indigo-600 hover:text-indigo-800 px-3 py-1.5 rounded-md text-sm font-medium">
                    查看结果
                  </button>
                  <button className="text-green-600 hover:text-green-800 px-3 py-1.5 rounded-md text-sm font-medium">
                    执行
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
  
  const renderProductComparison = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">多品牌对比分析</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm