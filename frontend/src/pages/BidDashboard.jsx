import React, { useState, useEffect } from 'react'
import { api } from '../api'

// 数据来自真实接口：项目 / 招标。拿不到的指标显示「—」，不用假数字填充。
export default function BidDashboard() {
  const [projects, setProjects] = useState([])
  const [stats, setStats] = useState({ totalProjects: 0, totalBidAmount: null, winRate: null })
  const [phase, setPhase] = useState('loading')
  const [errText, setErrText] = useState('')

  useEffect(() => {
    let alive = true
    Promise.all([api.getProjects(), api.listCanonicalTenders()])
      .then(([ps, ts]) => {
        if (!alive) return
        const plist = Array.isArray(ps) ? ps : (ps?.items || [])
        const tlist = Array.isArray(ts) ? ts : (ts?.items || [])
        const budget = tlist.reduce((n, t) => n + (Number(t.budget) || 0), 0)
        setProjects(plist.map((p) => ({
          id: p.id, name: p.name, customer: p.tenderer || '—',
          industry: '—', budgetAmount: p.budget_amount || 0,
          deadline: p.deadline || '—', riskLevel: '—',
        })))
        setStats({ totalProjects: plist.length, totalBidAmount: tlist.length ? budget : null, winRate: null })
        setPhase(plist.length ? 'ready' : 'empty')
      })
      .catch((e) => {
        if (!alive) return
        setPhase('error'); setErrText(e?.message || '加载失败')
      })
    return () => { alive = false }
  }, [])

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-7xl mx-auto py-6 sm:px-6 lg:px-8">
        <div className="px-4 py-6 sm:px-0">
          <h1 className="text-2xl font-bold text-gray-900 mb-6">投标项目驾驶舱</h1>
          {phase === 'loading' && <div className="text-sm text-gray-500 mb-4">正在加载真实数据…</div>}
          {phase === 'error' && (
            <div className="text-sm text-red-600 mb-4" data-testid="bd-error">加载失败：{errText}</div>
          )}
          {phase === 'empty' && (
            <div className="text-sm text-gray-500 mb-4" data-testid="bd-empty">暂无项目数据</div>
          )}
          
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
                    <dd className="text-lg font-semibold text-gray-900">{stats.totalBidAmount == null ? '—' : `¥${(stats.totalBidAmount / 10000).toFixed(0)}万`}</dd>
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
                    <dd className="text-lg font-semibold text-gray-900">—</dd>
                    <div className="text-xs text-gray-400">投标结果数据接入后显示</div>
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
                    <dd className="text-lg font-semibold text-gray-900">{stats.winRate == null ? '—' : `${Math.round(stats.winRate * 100)}%`}</dd>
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
                        <div className="text-sm text-gray-500">
                          {project.budgetAmount ? `¥${(project.budgetAmount / 10000).toFixed(0)}万` : '—'}
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="text-sm text-gray-500">{project.deadline}</div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span className={`inline-flex px-2 py-1 text-xs rounded-full ${
                          project.riskLevel === 'high' ? 'bg-red-100 text-red-800' :
                          project.riskLevel === 'medium' ? 'bg-yellow-100 text-yellow-800' :
                          project.riskLevel === 'low' ? 'bg-green-100 text-green-800' :
                          'bg-gray-100 text-gray-600'
                        }`}>
                          {project.riskLevel === 'high' ? '高风险' :
                           project.riskLevel === 'medium' ? '中风险' :
                           project.riskLevel === 'low' ? '低风险' : '—'}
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
