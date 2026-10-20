// Bid Decision Center - Main six-zone intelligent decision page
// Integrates project evaluation, knowledge graph, customer intelligence, competitive analysis, etc.

import React, { useState, useEffect } from 'react';
import {
  Book,
  BarChart,
  Brain,
  Users,
  TrendingUp,
  AlertTriangle,
  Search,
  Filter,
  Plus,
  Edit,
  Trash2,
  Download,
  Share2,
  Settings
} from 'lucide-react';
import { api } from '../../api';

// Import mock data
import {
  mockData,
  CustomerProfile,
  CompetitorInsight,
  ProjectOutput,
  BidPredictionResult
} from '../mock/bid-intelligence';

// Import intelligence engines
import { BidIntelligenceKernel } from '../dev-agent/bid-knowledge-graph/BidIntelligenceKernel';
import { BidWinPredictionEngine } from '../dev-agent/bid-knowledge-graph/BidWinPredictionEngine';
import { CustomerIntelligenceEngine } from '../dev-agent/bid-knowledge-graph/CustomerIntelligenceEngine';
import { CompetitorIntelligenceEngine } from '../dev-agent/bid-knowledge-graph/CompetitorIntelligenceEngine';

export default function BidDecisionCenter() {
  // State management
  const [activeTab, setActiveTab] = useState('project');
  const [loading, setLoading] = useState(false);
  const [selectedProject, setSelectedProject] = useState<ProjectOutput | null>(null);
  const [projects, setProjects] = useState<ProjectOutput[]>([]);
  const [customers, setCustomers] = useState<CustomerProfile[]>([]);
  const [predictions, setPredictions] = useState<BidPredictionResult[]>([]);
  
  // Intelligence results
  const [customerAnalyses, setCustomerAnalyses] = useState<any[]>([]);
  const [competitorAnalyses, setCompetitorAnalyses] = useState<any[]>([]);
  const [intelligenceSummary, setIntelligenceSummary] = useState<any>(null);

  // Load mock data on component mount
  useEffect(() => {
    loadMockIntelligenceData();
  }, []);

  const loadMockIntelligenceData = () => {
    setLoading(true);
    
    // Load mock data
    const allProjects = mockData.projects.slice(0, 20); // Limit to 20 projects for performance
    const allCustomers = mockData.customers;
    const allPredictions = mockData.predictions.slice(0, 20);
    
    setProjects(allProjects);
    setCustomers(allCustomers);
    setPredictions(allPredictions);
    
    // Run intelligence analyses
    const customerAnalysis = CustomerIntelligenceEngine.batchAnalyzeCustomers(allCustomers.slice(0, 10));
    setCustomerAnalyses(customerAnalysis);
    
    const competitorAnalysis = CompetitorIntelligenceEngine.batchAnalyzeProjects(
      allProjects.map(p => ({ name: p.name, industry: p.industry, region: p.region })),
      mockData.competitors
    );
    setCompetitorAnalyses(competitorAnalysis);
    
    // Create and run intelligence kernel
    const kernel = new BidIntelligenceKernel(allProjects, allCustomers, mockData.competitors);
    const summary = kernel.getOverallStats();
    setIntelligenceSummary(summary);
    
    setLoading(false);
  };

  // Project evaluation dashboard
  const renderProjectEvaluation = () => (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h3 className="text-xl font-semibold text-gray-900">项目评估与预测</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Brain className="h-4 w-4 mr-1" /> 批量预测
          </button>
        </div>
      </div>
      
      {/* Project Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {projects.slice(0, 12).map(project => {
          const prediction = predictions.find(p => p.projectId === project.id);
          const confidence = prediction?.confidence || 0.5;
          const winRate = prediction?.winRate || 50;
          
          return (
            <div 
              key={project.id} 
              className={`bg-white shadow rounded-lg p-4 border border-gray-200 cursor-pointer transition-all hover:shadow-md ${
                selectedProject?.id === project.id ? 'ring-2 ring-indigo-500' : ''
              }`}
              onClick={() => setSelectedProject(project)}
            >
              <div className="flex justify-between items-start mb-2">
                <div className="flex-1">
                  <h4 className="text-md font-semibold text-gray-900">{project.name}</h4>
                  <div className="flex flex-wrap gap-2 mt-1">
                    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-800">
                      {project.industry}
                    </span>
                    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-green-100 text-green-800">
                      {project.region}
                    </span>
                  </div>
                </div>
                <div className="ml-2 text-right">
                  <div className="text-lg font-bold text-indigo-600">¥{project.amount}万</div>
                </div>
              </div>
              
              {/* Win Rate Indicator */}
              <div className="mt-3">
                <div className="flex justify-between text-sm mb-1">
                  <span className="text-gray-500">预测中标率</span>
                  <span className="font-medium text-indigo-600">{winRate}%</span>
                </div>
                <div className="w-full bg-gray-200 rounded-full h-2">
                  <div 
                    className={`h-2 rounded-full ${
                      winRate > 70 ? 'bg-green-500' : 
                      winRate > 50 ? 'bg-yellow-500' : 'bg-red-500'
                    }`}
                    style={{ width: `${winRate}%` }}
                  ></div>
                </div>
              </div>
              
              <div className="mt-3 flex justify-end space-x-2">
                <button className="text-indigo-600 hover:text-indigo-900 p-1" title="查看详情">
                  <Edit className="h-4 w-4" />
                </button>
                <button className="text-red-600 hover:text-red-900 p-1" title="删除">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );

  // Knowledge Graph visualization area
  const renderKnowledgeGraph = () => (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h3 className="text-xl font-semibold text-gray-900">投标知识图谱</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Search className="h-4 w-4 mr-1" /> 搜索
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Book className="h-4 w-4 mr-1" /> 可视化
          </button>
        </div>
      </div>
      
      {/* Knowledge Graph Stats */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">总节点数</div>
          <div className="text-2xl font-bold text-indigo-600">{intelligenceSummary?.nodeCount || 0}</div>
        </div>
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">总关系数</div>
          <div className="text-2xl font-bold text-green-600">{intelligenceSummary?.relationCount || 0}</div>
        </div>
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">覆盖项目数</div>
          <div className="text-2xl font-bold text-purple-600">{intelligenceSummary?.projectCount || 0}</div>
        </div>
      </div>
      
      {/* Knowledge Graph Visualization Placeholder */}
      <div className="bg-white rounded-lg shadow p-6 border border-gray-200 min-h-[400px] flex items-center justify-center">
        <div className="text-center">
          <Book className="h-12 w-12 text-indigo-400 mx-auto mb-3" />
          <h4 className="text-lg font-medium text-gray-900 mb-2">知识图谱可视化</h4>
          <p className="text-gray-500 mb-4">点击按钮生成知识图谱关系网络</p>
          <button className="inline-flex items-center px-4 py-2 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            生成图谱
          </button>
        </div>
      </div>
    </div>
  );

  // Customer Intelligence area
  const renderCustomerIntelligence = () => (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h3 className="text-xl font-semibold text-gray-900">客户智能分析</h3>
        <div className="flex space-x-2">
          <button className="inline-flex items-center px-3 py-1.5 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 bg-white hover:bg-gray-50">
            <Filter className="h-4 w-4 mr-1" /> 筛选
          </button>
          <button className="inline-flex items-center px-3 py-1.5 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700">
            <Users className="h-4 w-4 mr-1" /> 生成报告
          </button>
        </div>
      </div>
      
      {/* Customer Segments */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4 mb-6">
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">战略客户</div>
          <div className="text-2xl font-bold text-green-600">{customerAnalyses.filter(a => a.opportunityScore.overall >= 80).length}</div>
        </div>
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">高价值客户</div>
          <div className="text-2xl font-bold text-indigo-600">{customerAnalyses.filter(a => a.opportunityScore.overall >= 65 && a.opportunityScore.overall < 80).length}</div>
        </div>
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">潜在客户</div>
          <div className="text-2xl font-bold text-yellow-600">{customerAnalyses.filter(a => a.opportunityScore.overall >= 50 && a.opportunityScore.overall < 65).length}</div>
        </div>
        <div className="bg-white rounded-lg shadow p-4 border border-gray-200">
          <div className="text-sm text-gray-500 mb-1">风险客户</div>
          <div className="text-2xl font-bold text-red-600">{customerAnalyses.filter(a => a.riskAssessment.paymentRisk > 60).length}</div>
        </div>
      </div>
      
      {/* Customer Details Table */}
      <div className="bg-white rounded-lg shadow overflow-hidden border border-gray-200">
        <div className="px-4 py-3 border-b border-gray-200">
          <h4 className="font-medium text-gray-900">客户详情</h4>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">客户名称</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">行业</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">地区</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">合作历史</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">机会评分</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">风险评分</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-200">
              {customerAnalyses.slice(0, 10).map((analysis, idx) => (
                <tr key={idx}>
                  <td className="px-4 py-3 whitespace-nowrap text-sm font-medium text-gray-900">{analysis.profile.name}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-sm text-gray-500">{analysis.profile.industry}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-sm text-gray-500">{analysis.profile.region}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-sm text-gray-500">{analysis.profile.procurementHistory} 次</td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <span className={`inline-flex px-2 py-1 text-xs rounded-full ${
                      analysis.opportunityScore.overall >= 80 ? 'bg-green-100 text-green-800' :
                      analysis.opportunityScore.overall >= 65 ? 'bg-indigo-100 text-indigo-800' :
                      analysis.opportunityScore.overall >= 50 ? 'bg-yellow-100 text-yellow-800' :
                      'bg-red-100 text-red-800'
                    }`}>
                      {analysis.opportunityScore.overall} 分
                    </span>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <span className={`inline-flex px-2 py-1 text-xs rounded-full ${
                      analysis.riskAssessment.paymentRisk < 30 ? 'bg-green-100 text-green-800' :
                      analysis.riskAssessment.paymentRisk < 60 ? 'bg-yellow-100 text-yellow-800' :
                      'bg-red-100 text-red-800'
                    }`}>
                      {analysis.riskAssessment.paymentRisk} 分
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );

  // Competitive Intelligence area
  const renderCompetitiveIntelligence = () => (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h3