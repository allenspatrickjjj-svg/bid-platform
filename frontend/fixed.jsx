          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Brain className="h-4 w-4 mr-1" /> 生成推荐
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between mb-6">
          <h1 className="text-2xl font-bold text-gray-900">投标知识资产中心</h1>
          <div className="flex space-x-2">
            <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
              <Filter className="h-4 w-4 mr-1" /> 筛选
            </button>
            <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
              <Plus className="h-4 w-4 mr-1" /> 新建资产
            </button>
          </div>
        </div>
        
        <div className="border-b border-gray-200">
          <nav className="-mb-px flex space-x-8">
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === cases ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(cases)}
            >
              案例库
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === failures ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(failures)}
            >
              未中标案例库
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === templates ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(templates)}
            >
              方案模板库
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === products ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(products)}
            >
              产品指标库
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === experience ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(experience)}
            >
              经验分析
            </button>
            <button
              className={`whitespace-nowrap py-4 px-1 border-b-2 font-medium text-sm ${
                activeTab === ai ? border-indigo-500 text-indigo-600 : border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300
              }`}
              onClick={() => setActiveTab(ai)}
            >
              AI推荐
            </button>
          </nav>
        </div>
        
        <div className="mt-6">
          {activeTab === cases && renderCases()}
          {activeTab === failures && renderFailures()}
          {activeTab === templates && renderTemplates()}
          {activeTab === products && renderProducts()}
          {activeTab === experience && renderExperienceAnalysis()}
          {activeTab === ai && renderAIRecommendations()}
        </div>
      </div>
    </div>
  )
}
