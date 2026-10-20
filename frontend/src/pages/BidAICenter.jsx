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
  ThumbsUp,
  Award
} from 'lucide-react'
import { api } from '../api'

export default function BidAICenter() {
  const [activeTab, setActiveTab] = useState('recommendations')
  const [projectData, setProjectData] = useState({
    id: '1',
    name: '智慧园区综合管控平台',
    industry: '智慧城市',
    region: '华东',
    amount: 280,
    tenderUnit: '某市城市管理局'
  })
  const [recommendations, setRecommendations] = useState([])
  const [loading, setLoading] = useState(false)
  
  // Mock recommendation data
  const mockRecommendations = [
    {
      id: 1,
      type: 'case',
      title: '智慧园区综合管控平台',
      matchScore: 92,
      details: {
        industry: '智慧城市',
        region: '华东',
        amount: 280,
        successRate: '90%'
      },
      reason: '技术方案、项目规模、区域经验高度匹配当前项目',
      tags: ['高匹配', '同行业', '同区域']
    },
    {
      id: 2,
      type: 'strategy',
      title: '差异化技术优势策略',
      matchScore: 85,
      details: {
        scoreCategory: '技术方案',
        keyPoints: '微服务架构、低代码平台优势',
        implementationRisk: '低'
      },
      reason: '该策略在同类型项目中获得高分，能突出核心竞争力',
      tags: ['高得分', '技术导向']
    },
    {
      id: 3,
      type: 'product',
      title: '智能物联网关',
      matchScore: 88,
      details: {
        brand: '科技公司A',
        model: 'IOT-GW-001',
        technicalIndicators: '支持5G/4G/LoRaWAN，边缘计算'
      },
      reason: '产品性能与当前项目需求完全匹配，已在同类项目中广泛应用',
      tags: ['高性价比', '行业认可']
    }
  ]
  
  const [caseLibrary, setCaseLibrary] = useState({
    winningCases: [],
    failedCases: []
  })
  
  useEffect(() => {
    loadMockData()
  }, [])
  
  const loadMockData = () => {
    setRecommendations(mockRecommendations)
  }
  
  const renderRecommendations = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">AI 推荐</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Brain className="h-4 w-4 mr-1" /> 刷新推荐
          </button>
        </div>
      </div>
      
      <div className="bg-white rounded-lg shadow p-4 mb-6">
        <div className="flex items-center mb-4">
          <div className="bg-indigo-100 rounded-full p-2 mr-3">
            <Brain className="h-5 w-5 text-indigo-600" />
          </div>
          <div>
            <h4 className="text-md font-semibold text-gray-900">智能分析：针对 {projectData.name} 项目的推荐</h4>
            <p className="text-sm text-gray-500">基于 {projectData.industry} 行业、{projectData.region} 区域的历史数据分析</p>
          </div>
        </div>
        
        <div className="bg-indigo-50 rounded-lg p-3 text-sm">
          <div className="flex items-start mb-2">
            <CheckCircle className="h-4 w-4 text-indigo-500 mr-2 mt-0.5" />
            <p className="text-gray-700">
              当前投标项目与历史中标案例的 <span className="font-semibold">匹配度达到 85%，建议优先参考同行业同区域的成功经验</span>
            </p>
          </div>
          <div className="flex items-start">
            <CheckCircle className="h-4 w-4 text-indigo-500 mr-2 mt-0.5" />
            <p className="text-gray-700">
              核心竞争力建议：突出微服务架构和低代码平台优势，强化本地化服务保障措施
            </p>
          </div>
        </div>
      </div>
      
      <div className="space-y-4">
        {recommendations.map(item => (
          <div key={item.id} className={`bg-white rounded-lg shadow border ${
            item.matchScore >= 90 ? 'border-green-200' : 
            item.matchScore >= 80 ? 'border-yellow-200' : 'border-blue-200'
          }`}>
            <div className="p-4 border-b border-gray-100">
              <div className="flex justify-between items-center">
                <div className="flex items-center">
                  {item.type === 'case' && <CheckCircle className="h-5 w-5 text-green-500 mr-2" />}
                  {item.type === 'strategy' && <Award className="h-5 w-5 text-yellow-500 mr-2" />}
                  {item.type === 'product' && <BarChart className="h-5 w-5 text-blue-500 mr-2" />}
                  <h4 className="text-md font-semibold text-gray-900">{item.title}</h4>
                </div>
                <div className={`px-3 py-1 rounded-full text-sm font-medium ${
                  item.matchScore >= 90 ? 'bg-green-100 text-green-800' : 
                  item.matchScore >= 80 ? 'bg-yellow-100 text-yellow-800' : 
                  'bg-blue-100 text-blue-800'
                }`}>
                  匹配度 {item.matchScore}%
                </div>
              </div>
            </div>
            
            <div className="p-4">
              <div className="mb-3">
                <p className="text-sm text-gray-700"><span className="font-medium">匹配原因：</span> {item.reason}</p>
              </div>
              
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
                {item.details && Object.entries(item.details).map(([key, value]) => (
                  <div key={key} className="bg-gray-50 rounded p-2">
                    <div className="text-xs text-gray-500">{key === 'industry' ? '行业' : 
                                 key === 'region' ? '区域' : 
                                 key === 'amount' ? '金额' : 
                                 key === 'successRate' ? '成功率' :
                                 key === 'scoreCategory' ? '得分类型' :
                                 key === 'implementationRisk' ? '实施风险' :
                                 key === 'brand' ? '品牌' :
                                 key === 'model' ? '型号' :
                                 key === 'technicalIndicators' ? '技术指标' : key}</div>
                    <div className="text-sm font-medium text-gray-900">{value}</div>
                  </div>
                ))}
              </div>
              
              <div className="flex flex-wrap gap-2">
                {item.tags && item.tags.map((tag, index) => (
                  <span key={index} className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-800">
                    {tag}
                  </span>
                ))}
              </div>
            </div>
            
            <div className="px-4 py-3 bg-gray-50 border-t border-gray-100 flex justify-end space-x-2">
              <button className="text-indigo-600 hover:text-indigo-800 px-3 py-1.5 rounded-md text-sm font-medium">
                查看详情
              </button>
              <button className="bg-indigo-600 hover:bg-indigo-700 text-white px-3 py-1.5 rounded-md text-sm font-medium">
                应用建议
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
  
  const renderWinningCases = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">历史中标案例</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-transparent text-sm font-medium rounded-md shadow-sm text-white bg-green-600 hover:bg-green-700">
          <Plus className="h-4 w-4 mr-1" /> 新增案例
        </button>
      </div>
      
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white rounded-lg shadow p-4 border border-green-200">
          <div className="flex justify-between items-start mb-2">
            <div>
              <h4 className="text-md font-semibold text-gray-900">智慧园区综合管控平台</h4>
              <div className="flex flex-wrap gap-2 mt-1">
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-green-100 text-green-800">
                  智慧城市
                </span>
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-800">
                  华东
                </span>
              </div>
            </div>
            <div className="ml-2 text-right">
              <div className="text-lg font-bold text-green-600">¥280万</div>
              <div className="text-sm text-gray-500">得分: 92</div>
            </div>
          </div>
          
          <div className="mt-3 space-y-2">
            <p className="text-sm text-gray-700"><span className="font-medium">中标策略:</span> 差异化技术优势</p>
            <p className="text-sm text-gray-700"><span className="font-medium">技术特点:</span> 微服务架构、低代码平台</p>
            <p className="text-sm text-gray-700"><span className="font-medium">成功原因:</span> 技术方案领先，服务保障措施完善</p>
          </div>
        </div>
        
        <div className="bg-white rounded-lg shadow p-4 border border-green-200">
          <div className="flex justify-between items-start mb-2">
            <div>
              <h4 className="text-md font-semibold text-gray-900">数字政务大数据平台</h4>
              <div className="flex flex-wrap gap-2 mt-1">
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-purple-100 text-purple-800">
                  政务信息化
                </span>
                <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-orange-100 text-orange-800">
                  华北
                </span>
              </div>
            </div>
            <div className="ml-2 text-right">
              <div className="text-lg font-bold text-green-600">¥450万</div>
              <div className="text-sm text-gray-500">得分: 88</div>
            </div>
          </div>
          
          <div className="mt-3 space-y-2">
            <p className="text-sm text-gray-700"><span className="font-medium">中标策略:</span> 本地化团队支持</p>
            <p className="text-sm text-gray-700"><span className="font-medium">技术特点:</span> 数据治理、联邦学习</p>
            <p className="text-sm text-gray-700"><span className="font-medium">成功原因:</span> 数据治理方案贴合需求，响应及时</p>
          </div>
        </div>
      </div>
    </div>
  )
  
  const renderFailedCases = () => (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-semibold text-gray-900">未中标案例</h3>
        <button className="inline-flex items-center px-3 py-1.5 border border-transparent text-sm font-medium rounded-md shadow-sm text-white bg-red-600 hover:bg-red-700">
          <Plus className="h-4 w-4 mr-1" /> 新增案例
        </button>
      </div>
      
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white rounded-lg shadow p-4 border border-red-200">
          <div className="flex justify-between items-start mb-2">
            <div>
              <h4 className="text-md font-semibold text-gray-900">企业财务共享中心</h4>
              <div className="text-sm text-gray-500">竞争情况: 3家厂商竞争</div>
            </div>
          </div>
          
          <div className="mt-3">
            <div className="mb-2">
              <span className="text-sm font-medium text-red-600">失败原因: </span>
              <span className="text-sm text-gray-700">价格劣势</span>
            </div>
            <div className="mb-2">
              <span className="text-sm font-medium text-orange-600">丢分项: </span>
              <span className="text-sm text-gray-700">报价高于平均15%</span>
            </div>
            <div>
              <span className="text-sm font-medium text-green-600">改进建议: </span>
              <span className="text-sm text-gray-700">优化成本结构，提供灵活价格方案</span>
            </div>
          </div>
        </div>
        
        <div className="bg-white rounded-lg shadow p-4 border border-red-200">
          <div className="flex justify-between items-start mb-2">
            <div>
              <h4 className="text-md font-semibold text-gray-900">智慧医疗影像平台</h4>
              <div className="text-sm text-gray-500">竞争情况: 2家厂商竞争</div>
            </div>
          </div>
          
          <div className="mt-3">
            <div className="mb-2">
              <span className="text-sm font-medium text-red-600">失败原因: </span>
              <span className="text-sm text-gray-700">技术方案不符合需求</span>
            </div>
            <div className="mb-2">
              <span className="text-sm font-medium text-orange-600">丢分项: </span>
              <span className="text-sm text-gray-700">影像处理能力不足</span>
            </div>
            <div>
              <span className="text-sm font-medium text-green-600">改进建议: </span>
              <span className="text-sm text-gray-700">加强AI影像算法研发，完善方案演示</span>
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
          <h1 className="text-2xl font-bold text-gray-900">投标AI中心</h1>
          <div className="flex space-x-2">
            <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
              <Filter className="h-4 w-4 mr-1" /> 筛选
            </button>
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
              <Plus className="h-4 w-4 mr-1" /> 新增推荐
            </button>
          </div>
        </div>
        
        <div className="border-b border-gray-200">
          <nav className="-mb-px flex space-x-8">
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'recommendations' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('recommendations')}
            >
              AI推荐
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'winning' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('winning')}
            >
              历史中标案例
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === 'failed' ? 'border-indigo-500 text-indigo-600' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
              }`}
              onClick={() => setActiveTab('failed')}
            >
              未中标案例
            </button>
          </nav>
        </div>
        
        <div className="mt-6">
          {activeTab === 'recommendations' && renderRecommendations()}
          {activeTab === 'winning' && renderWinningCases()}
          {activeTab === 'failed' && renderFailedCases()}
        </div>
      </div>
    </div>
  )
}