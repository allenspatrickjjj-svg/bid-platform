import React, { useState, useEffect } from 'react'

// Simplified dashboard without external icons
export default function BidDashboard() {
  const [projects, setProjects] = useState([])
  const [stats, setStats] = useState({})

  useEffect(() => {
    // Simple mock data
    setProjects([
      { id:1, name:'园区网络建设项目', customer:'某科技公司', industry:'IT', budgetAmount:1000000, deadline:'2026-12-31', riskLevel:'medium' },
      { id:2, name:'数据中心项目', customer:'某政府机构', industry:'政务', budgetAmount:2000000, deadline:'2026-11-30', riskLevel:'high' }
    ])
    setStats({ totalProjects:2, totalBidAmount:3000000, winRate:0.5 })
  }, [])

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 sm:px-6 lg:px-8">
        <div className="px-4 py-6 sm:px-0">
          <h1 className="text-2xl font-bold text-gray-900 mb-6">投标项目驾驶舱</h1>
          
          {/* Stats Overview */}
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="bg-white overflow-hidden shadow rounded-lg p-5">
              <div className="flex items-center">
                <div className="flex-shrink-0 bg-indigo-500 rounded-md p-3">
                  <span className="text-white font-bold">项目</span>
                </div>
                <div className="ml-5 w-0 flex-1">
                  <dl>
                    <dt className="text-sm font-medium text-gray-500 truncate">项目总数</dt>
                    <dd className="text-lg font-semibold text-gray-900">{projects.length}</dd>
                  </dl>
                </div>
              </div>
            </div>
            <div className="bg-white overflow-hidden shadow rounded-lg p-5">
              <div className="flex items-center">
                <div className="flex-shrink-0 bg-green-500 rounded-md p-3">
                  <span className="text-white font-bold">¥</span>
                </div>
                <div className="ml-5 w-0 flex-1">
                  <dl>
                    <dt className="text-sm font-medium text-gray-500 truncate">投标总额</dt>
                    <dd className="text-lg font-semibold text-gray-900">¥{(stats.totalBidAmount || 0)/10000}万</dd>
                  </dl>
                </div>
              </div>
            </div>
            <div className="bg-white overflow-hidden shadow rounded-lg p-5">
              <div className="flex items-center">
                <div className="flex-shrink-0 bg-blue-500 rounded-md p-3">
                  <span className="text-white font-bold">✓</span>
                </div>
                <div className="ml-5 w-0 flex-1">
                  <dl>
                    <dt className="text-sm font-medium text-gray-500 truncate">中标项目</dt>
                    <dd className="text-lg font-semibold text-gray-900">{Math.floor((stats.totalBidAmount || 0) * 0.5 / 10000)}万</dd>
                  </dl>
                </div>
              </div>
            </div>
            <div className="bg-white overflow-hidden shadow rounded-lg p-5">
              <div className="flex items-center">
                <div className="flex-shrink-0 bg-purple-500 rounded-md p-3">
                  <span className="text-white font-bold">%</span>
                </div>
                <div className="ml-5 w-0 flex-1">
                  <dl>
                    <dt className="text-sm font-medium text-gray-500 truncate">中标率</dt>
                    <dd className="text-lg font-semibold text-gray-900">{Math.round((stats.winRate || 0) * 100)}%</dd>
                  </dl>
                </div>
              </div>
            </div>
          </div>
          
          {/* Project Table */}
          <div className="mt-8 bg-white shadow rounded-lg overflow-hidden">
            <div className="px-4 py-5 sm:px-6 border-b border-gray-200">
              <h3 className="text-lg font-medium leading-6 text-gray-900">项目列表</h3>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200">
                <thead className="bg-gray-50">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">项目名称</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">客户</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">行业</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">预算金额</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">截止时间</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">风险等级</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-200">
                  {projects.map(project => (
                    <tr key={project.id} className="hover:bg-gray-50">
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm font-medium text-gray-900">{project.name}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm text-gray-500">{project.customer}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm text-gray-500">{project.industry}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm text-gray-500">¥{(project.budgetAmount / 10000).toFixed(0)}万</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm text-gray-500">{project.deadline}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span className={`inline-flex px-2 py-1 text-xs rounded-full ${
                          project.riskLevel === 'high' ? 'bg-red-100 text-red-800' : 
                          project.riskLevel === 'medium' ? 'bg-yellow-100 text-yellow-800' : 
                          'bg-green-100 text-green-800'
                        }`}>
                          {project.riskLevel === 'high' ? '高风险' : 
                           project.riskLevel === 'medium' ? '中风险' : '低风险'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
