import { useState, useEffect, useCallback } from 'react'
import { useNavigate, useLocation, Routes, Route } from 'react-router-dom'
import Home from './pages/Home.jsx'
import ProjectDashboard from './pages/ProjectDashboard.jsx'
import BidDocAnalysis from './pages/BidDocAnalysis.jsx'
import ProjectCenter from './pages/ProjectCenter.jsx'
import ScoreCenter from './pages/ScoreCenter.jsx'
import AnalysisCenter from './pages/AnalysisCenter.jsx'
import StrategyCenter from './pages/StrategyCenter.jsx'
import SchemeCenter from './pages/SchemeCenter.jsx'
import SourcingCenter from './pages/SourcingCenter.jsx'
import SelectionCenter from './pages/SelectionCenter.jsx'
import KnowledgeBase from './pages/KnowledgeBase.jsx'
import CostCenter from './pages/CostCenter.jsx'
import DocumentsCenter from './pages/DocumentsCenter.jsx'
import InquiryCenter from './pages/InquiryCenter.jsx'
import ResultsCenter from './pages/ResultsCenter.jsx'
import TemplatesCenter from './pages/TemplatesCenter.jsx'
import AnalyticsCenter from './pages/AnalyticsCenter.jsx'
import LoginPage from './pages/LoginPage.jsx'
import ForceChangePassword from './pages/ForceChangePassword.jsx'
import Users from './pages/Users.jsx'
import EnterpriseCenter from './pages/EnterpriseCenter.jsx'
import BidProjectCenter from './pages/BidProjectCenter.jsx'
import TenderCenter from './pages/TenderCenter.jsx'
import ScoringWorkspace from './pages/ScoringWorkspace.jsx'
import StrategyWorkspace from './pages/StrategyWorkspace.jsx'
import SolutionWorkspace from './pages/SolutionWorkspace.jsx'
import AITaskCenter from './pages/AITaskCenter.jsx'
import Observability from './pages/Observability.jsx'
import PlatformConsole from './pages/PlatformConsole.jsx'
import RetrospectiveCenter from './pages/RetrospectiveCenter.jsx'
import WorkflowDesigner from './pages/WorkflowDesigner.jsx'
import { ToastHost, AISettingsModal } from './components.jsx'
import GlobalSearch from './GlobalSearch.jsx'
import { api } from './api.js'

const MODULES = [
  { group: '作战驾驶舱', items: [
    { icon: '🏠', label: '首页总指挥台', path: '/' },
    { icon: '🎯', label: '项目驾驶舱', path: '/project/1' },
    { icon: '🧩', label: '流程编排工作台', path: '/workflow' },
  ]},
  { group: '投标作战域', items: [
    { icon: '🏢', label: '投标企业中心', path: '/enterprises' },
    { icon: '🎯', label: '作战项目', path: '/bid-projects' },
    { icon: '📄', label: '招标作战中心', path: '/tenders' },
    { icon: '📊', label: '评分拆解中心', path: '/score-cards' },
    { icon: '🧭', label: '投标策略', path: '/tender-strategies' },
    { icon: '📝', label: '方案工作台', path: '/solution-workspace' },
    { icon: '🤖', label: 'AI 任务确收', path: '/ai-tasks' },
    { icon: '🔄', label: '飞轮复盘回流', path: '/retrospective' },
    { icon: '📡', label: '可观测性', path: '/observability' },
  ]},
  { group: '投标业务', items: [
    { icon: '📁', label: '项目作战中心', path: '/projects', badge: '12' },
    { icon: '📄', label: '招标文件中心', path: '/biddoc' },
    { icon: '💼', label: '商务分析中心', path: '/analysis/business' },
    { icon: '⚙️', label: '技术分析中心', path: '/analysis/technical' },
    { icon: '💰', label: '价格分析中心', path: '/analysis/price' },
    { icon: '📊', label: '评审与评分中心', path: '/scores' },
    { icon: '🧭', label: '投标策略中心', path: '/strategy' },
    { icon: '📝', label: '模块化方案编制', path: '/schemes' },
    { icon: '🔍', label: '产品寻源中心', path: '/sourcing' },
    { icon: '✅', label: '产品选型中心', path: '/selection' },
    { icon: '📚', label: '产品/指标知识库', path: '/knowledge' },
    { icon: '🧾', label: '成本与报价中心', path: '/cost' },
    { icon: '🗂️', label: '投标文件中心', path: '/documents' },
    { icon: '✉️', label: '问题/问询函中心', path: '/inquiries', badge: '3' },
    { icon: '🏁', label: '项目结果中心', path: '/results' },
  ]},
  { group: '企业资产', items: [
    { icon: '🗃️', label: '企业模板/知识库', path: '/templates' },
    { icon: '📈', label: '数据统计与AI决策', path: '/analytics' },
  ]},
  { group: '平台管理', adminOnly: true, items: [
    { icon: '🧠', label: 'AI 平台配置台', path: '/platform' },
    { icon: '👥', label: '用户管理', path: '/users' },
  ]},
]

function getInitials(name) {
  return (name || '?')[0]
}

function Sidebar({ user, onLogout }) {
  const navigate = useNavigate()
  const location = useLocation()
  const isAdmin = user?.role === 'admin'

  const isActive = (it) => {
    if (it.path === '/') return location.pathname === '/'
    if (it.path === '/project/1') return location.pathname.startsWith('/project/')
    return location.pathname.startsWith(it.path)
  }

  // 不可变过滤（原实现 push 到浅拷贝的嵌套数组，会污染常量 MODULES，
  // 导致 admin 每次重渲染重复插入「用户管理」）
  const modules = MODULES.filter((g) => !g.adminOnly || isAdmin)

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="logo">一张图</div>
        <div><div className="name">投标作战一张图</div></div>
      </div>
      <nav className="nav">
        {modules.map((g) => (
          <div className="nav-group" key={g.group}>
            <div className="nav-label">{g.group}</div>
            {g.items.map((it) => (
              <button key={it.label} className={`nav-item ${isActive(it) ? 'active' : ''}`} onClick={() => navigate(it.path)}>
                <span className="ic">{it.icon}</span>{it.label}
                {it.badge && <span className="badge">{it.badge}</span>}
              </button>
            ))}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <div className="avatar">{getInitials(user?.name)}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="u-name">{user?.name || '—'}</div>
          <div className="u-role">{user?.title || user?.role || '—'}</div>
        </div>
        <button className="logout-btn" onClick={onLogout} title="退出登录">↩</button>
      </div>
    </aside>
  )
}

export default function App() {
  const [aiOpen, setAiOpen] = useState(false)
  const [authState, setAuthState] = useState('loading') // loading | login | force-change | ready
  const [user, setUser] = useState(null)

  // 校验登录态（挂载时 + 登录成功后复用）
  const validateAuth = useCallback(() => {
    if (!api.isLoggedIn()) {
      setAuthState('login')
      return
    }
    api.me().then((u) => {
      setUser(u)
      // 首登 / 被重置需改密：进入全屏强制改密界面，不渲染业务界面
      setAuthState(u.must_change_password ? 'force-change' : 'ready')
    }).catch(() => {
      setAuthState('login')
    })
  }, [])

  // 启动时验证登录态
  useEffect(() => { validateAuth() }, [validateAuth])

  // 登录页成功写入 token 后，重新校验以切换到主界面
  // （否则 authState 停留在 'login'，需手动刷新才能进入系统）
  const handleLoggedIn = useCallback(() => { validateAuth() }, [validateAuth])

  // 强制改密成功：后端返回更新后的用户与新 token，直接进入系统
  const handlePasswordChanged = useCallback((updatedUser) => {
    setUser(updatedUser || null)
    setAuthState('ready')
  }, [])

  const handleLogout = useCallback(async () => {
    await api.logout().catch(() => {})
    setUser(null)
    setAuthState('login')
  }, [])

  // 未就绪 → 登录页 / 强制改密页
  if (authState !== 'ready') {
    if (authState === 'loading') {
      return (
        <div style={{ display: 'flex', height: '100vh', alignItems: 'center', justifyContent: 'center', background: 'var(--bg)' }}>
          <div className="spin dark" style={{ width: 28, height: 28 }} />
        </div>
      )
    }
    if (authState === 'force-change') {
      return <ForceChangePassword user={user} onChanged={handlePasswordChanged} onLogout={handleLogout} />
    }
    return <LoginPage onLoggedIn={handleLoggedIn} />
  }

  return (
    <div className="app">
      <Sidebar user={user} onLogout={handleLogout} />
      <div className="main">
        <header className="topbar">
          <div className="crumb">投标作战一张图</div>
          <GlobalSearch />
          <button className="ai-btn" onClick={() => setAiOpen(true)}>✦ 企业投标智能中枢</button>
        </header>
        <div className="content">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/project/:id" element={<ProjectDashboard />} />
            <Route path="/projects" element={<ProjectCenter />} />
            <Route path="/enterprises" element={<EnterpriseCenter />} />
            <Route path="/bid-projects" element={<BidProjectCenter />} />
            <Route path="/tenders" element={<TenderCenter />} />
            <Route path="/score-cards" element={<ScoringWorkspace />} />
            <Route path="/tender-strategies" element={<StrategyWorkspace />} />
            <Route path="/solution-workspace" element={<SolutionWorkspace />} />
            <Route path="/ai-tasks" element={<AITaskCenter />} />
            <Route path="/retrospective" element={<RetrospectiveCenter />} />
            <Route path="/workflow" element={<WorkflowDesigner />} />
            <Route path="/observability" element={<Observability />} />
            <Route path="/platform" element={<PlatformConsole />} />
            <Route path="/biddoc" element={<BidDocAnalysis />} />
            <Route path="/analysis/business" element={<AnalysisCenter cat="商务" />} />
            <Route path="/analysis/technical" element={<AnalysisCenter cat="技术" />} />
            <Route path="/analysis/price" element={<AnalysisCenter cat="价格" />} />
            <Route path="/scores" element={<ScoreCenter />} />
            <Route path="/strategy" element={<StrategyCenter />} />
            <Route path="/schemes" element={<SchemeCenter />} />
            <Route path="/sourcing" element={<SourcingCenter />} />
            <Route path="/selection" element={<SelectionCenter />} />
            <Route path="/knowledge" element={<KnowledgeBase />} />
            <Route path="/cost" element={<CostCenter />} />
            <Route path="/documents" element={<DocumentsCenter />} />
            <Route path="/inquiries" element={<InquiryCenter />} />
            <Route path="/results" element={<ResultsCenter />} />
            <Route path="/templates" element={<TemplatesCenter />} />
            <Route path="/analytics" element={<AnalyticsCenter />} />
            <Route path="/users" element={<Users />} />
          </Routes>
        </div>
      </div>
      <ToastHost />
      {aiOpen && <AISettingsModal onClose={() => setAiOpen(false)} />}
    </div>
  )
}