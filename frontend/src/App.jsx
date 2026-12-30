import { useState, useEffect } from 'react'
import { useNavigate, useLocation, Routes, Route } from 'react-router-dom'
import Home from './pages/Home'
import ProjectDashboard from './pages/ProjectDashboard'
import CommanderWorkspace from './pages/CommanderWorkspace'
import BidDocAnalysis from './pages/BidDocAnalysis'
import ProjectCenter from './pages/ProjectCenter'
import ScoreCenter from './pages/ScoreCenter'
import AnalysisCenter from './pages/AnalysisCenter'
import PricingWorkspace from './pages/PricingWorkspace'
import DeliveryCenter from './pages/DeliveryCenter'
import ImportWorkspace from './pages/ImportWorkspace'
import ScoringWorkbench from './pages/ScoringWorkbench'
import ProjectWorkspace from './pages/ProjectWorkspace'
import PlatformGuide from './pages/PlatformGuide'
import PriceEvaluation from './pages/PriceEvaluation'
import TemplateWorkspace from './pages/TemplateWorkspace'
import AiProviders from './pages/AiProviders'
import ExportCenter from './pages/ExportCenter'
import QualityDashboard from './pages/QualityDashboard'
import QualityAlerts from './pages/QualityAlerts'
import TenantSwitcher from './TenantSwitcher'
import ProjectContextBar from './ProjectContextBar'
import StrategyCenter from './pages/StrategyCenter'
import ProjectMapping from './pages/ProjectMapping'
import BidDocIntel from './pages/BidDocIntel'
import TechnicalProposal from './pages/TechnicalProposal'
import ClarificationLetter from './pages/ClarificationLetter'
import SchemeCenter from './pages/SchemeCenter'
import SourcingCenter from './pages/SourcingCenter'
import SelectionCenter from './pages/SelectionCenter'
import CommercialCenter from './pages/CommercialCenter'
import TimelineWorkspace from './pages/TimelineWorkspace'
import KnowledgeBase from './pages/KnowledgeBase'
import CostCenter from './pages/CostCenter'
import DocumentsCenter from './pages/DocumentsCenter'
import InquiryCenter from './pages/InquiryCenter'
import ResultsCenter from './pages/ResultsCenter'
import TemplatesCenter from './pages/TemplatesCenter'
import AnalyticsCenter from './pages/AnalyticsCenter'
import LoginPage from './pages/LoginPage'
import ForceChangePassword from './pages/ForceChangePassword'
import Users from './pages/Users'
import EnterpriseCenter from './pages/EnterpriseCenter'
import BidProjectCenter from './pages/BidProjectCenter'
import TenderCenter from './pages/TenderCenter'
import ScoringWorkspace from './pages/ScoringWorkspace'
import StrategyWorkspace from './pages/StrategyWorkspace'
import SolutionWorkspace from './pages/SolutionWorkspace'
import SelectionWorkspace from './pages/SelectionWorkspace'
import BidAssemblyWorkspace from './pages/BidAssemblyWorkspace'
import AITaskCenter from './pages/AITaskCenter'
import Observability from './pages/Observability'
import PlatformConsole from './pages/PlatformConsole'
import Governance from './pages/Governance'
import RetrospectiveCenter from './pages/RetrospectiveCenter'
import WorkflowDesigner from './pages/WorkflowDesigner'
import Assistant from './pages/Assistant'
import ExternalDispatchCenter from './pages/ExternalDispatchCenter'
import BidKnowledgeCenter from './pages/BidKnowledgeCenter'
import BidAICenter from './pages/BidAICenter'
import BidAgentCenter from './pages/BidAgentCenter'
import BidAgentCollaboration from './pages/BidAgentCollaboration'
import ProposalCenter from './pages/ProposalCenter'
import ProposalGenerationWorkbench from './pages/ProposalGenerationWorkbench'
import PricingCenter from './pages/PricingCenter'
import BidDashboard from './pages/BidDashboard'
import { ToastHost, AISettingsModal } from './components.jsx'
import GlobalSearch from './GlobalSearch.jsx'
import { api } from './api.js'
import { useAuthStore } from './store/authStore'
import {
  HIDDEN_LEGACY_ROUTES,
  LEGACY_DIAGNOSTICS_DEFAULT,
  LEGACY_DIAGNOSTICS_STORAGE_KEY,
} from './navConvergence'
import { currentProjectIdFrom, resolveModulePath } from './commanderNav'

const MODULES = [
  { group: '作战驾驶舱', items: [
    { icon: '🏠', label: '首页总指挥台', path: '/' },
    { icon: '🧭', label: '项目工作台', path: '/projects/1/workspace' },
    { icon: '🎯', label: '项目驾驶舱', path: '/project/1' },
    { icon: '🛰️', label: '作战指挥台', path: '/projects/1/commander' },
    { icon: '🧩', label: '流程编排工作台', path: '/workflow' },
    { icon: '✦', label: '投标智能助手', path: '/assistant' },
  ]},
  { group: '投标作战域', items: [
    { icon: '🏢', label: '投标企业中心', path: '/enterprises' },
    { icon: '🎯', label: '作战项目', path: '/bid-projects' },
    { icon: '📄', label: '招标作战中心', path: '/tenders' },
    { icon: '⏱️', label: '项目时间控制台', path: '/timeline' },
    { icon: '📊', label: '评分拆解中心', path: '/score-cards' },
    { icon: '🧭', label: '投标策略', path: '/tender-strategies' },
    { icon: '📝', label: '方案工作台', path: '/solution-workspace' },
    { icon: '📑', label: '方案生成工作台', path: '/proposal-generation' },
    { icon: '📝', label: '技术方案编制', path: '/proposal' },
    { icon: '❓', label: '澄清问询函', path: '/clarification' },
    { icon: '🤖', label: 'AI 任务确收', path: '/ai-tasks' },
    { icon: '🔄', label: '飞轮复盘回流', path: '/retrospective' },
    { icon: '📡', label: '可观测性', path: '/observability' },
  ]},
  { group: '投标业务', items: [
    { icon: '📁', label: '项目作战中心', path: '/projects', legacy: true, domain: 'project' },
    { icon: '📄', label: '招标文件中心', path: '/biddoc', legacy: true, domain: 'bid_document' },
    { icon: '💼', label: '商务分析中心', path: '/analysis/business' },
    { icon: '⚙️', label: '技术分析中心', path: '/analysis/technical' },
    { icon: '💰', label: '价格分析中心', path: '/analysis/price' },
    { icon: '📊', label: '评审与评分中心', path: '/scores', legacy: true, domain: 'score_item' },
    { icon: '🧭', label: '投标策略中心', path: '/strategy', legacy: true, domain: 'strategy' },
    { icon: '📝', label: '模块化方案编制', path: '/schemes', legacy: true, domain: 'scheme_module' },
    { icon: '🔍', label: '产品寻源中心', path: '/sourcing' },
    { icon: '✅', label: '产品选型中心', path: '/selection', legacy: true, domain: 'product' },
    { icon: '🎯', label: '产品选型工作台', path: '/selection-workspace' },
    { icon: '📚', label: '产品/指标知识库', path: '/knowledge' },
    { icon: '💰', label: '定价与报价工作区', path: '/pricing' },
    { icon: '📦', label: '交付成果包', path: '/delivery' },
    { icon: '📥', label: '招标资料智能导入', path: '/import' },
    { icon: '🧭', label: '平台功能总览与使用指南', path: '/guide' },
    { icon: '💰', label: '价格评审工作台', path: '/price-eval' },
    { icon: '🗂️', label: '历史模板与 AI 编写', path: '/templates' },
    { icon: '🤖', label: 'AI Provider 配置', path: '/ai-providers' },
    { icon: '📤', label: '多格式成果生成', path: '/export' },
    { icon: '📊', label: '跨项目质量看板', path: '/quality-dashboard' },
    { icon: '🚨', label: '质量预警与整改', path: '/quality-alerts' },
    { icon: '📑', label: '商务条款中心', path: '/commercial' },
    { icon: '🧾', label: '成本与报价中心', path: '/cost', legacy: true, domain: 'cost' },
    { icon: '🗂️', label: '投标文件中心', path: '/documents', legacy: true, domain: 'assembly_document' },
    { icon: '📦', label: '投标文件组装', path: '/bid-assembly' },
    { icon: '✉️', label: '问题/问询函中心', path: '/inquiries' },
    { icon: '🏁', label: '项目结果中心', path: '/results' },
  ]},
  { group: '企业资产', items: [
    { icon: '🗃️', label: '企业模板/知识库', path: '/templates/builtin' },
    { icon: '💡', label: '投标知识资产中心', path: '/settings/bid-knowledge-center' },
    { icon: '📈', label: '数据统计与AI决策', path: '/analytics' },
  ]},
  { group: '平台管理', adminOnly: true, items: [
    { icon: '🧠', label: 'AI 平台配置台', path: '/platform' },
    { icon: '🤝', label: 'Agent 协作控制台', path: '/settings/bid-agent-collaboration' },
    { icon: '🛡️', label: '治理中心', path: '/governance' },
    { icon: '👥', label: '用户管理', path: '/users' },
  ]},
]

function getInitials(name) {
  return (name || '?')[0]
}

export function Sidebar({ user, onLogout }) {
  const navigate = useNavigate()
  const location = useLocation()
  const isAdmin = user?.role === 'admin'

  // 006D-R-C1 §4/§5：项目驾驶舱（legacy /project/:id）与作战指挥台（canonical /projects/:projectId/commander）
  // 均以「当前项目」动态解析，杜绝硬编码 /project/1。MODULES 中以 '/project/1'（驾驶舱）与
  // '/projects/1'（指挥台）作为「当前项目根」占位符；此处按当前路由推导真实 projectId。
  const currentProjectId = currentProjectIdFrom(location.pathname)
  const resolvePath = (p) => resolveModulePath(p, currentProjectId)

  const isActive = (it) => {
    const rp = resolvePath(it.path)
    if (it.path === '/') return location.pathname === '/'
    if (rp.endsWith('/commander')) return location.pathname === rp
    if (rp.startsWith('/project/')) return location.pathname === rp
    return location.pathname.startsWith(rp)
  }

  // 不可变过滤（原实现 push 到浅拷贝的嵌套数组，会污染常量 MODULES，
  // 导致 admin 每次重渲染重复插入「用户管理」）。
  // Phase 32 导航收敛（AM-4 阶段 B）：隐藏「已有 canonical replacement」的 legacy
  // 入口（页面/路由/表保留，deep-link 仍可达），杜绝主导航重复入口。
  // 交付口径（2026-10-20）：legacy 页对 canonical 数据为空/降级，默认一律隐藏；
  // 管理员可通过侧边栏底部的 legacy 开关临时开启诊断视图（diagnostic / rollback），
  // 开关状态持久化在 localStorage，非管理员恒定隐藏。
  const [legacyDiagOn, setLegacyDiagOn] = useState(() => {
    try {
      const v = localStorage.getItem(LEGACY_DIAGNOSTICS_STORAGE_KEY)
      return v === null ? LEGACY_DIAGNOSTICS_DEFAULT : v === '1'
    } catch {
      return LEGACY_DIAGNOSTICS_DEFAULT
    }
  })
  const showLegacy = isAdmin && legacyDiagOn
  const toggleLegacyDiag = () =>
    setLegacyDiagOn((v) => {
      const nv = !v
      try { localStorage.setItem(LEGACY_DIAGNOSTICS_STORAGE_KEY, nv ? '1' : '0') } catch { /* 隐私模式忽略 */ }
      return nv
    })
  const modules = MODULES
    .filter((g) => !g.adminOnly || isAdmin)
    .map((g) => ({
      ...g,
      items: g.items.filter(
        (it) => !(it.legacy && !showLegacy && HIDDEN_LEGACY_ROUTES.has(it.path)),
      ),
    }))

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
              <button key={it.label} className={`nav-item ${isActive(it) ? 'active' : ''}`} onClick={() => navigate(resolvePath(it.path))}>
                <span className="ic">{it.icon}</span>{it.label}
                {it.badge && <span className="badge">{it.badge}</span>}
                {/* legacy 诊断入口：已有 canonical 替代页，标记以免被误认为故障 */}
                {it.legacy && !it.badge && <span className="badge-legacy" title="legacy 诊断入口（已有 canonical 替代页）">legacy</span>}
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
        {/* legacy 诊断开关（仅管理员）：默认隐藏 legacy 入口，开启后用于诊断/回滚 */}
        {isAdmin && (
          <button
            className={`legacy-nav-toggle${legacyDiagOn ? ' on' : ''}`}
            onClick={toggleLegacyDiag}
            title="切换 legacy 诊断入口（已有 canonical 替代页，默认隐藏）"
          >legacy</button>
        )}
      </div>
    </aside>
  )
}

export default function App() {
  const [aiOpen, setAiOpen] = useState(false)
  // Phase 13.2：认证态集中到 authStore（authState / user / validate / logout / onPasswordChanged）
  const { authState, user, validate, logout, onPasswordChanged } = useAuthStore()

  // 启动时验证登录态（authStore.validate 为稳定引用，依赖其变化即可）
  useEffect(() => { validate() }, [validate])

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
      return <ForceChangePassword user={user} onChanged={onPasswordChanged} onLogout={logout} />
    }
    return <LoginPage onLoggedIn={validate} />
  }

  return (
    <div className="app">
      <Sidebar user={user} onLogout={logout} />
      <div className="main">
        <header className="topbar">
          <div className="crumb">投标作战一张图</div>
          <GlobalSearch />
          <ProjectContextBar />
          <TenantSwitcher />
          <button className="ai-btn" onClick={() => setAiOpen(true)}>✦ 企业投标智能中枢</button>
        </header>
        <div className="content">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/project/:id" element={<ProjectDashboard />} />
            <Route path="/workbench/:projectId" element={<ScoringWorkbench />} />
            <Route path="/projects/:projectId/workspace" element={<ProjectWorkspace />} />
            <Route path="/guide" element={<PlatformGuide />} />
            <Route path="/price-eval" element={<PriceEvaluation />} />
            <Route path="/templates" element={<TemplateWorkspace />} />
            <Route path="/ai-providers" element={<AiProviders />} />
            <Route path="/export" element={<ExportCenter />} />
            <Route path="/quality-dashboard" element={<QualityDashboard />} />
            <Route path="/quality-alerts" element={<QualityAlerts />} />
            <Route path="/projects/:projectId/commander" element={<CommanderWorkspace />} />
            <Route path="/projects" element={<ProjectCenter />} />
            <Route path="/enterprises" element={<EnterpriseCenter />} />
            <Route path="/bid-projects" element={<BidProjectCenter />} />
            <Route path="/tenders" element={<TenderCenter />} />
            <Route path="/score-cards" element={<ScoringWorkspace />} />
            <Route path="/tender-strategies" element={<StrategyWorkspace />} />
            <Route path="/solution-workspace" element={<SolutionWorkspace />} />
            <Route path="/proposal-generation" element={<ProposalGenerationWorkbench />} />
            <Route path="/ai-tasks" element={<AITaskCenter />} />
            <Route path="/retrospective" element={<RetrospectiveCenter />} />
            <Route path="/workflow" element={<WorkflowDesigner />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/settings/bid-knowledge-center" element={<BidKnowledgeCenter />} />
            <Route path="/settings/bid-ai-center" element={<BidAICenter />} />
            <Route path="/settings/bid-agent-collaboration" element={<BidAgentCollaboration />} />
            <Route path="/projects/:projectId/bid-agent-center" element={<BidAgentCenter />} />
            <Route path="/projects/:projectId/proposal-center" element={<ProposalCenter />} />
            <Route path="/projects/:projectId/pricing-center" element={<PricingCenter />} />
            <Route path="/bid-dashboard" element={<BidDashboard />} />
            <Route path="/observability" element={<Observability />} />
            <Route path="/platform" element={<PlatformConsole />} />
            <Route path="/biddoc" element={<BidDocAnalysis />} />
            <Route path="/analysis/business" element={<AnalysisCenter cat="商务" />} />
            <Route path="/analysis/technical" element={<AnalysisCenter cat="技术" />} />
            <Route path="/analysis/price" element={<AnalysisCenter cat="价格" />} />
            <Route path="/scores" element={<ScoreCenter />} />
            <Route path="/strategy" element={<StrategyCenter />} />
            <Route path="/project-mapping" element={<ProjectMapping />} />
            <Route path="/bid-intel" element={<BidDocIntel />} />
            <Route path="/proposal" element={<TechnicalProposal />} />
            <Route path="/clarification" element={<ClarificationLetter />} />
            <Route path="/schemes" element={<SchemeCenter />} />
            <Route path="/sourcing" element={<SourcingCenter />} />
            <Route path="/selection" element={<SelectionCenter />} />
            <Route path="/selection-workspace" element={<SelectionWorkspace />} />
            <Route path="/knowledge" element={<KnowledgeBase />} />
            <Route path="/pricing" element={<PricingWorkspace />} />
            <Route path="/delivery" element={<DeliveryCenter />} />
            <Route path="/import" element={<ImportWorkspace />} />
            <Route path="/commercial" element={<CommercialCenter />} />
            <Route path="/timeline" element={<TimelineWorkspace />} />
            <Route path="/cost" element={<CostCenter />} />
            <Route path="/documents" element={<DocumentsCenter />} />
            <Route path="/bid-assembly" element={<BidAssemblyWorkspace />} />
            <Route path="/inquiries" element={<InquiryCenter />} />
            <Route path="/results" element={<ResultsCenter />} />
            <Route path="/templates/builtin" element={<TemplatesCenter />} />
            <Route path="/external-dispatch" element={<ExternalDispatchCenter />} />
            <Route path="/analytics" element={<AnalyticsCenter />} />
            <Route path="/users" element={<Users />} />
            <Route path="/governance" element={<Governance />} />
          </Routes>
        </div>
      </div>
      <ToastHost />
      {aiOpen && <AISettingsModal onClose={() => setAiOpen(false)} />}
    </div>
  )
}
