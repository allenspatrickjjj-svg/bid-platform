/**
 * 006D-R — Project Commander Workspace 契约与视图助手（前端，只读投影）。
 *
 * 本模块**绝不构成前端权威**：
 * - 不复制 13 命令注册表、不做 RBAC/租户/readiness/score 判定。
 * - 所有数据均来自服务端 006C 冻结的 3 端点；此处仅做「服务端契约 → 视图模型」的纯翻译，
 *   不新增、不篡改、不伪造任何语义（尤其不得把 AVAILABLE/EMPTY/DEGRADED/UNAVAILABLE
 *   翻写为 ready/complete；不得注入 fake AI 进度 / 在线 / token 成本）。
 *
 * 源状态语义（诚实透传，不可伪造）：
 *   AVAILABLE   可用
 *   EMPTY       权威源返回空（尚无数据）
 *   DEGRADED    源未接线 / 降级（绝不伪造成 ready）
 *   UNAVAILABLE 不可用
 *
 * 命令可用性（冻结 006B 13 命令）：
 *   AVAILABLE / PARTIAL（fail_closed_reason）/ UNAVAILABLE（fail_closed_reason）
 */

/** 通用未知记录（与 api.d.ts 对齐，前端只读消费）。 */
export type UnknownRecord = Record<string, unknown>

// ---- 源状态（与 backend commander/contracts.SourceAvailability 对齐，纯翻译）----
export type SourceAvailability =
  | 'AVAILABLE'
  | 'EMPTY'
  | 'DEGRADED'
  | 'UNAVAILABLE'

// ---- 命令可用性（与 backend commander/contracts.CommandAvailability 对齐）----
export type CommandAvailability = 'AVAILABLE' | 'PARTIAL' | 'UNAVAILABLE'

// ---- 服务端契约形状（冻结 006C 序列化，前端只读消费）----
export interface SourceSnapshot {
  source: string
  availability: SourceAvailability
  reason: string | null
  payload: unknown
}

export interface SituationResponse {
  project_scope: UnknownRecord
  dimensions: Record<string, SourceSnapshot>
}

export interface AttentionItem {
  source: string
  reason: string
  evidence: string | null
  related_object: string | null
  related_command_id: string | null
  related_next_action: string | null
  source_availability: SourceAvailability | null
  severity: string
}

export interface NextAction {
  command_id: string
  reason: string | null
  affected_reference: string | null
  evidence: string | null
  execution_owner: string | null
  availability: CommandAvailability
  human_gate: string | null
  result_authority: string | null
  fail_closed_reason: string | null
}

export interface ActionsResponse {
  situation: SituationResponse
  attention: AttentionItem[]
  next_actions: NextAction[]
}

export type AdvisoryExecutionMode = 'PLATFORM_AI' | 'WORKBUDDY'

/**
 * 前端 advisory 请求的**允许字段**白名单。
 * 服务端 422 fail closed 的 9 个权威键（task_type / business_refs / requested_by /
 * tenant_id / actor / formal_target / provider / model / context_builder）一律禁止上送。
 */
export interface AdvisoryRequestInput {
  execution_mode: AdvisoryExecutionMode
  instruction?: string
  idempotency_key?: string
}

export interface AdvisoryResponse {
  command_id: string
  business_task_type: string
  tender_id: number | null
  executable: boolean
  side_effect: string
  human_gate: string
  result_authority: string
  execution_owner: string
  execution_id: string
  mode: string
  manifest_digest: string
  idempotency_key: string | null
  idempotent: boolean
  created_job_id: number | null
  created_attempt_id: string | null
  note: string
}

// ---- 常量（冻结，前端只读引用）----
/** 唯一可经 advisory-runs 提交的 Commander 命令 ID（CMD-04）。 */
export const ADVISORY_COMMAND_ID = 'advisory.reanalyze.v1'

/** 006C 冻结的 project-scoped Commander API 数量 = 3（GET situation / GET actions / POST advisory-runs）。 */
export const COMMANDER_API_COUNT = 3

/** 恰好 3 个端点的路径模板（供静态门禁与测试断言，无任何 /commands/{id}/execute 之类通用执行端点）。 */
export const COMMANDER_API_PATHS = [
  'GET /api/projects/{project_id}/bid-commander/situation',
  'GET /api/projects/{project_id}/bid-commander/actions',
  'POST /api/projects/{project_id}/bid-commander/advisory-runs',
] as const

/** 服务端 422 fail closed 的客户端禁用权威键（前端绝不上送）。 */
export const COMMANDER_FORBIDDEN_CLIENT_KEYS = [
  'task_type',
  'business_refs',
  'requested_by',
  'tenant_id',
  'actor',
  'formal_target',
  'provider',
  'model',
  'context_builder',
] as const

/** 12 个 SITUATION_DIMENSIONS 的展示标签（仅展示用途，非权威）。 */
export const DIMENSION_LABELS: Record<string, string> = {
  project: '项目基础',
  tender_analysis: '招标分析',
  scoring: '评分拆解',
  strategy: '投标策略',
  selection: '产品选型',
  pricing: '定价报价',
  bid_assembly: '投标文件组装',
  ai_external_execution: 'AI 外部执行',
  workflow: '流程编排',
  deadlines: '截止期限',
  milestones: '关键里程碑',
  results_readiness: '结果就绪度',
}

// ---- 纯函数助手（无副作用、无前端权威、可单测）----

export interface AvailabilityMeta {
  label: string
  /** 设计系统 tone：ok / warn / error / gray。 */
  tone: 'ok' | 'warn' | 'error' | 'gray'
}

/** 源状态元信息（诚实透传：DEGRADED 标注「未接线」，绝不翻写为 ready）。 */
export function sourceAvailabilityMeta(avail: SourceAvailability): AvailabilityMeta {
  // 后端可能返回小写（'available'/'degraded'），必须归一后再匹配，
  // 否则落入 default 分支把英文枚举原样透给用户（开发态痕迹）。
  const key = String(avail ?? '').toUpperCase()
  switch (key) {
    case 'AVAILABLE':
      return { label: '可用', tone: 'ok' }
    case 'EMPTY':
      return { label: '空数据（尚无权威记录）', tone: 'warn' }
    case 'DEGRADED':
      return { label: '降级（源未接线）', tone: 'warn' }
    case 'UNAVAILABLE':
      return { label: '不可用', tone: 'error' }
    default:
      return { label: key ? '状态未知' : '不可用', tone: 'gray' }
  }
}

/** 权威源标识 → 中文名（指挥台「权威源」列）。 */
export const SOURCE_LABELS: Record<string, string> = {
  project: '项目基础',
  tender_analysis: '招标分析',
  scoring: '评分拆解',
  strategy: '投标策略',
  selection: '产品选型',
  pricing: '定价报价',
  bid_assembly: '投标文件组装',
  ai_external_execution: 'AI 外部执行',
  workflow: '流程编排',
  deadlines: '截止期限',
  milestones: '关键里程碑',
  results_readiness: '结果就绪度',
  advisory: '顾问建议',
}

/** 降级/不可用原因码 → 中文说明（未知码按模式兜底翻译，绝不透出英文码）。 */
export const REASON_LABELS: Record<string, string> = {
  'no-canonical-workflow-persistence': '流程编排的持久化能力尚未接入',
  'no-canonical-milestone-model': '关键里程碑模型尚未建立',
  'no-canonical-result-projection-for-project': '暂无该项目级的中标结果投影',
  'source-capability-unavailable': '来源能力不可用（已安全拦截）',
  'no_automated_bid_runtime': '暂无自动执行能力（需人工线下完成）',
}

export function reasonLabel(reason: string | null | undefined): string {
  if (!reason) return ''
  const direct = REASON_LABELS[reason]
  if (direct) return direct
  // 模式兜底：no-canonical-foo-bar → 「平台数据体系暂无 foo bar（未建模）」
  const m = /^no-canonical-(.+)$/.exec(reason)
  if (m && m[1]) return `平台数据体系暂无「${m[1].replace(/-/g, ' ')}」模型`
  return reason
}



/** 13 个命令 → 中文名（界面不直接展示版本化命令 ID）。 */
export const COMMAND_LABELS: Record<string, string> = {
  'commander.situation.inspect.v1': '查看作战态势',
  'commander.attention.list.v1': '查看关注事项',
  'commander.next-actions.plan.v1': '推导下一步行动',
  'advisory.reanalyze.v1': '请求分析建议',
  'advisory.human-review.request.v1': '转交人工评审',
  'inquiry.candidate.materialize.request.v1': '问询立项',
  'automated-bid.observe.v1': '查看协作任务状态',
  'automated-bid.retry.request.v1': '发起受治理重试',
  'workflow.observe.v1': '查看流程状态',
  'reminder.create.request.v1': '创建提醒',
  'external-execution.prepare.v1': '准备外部执行',
  'proposal.external-result-apply.request.v1': '回填外部结果（方案）',
  'commercial.external-result-apply.request.v1': '回填外部结果（商务报价）',
}

export function commandLabel(commandId: string | null | undefined): string {
  if (!commandId) return ''
  const direct = COMMAND_LABELS[commandId]
  if (direct) return direct
  // 后缀匹配：版本前缀可能不同（commander.* / advisory.* 等），以稳定段为准
  for (const [k, v] of Object.entries(COMMAND_LABELS)) {
    const ks = k.split('.')
    const cs = commandId.split('.')
    if (ks.length >= 2 && cs.slice(-2).join('.') === ks.slice(-2).join('.')) return v
  }
  return commandId
}

/** 执行归属 / 人工闸门 / 结果权威 → 中文（registry 元数据为英文标识）。 */
export const EXECUTION_OWNER_LABELS: Record<string, string> = {
  'commander application read-model': '指挥台只读投影（平台主数据）',
  'commander application projection': '指挥台投影（由权威状态推导）',
  'business_ai (routers/business_ai.py + ai_task_registry.py)': '平台 AI 任务体系',
  'human_review (jobs.py / workspace.py / result_pipeline.py)': '平台人工评审流程',
  'inquiry (models.Inquiry + routers/canonical.py)': '平台问询流程',
  'pricing (routers/pricing.py) + routes to quote.review/quote.lock': '定价报价流程（送人工评审/锁定）',
  'solution (models.Solution) + routes to review.accept': '技术方案流程（送人工确认）',
  'external_dispatch (routers/external_dispatch.py + task_package.py)': '外部派发控制面',
  'workflow (workflow_runtime.py + routers/workflow.py GET)': '流程编排运行时',
  NONE: '无（只读）',
}

export const HUMAN_GATE_LABELS: Record<string, string> = {
  'review.accept': '人工确认（方案接受）',
  'quote.lock': '人工确认（报价锁定）',
  'ai_advisory': '人工确认（分析建议）',
  'external_dispatch': '人工确认（外部派发）',
}

export const RESULT_AUTHORITY_LABELS: Record<string, string> = {
  'business_ai (advisory)': '平台 AI 任务体系（建议）',
  'review.accept (human)': '人工确认结果',
  'quote.lock/review (human)': '人工报价评审/锁定结果',
  ExternalDispatch: '外部派发执行结果',
}

/** 执行归属等元数据 → 中文（未知值原样返回）。 */
export function ownerLabel(v: string | null | undefined): string {
  if (!v) return ''
  return EXECUTION_OWNER_LABELS[v] || HUMAN_GATE_LABELS[v] || RESULT_AUTHORITY_LABELS[v] || v
}

/** 失败关闭原因码 → 中文。 */
export const FAIL_CLOSED_LABELS: Record<string, string> = {
  ...REASON_LABELS,
  'no-automated-bid-runtime': '暂无自动执行能力（该操作需人工线下完成）',
  'no-governed-retry-owner': '暂无受治理的重试执行方',
  'reminder-capability-not-available': '提醒能力尚未接入',
  'source-not-wired': '数据来源尚未接入',
  'permission-gap': '当前账号缺少所需权限',
  'missing-tenant-scope': '缺少租户作用域',
  'missing-project-scope': '缺少项目作用域',
  'cross-tenant-mismatch': '跨租户不匹配（已拦截）',
  'cross-project-mismatch': '跨项目不匹配（已拦截）',
  'unknown-command': '未知命令',
  'unknown-version': '未知命令版本',
}

export function failClosedLabel(v: string | null | undefined): string {
  if (!v) return ''
  const direct = FAIL_CLOSED_LABELS[v]
  if (direct) return direct
  // 下划线/连字符两种写法都兼容（no_automated_bid_runtime 与 no-automated-bid-runtime）
  const normalized = v.replace(/_/g, '-')
  const byNorm = FAIL_CLOSED_LABELS[normalized]
  if (byNorm) return byNorm
  return reasonLabel(normalized) || v
}

/** 项目状态码 → 中文（项目状态在数据层为英文枚举，前端负责呈现中文）。 */
export const PROJECT_STATUS_LABELS: Record<string, string> = {
  active: '进行中',
  planning: '筹备中',
  paused: '已暂停',
  completed: '已完成',
  won: '已中标',
  lost: '未中标',
  archived: '已归档',
  // legacy 中文值直接透传
  进行中: '进行中',
  中标: '已中标',
  未中标: '未中标',
  已暂停: '已暂停',
  已完成: '已完成',
}

export function projectStatusLabel(status: string | null | undefined): string {
  if (!status) return ''
  return PROJECT_STATUS_LABELS[status] ?? status
}

export interface CommandAvailabilityView {
  state: 'available' | 'partial' | 'unavailable'
  label: string
  note: string | null
}

/** 命令可用性视图：据 availability + fail_closed_reason 区分 available/partial/unavailable。 */
export function commandAvailabilityView(na: NextAction): CommandAvailabilityView {
  // 与 sourceAvailabilityMeta 一致：大小写归一（后端可能返回小写值）
  const avail = String(na.availability ?? '').toUpperCase()
  switch (avail as NextAction['availability']) {
    case 'AVAILABLE':
      return { state: 'available', label: '可执行', note: null }
    case 'PARTIAL':
      return {
        state: 'partial',
        label: '部分可用',
        note: na.fail_closed_reason || '受限（服务端安全拦截）',
      }
    case 'UNAVAILABLE':
      return {
        state: 'unavailable',
        label: '不可用',
        note: na.fail_closed_reason || '不可用（服务端安全拦截）',
      }
    default:
      return { state: 'unavailable', label: String(na.availability), note: null }
  }
}

/** 是否 Commander advisory 命令（唯一可经 advisory-runs 提交的命令）。 */
export function isAdvisoryCommand(commandId: string): boolean {
  return commandId === ADVISORY_COMMAND_ID
}

export interface SituationRow {
  key: string
  label: string
  source: string
  availability: SourceAvailability
  meta: AvailabilityMeta
  reason: string | null
}

/** Situation → 视图行（保留服务端维度顺序，标注状态语义）。 */
export function buildSituationView(situation: SituationResponse): SituationRow[] {
  const dims = situation?.dimensions ?? {}
  return Object.entries(dims).map(([key, snap]) => ({
    key,
    label: DIMENSION_LABELS[key] || key,
    source: SOURCE_LABELS[snap?.source ?? ''] || snap?.source || '—',
    availability: snap?.availability ?? 'UNAVAILABLE',
    meta: sourceAvailabilityMeta(snap?.availability ?? 'UNAVAILABLE'),
    reason: reasonLabel(snap?.reason) || null,
  }))
}

export interface AttentionRow {
  source: string
  reason: string
  evidence: string | null
  related_object: string | null
  related_command_id: string | null
  related_next_action: string | null
  source_availability: SourceAvailability | null
  source_meta: AvailabilityMeta | null
  severity: string
}

/** Attention → 视图行（保留来源证据，不增不减）。 */
export function buildAttentionView(attention: AttentionItem[]): AttentionRow[] {
  return (attention ?? []).map((a) => ({
    source: SOURCE_LABELS[a.source] || a.source,
    reason: reasonLabel(a.reason) || a.reason,
    evidence: a.evidence ?? null,
    related_object: a.related_object ?? null,
    related_command_id: a.related_command_id ?? null,
    related_next_action: a.related_next_action ?? null,
    source_availability: a.source_availability ?? null,
    source_meta: a.source_availability ? sourceAvailabilityMeta(a.source_availability) : null,
    severity: SEVERITY_LABELS[a.severity] || a.severity,
  }))
}

/** 严重度码 → 中文。 */
export const SEVERITY_LABELS: Record<string, string> = {
  info: '提示',
  warn: '注意',
  warning: '注意',
  error: '风险',
  critical: '严重',
}

export interface NextActionRow extends NextAction {
  label: string
  is_advisory: boolean
  availability_view: CommandAvailabilityView
  interactive: boolean
}

/** Next-Action → 视图行：仅 advisory 且 AVAILABLE 才标记可交互；其余一律 display-only。 */
export function buildNextActionsView(nextActions: NextAction[]): NextActionRow[] {
  return (nextActions ?? []).map((na) => {
    const view = commandAvailabilityView(na)
    const advisory = isAdvisoryCommand(na.command_id)
    return {
      ...na,
      label: na.command_id,
      is_advisory: advisory,
      availability_view: view,
      // 仅「advisory 命令 + AVAILABLE」可经 advisory-runs 提交；其余一律 display-only。
      interactive: advisory && view.state === 'available',
    }
  })
}

/**
 * 构造 advisory-runs 请求体（白名单裁剪，绝不包含任何服务端权威键）。
 * 仅保留 allowed 字段；command_id 默认由服务端补全为 advisory.reanalyze.v1，
 * 前端显式传递亦仅为该常量（与 ADVISORY_COMMAND_ID 一致）。
 */
export function buildAdvisoryPayload(input: AdvisoryRequestInput): Record<string, unknown> {
  // fail closed：任何服务端权威键（即便经类型逃逸传入）一律拒绝，绝不采信或透传。
  const raw = input as unknown as Record<string, unknown>
  const forbiddenPresent = COMMANDER_FORBIDDEN_CLIENT_KEYS.filter((k) => k in raw)
  if (forbiddenPresent.length) {
    throw new Error(`前端不得上送服务端权威键 ${[...forbiddenPresent].sort()}（fail closed）`)
  }
  const payload: Record<string, unknown> = {
    execution_mode: input.execution_mode,
  }
  if (input.instruction && input.instruction.trim()) {
    payload.instruction = input.instruction.trim()
  }
  if (input.idempotency_key && input.idempotency_key.trim()) {
    payload.idempotency_key = input.idempotency_key.trim()
  }
  return payload
}
