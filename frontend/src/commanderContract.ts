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
  switch (avail) {
    case 'AVAILABLE':
      return { label: '可用', tone: 'ok' }
    case 'EMPTY':
      return { label: '空数据（尚无权威记录）', tone: 'warn' }
    case 'DEGRADED':
      return { label: '降级（源未接线）', tone: 'warn' }
    case 'UNAVAILABLE':
      return { label: '不可用', tone: 'error' }
    default:
      return { label: String(avail), tone: 'gray' }
  }
}

export interface CommandAvailabilityView {
  state: 'available' | 'partial' | 'unavailable'
  label: string
  note: string | null
}

/** 命令可用性视图：据 availability + fail_closed_reason 区分 available/partial/unavailable。 */
export function commandAvailabilityView(na: NextAction): CommandAvailabilityView {
  switch (na.availability) {
    case 'AVAILABLE':
      return { state: 'available', label: '可执行', note: null }
    case 'PARTIAL':
      return {
        state: 'partial',
        label: '部分可用',
        note: na.fail_closed_reason || '受限（fail closed）',
      }
    case 'UNAVAILABLE':
      return {
        state: 'unavailable',
        label: '不可用',
        note: na.fail_closed_reason || '不可用（fail closed）',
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
    source: snap?.source ?? '',
    availability: snap?.availability ?? 'UNAVAILABLE',
    meta: sourceAvailabilityMeta(snap?.availability ?? 'UNAVAILABLE'),
    reason: snap?.reason ?? null,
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
    source: a.source,
    reason: a.reason,
    evidence: a.evidence ?? null,
    related_object: a.related_object ?? null,
    related_command_id: a.related_command_id ?? null,
    related_next_action: a.related_next_action ?? null,
    source_availability: a.source_availability ?? null,
    source_meta: a.source_availability ? sourceAvailabilityMeta(a.source_availability) : null,
    severity: a.severity,
  }))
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
