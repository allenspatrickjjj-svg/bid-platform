// Phase 32 — Navigation Convergence (AM-4 阶段 B) 配置与映射表。
//
// 设计原则（与 docs/phase-32-canonical-domain-convergence-spec.md §5 / AM-4 一致）：
// - 仅当某域已有「可工作的 canonical replacement（前端页面已落地且为 SPEC 指定写权威）」时，
//   才将该域的 legacy 侧边栏入口对【普通用户】隐藏；
// - 页面 / 路由 / 表全部保留（不删除）；legacy 路由仍注册 → 深链直达不破坏（非破坏性）；
// - 管理员仍可在主导航看到 legacy 入口（diagnostic / rollback），deep-link 任何角色可用；
// - 无 canonical replacement 的 legacy 能力（NOT_YET_REPLACEABLE）保留为唯一用户入口，不隐藏。
//
// 目标：NO DUPLICATED BUSINESS ENTRY（普通用户侧边栏无 legacy/canonical 双入口），
// 而非 HIDE ALL LEGACY CODE。

export type LegacyDomain =
  | 'project'
  | 'bid_document'
  | 'score_item'
  | 'scheme_module'
  | 'strategy'
  | 'bid_result'
  | 'product'
  | 'inquiry'
  | 'cost'
  | 'analysis'
  | 'assembly_document'

export interface LegacyCanonicalEntry {
  legacyRoute: string
  legacyLabel: string
  canonicalRoute: string | null
  canonicalLabel: string | null
  domain: LegacyDomain
  replacementStatus: 'REPLACED' | 'NOT_YET_REPLACEABLE'
  normalUserVisibility: 'hidden' | 'visible'
  adminDeepLink: boolean
  note: string
}

// 完整映射表：审计与单测共用。REPLACED = 已有 canonical 页面 → 普通用户隐藏 legacy；
// NOT_YET_REPLACEABLE = canonical 域尚无前端页面（Phase 33-39 才落地）→ 保留唯一入口。
export const LEGACY_TO_CANONICAL: readonly LegacyCanonicalEntry[] = [
  {
    legacyRoute: '/documents',
    legacyLabel: '投标文件中心',
    canonicalRoute: '/bid-assembly',
    canonicalLabel: '投标文件组装',
    domain: 'assembly_document',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'Phase 36：canonical assembly 覆盖清单、来源解析、校验、冻结快照、DOCX 与下载；legacy 深链保留',
  },
  {
    legacyRoute: '/projects',
    legacyLabel: '项目作战中心',
    canonicalRoute: '/bid-projects',
    canonicalLabel: '作战项目',
    domain: 'project',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'C1：Project→BizProject 为显式桥；BizProject 为 canonical 项目壳写权威',
  },
  {
    legacyRoute: '/biddoc',
    legacyLabel: '招标文件中心',
    canonicalRoute: '/tenders',
    canonicalLabel: '招标作战中心',
    domain: 'bid_document',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'BidDocument → Tender：Tender 为 canonical 招标写权威',
  },
  {
    legacyRoute: '/scores',
    legacyLabel: '评审与评分中心',
    canonicalRoute: '/score-cards',
    canonicalLabel: '评分拆解中心',
    domain: 'score_item',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'ScoreItem → ScoreCard：ScoreCard 为 canonical 评分标准拆解写权威',
  },
  {
    legacyRoute: '/schemes',
    legacyLabel: '模块化方案编制',
    canonicalRoute: '/solution-workspace',
    canonicalLabel: '方案工作台',
    domain: 'scheme_module',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'SchemeModule → Solution：Solution 体系为 canonical 方案写权威',
  },
  {
    legacyRoute: '/strategy',
    legacyLabel: '投标策略中心',
    canonicalRoute: '/tender-strategies',
    canonicalLabel: '投标策略',
    domain: 'strategy',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: '策略 canonical = TenderStrategy；legacy 无独立策略表，StrategyCenter 读 ScoreItem',
  },
  {
    legacyRoute: '/results',
    legacyLabel: '项目结果中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'bid_result',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: 'BidResult → SubmissionEvidence：canonical 结果域尚无前端页面（Phase 33+）',
  },
  {
    legacyRoute: '/sourcing',
    legacyLabel: '产品寻源中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'product',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: 'Product 主数据 matching/scoring/selection 归 Phase 35（C2）',
  },
  {
    legacyRoute: '/selection',
    legacyLabel: '产品选型中心',
    canonicalRoute: '/selection-workspace',
    canonicalLabel: '产品选型工作台',
    domain: 'product',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'Phase 35：SelectionWorkspace 为 canonical 选型写权威；legacy 路由保留用于管理员诊断与兼容深链',
  },
  {
    legacyRoute: '/knowledge',
    legacyLabel: '产品/指标知识库',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'product',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: '同上，Phase 35',
  },
  {
    legacyRoute: '/cost',
    legacyLabel: '成本与报价中心',
    canonicalRoute: '/pricing',
    canonicalLabel: '定价与报价工作区',
    domain: 'cost',
    replacementStatus: 'REPLACED',
    normalUserVisibility: 'hidden',
    adminDeepLink: true,
    note: 'CostQuote → Quote（Phase 34.8 FINAL AUTHORITY）：/pricing 为 canonical 报价域；' +
          '/cost 保留路由/深链/legacy 代码/legacy API/legacy 表 + 管理员诊断入口',
  },
  {
    legacyRoute: '/analysis/business',
    legacyLabel: '商务分析中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'analysis',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: '分析三域归 Phase 33',
  },
  {
    legacyRoute: '/analysis/technical',
    legacyLabel: '技术分析中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'analysis',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: '分析三域归 Phase 33',
  },
  {
    legacyRoute: '/analysis/price',
    legacyLabel: '价格分析中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'analysis',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: '分析三域归 Phase 33',
  },
  {
    legacyRoute: '/inquiries',
    legacyLabel: '问题/问询函中心',
    canonicalRoute: null,
    canonicalLabel: null,
    domain: 'inquiry',
    replacementStatus: 'NOT_YET_REPLACEABLE',
    normalUserVisibility: 'visible',
    adminDeepLink: true,
    note: 'Inquiry → CanonicalInquiry：工作流深度归 Phase 38/39（C3），前端页面未拆分',
  },
]

// 普通用户侧边栏隐藏的 legacy 域（仅 REPLACED 域）。管理员可见（diagnostic/rollback）。
export const HIDDEN_LEGACY_DOMAINS: ReadonlySet<string> = new Set(
  LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'REPLACED').map((e) => e.domain),
)

// 路由级过滤是主导航收敛的权威集合。同一业务域可能同时包含已替代与未替代能力
// （例如 product 域的 /selection 已被替代，而 /sourcing 仍须保留），因此不能仅按 domain 隐藏。
export const HIDDEN_LEGACY_ROUTES: ReadonlySet<string> = new Set(
  LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'REPLACED').map((e) => e.legacyRoute),
)

// ---------------------------------------------------------------------------
// legacy 诊断视图开关（2026-10-20 交付口径）
// ---------------------------------------------------------------------------
// 原策略为「管理员侧边栏双显 legacy + canonical（diagnostic / rollback）」。
// 但在 canonical 交付库中，这些 legacy 页读的是 legacy 表（对 canonical 数据为空/降级），
// 常驻主导航会被误认为功能故障。因此默认一律隐藏，管理员可通过侧边栏底部开关
// 临时开启诊断视图；路由与页面全部保留，deep-link 任何角色可用（非破坏性）。
export const LEGACY_DIAGNOSTICS_DEFAULT = false
export const LEGACY_DIAGNOSTICS_STORAGE_KEY = 'bid.legacyNav'

// 安全校验：REPLACED 项必须绑定真实 canonicalRoute（防止映射到 '(none)' 仍被隐藏而丢失能力）。
for (const e of LEGACY_TO_CANONICAL) {
  if (e.replacementStatus === 'REPLACED' && !e.canonicalRoute) {
    throw new Error(`REPLACED 项缺少 canonicalRoute：${e.legacyRoute}`)
  }
}
