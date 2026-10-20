import React, { useState } from 'react'

export default function BidKnowledgeCenter() {
  const [activeTab, setActiveTab] = useState('cases')

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 px-4">
        <h1 className="text-2xl font-bold mb-6">投标知识资产中心</h1>
        
        <div className="border-b border-gray-200 mb-4">
          <div className="flex space-x-8">
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'cases' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('cases')}
            >
              案例库
            </button>
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'failures' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('failures')}
            >
              未中标案例库
            </button>
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'templates' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('templates')}
            >
              方案模板库
            </button>
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'products' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('products')}
            >
              产品指标库
            </button>
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'experience' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('experience')}
            >
              经验分析
            </button>
            <button
              className={`px-4 py-2 rounded-md text-sm font-medium ${activeTab === 'ai' ? 'bg-indigo-600 text-white' : 'text-gray-700 hover:bg-gray-100'}`}
              onClick={() => setActiveTab('ai')}
            >
              AI推荐
            </button>
          </div>
        </div>
        
        <div className="mt-6">
          {activeTab === 'cases' && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold text-gray-900">中标案例库</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white shadow rounded-lg p-4 border border-gray-200">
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
                      <div className="text-lg font-bold text-indigo-600">¥280万</div>
                      <div className="text-sm text-gray-500">得分: 92</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}
          
          {activeTab === 'failures' && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold text-gray-900">未中标案例库</h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white shadow rounded-lg p-4 border border-gray-200">
                  <div className="flex justify-between items-start mb-2">
                    <div>
                      <h4 className="text-md font-semibold text-gray-900">企业财务共享中心</h4>
                      <div className="flex items-center mt-1">
                        <span className="text-sm text-gray-500">竞争情况: 3家厂商竞争</span>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
