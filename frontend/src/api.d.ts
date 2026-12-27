/** Phase 13.1 — API runtime 的渐进式 TypeScript 契约。 */

import type {
  SituationResponse,
  ActionsResponse,
  AdvisoryRequestInput,
  AdvisoryResponse,
} from './commanderContract'

export type Id = number | string
export type UnknownRecord = Record<string, unknown>
export type QueryValue = string | number | boolean | null | undefined
export type QueryParams = Record<string, QueryValue>

export interface AuthUser extends UnknownRecord {
  id?: number
  name?: string
  username?: string
  role?: string
  title?: string
  must_change_password?: boolean
}

export interface AuthResponse extends UnknownRecord {
  token: string
  user: AuthUser
  expires_at?: string | null
}

export interface AiMetricTotals extends UnknownRecord {
  calls?: number
  failures?: number
  error_rate?: number
  tokens?: number
  cost?: number
  avg_latency_ms?: number
  p50_latency_ms?: number
  p95_latency_ms?: number
  max_latency_ms?: number
}

export interface AiMetricBucket extends UnknownRecord {
  bucket_start: string
  calls?: number
  failures?: number
  cost?: number
  avg_latency_ms?: number
}

export interface AiMetricsResponse extends UnknownRecord {
  totals: AiMetricTotals
  series: AiMetricBucket[]
  data_quality?: {
    truncated?: boolean
    max_samples?: number
    excluded_without_timestamp?: number
    [key: string]: unknown
  }
}

export interface AiAlert extends UnknownRecord {
  rule: string
  severity: 'warning' | 'critical'
  message: string
  threshold: number
}

export interface AiAlertsResponse extends UnknownRecord {
  health: 'ok' | 'warning' | 'critical'
  alerts: AiAlert[]
  alert_count: number
  critical_count: number
  suppressed_small_sample?: boolean
}

export interface AiPlatformConfigResponse extends UnknownRecord {
  providers?: UnknownRecord[]
  models?: UnknownRecord[]
  routing?: UnknownRecord
  notes?: string[]
}

export interface AgentTool extends UnknownRecord {
  name: string
  description: string
  permission: string
  risk: 'read' | 'write' | 'external'
  requires_task_scope: boolean
  input_schema: UnknownRecord
}

export interface AgentTaskScope extends UnknownRecord {
  task_id: string
  project_id?: Id | null
  objective?: string
  status?: string
  created_at?: string | null
}

export interface AgentToolCall extends UnknownRecord {
  tool: string
  arguments: UnknownRecord
  result: UnknownRecord
}

export interface AgentChatResponse extends UnknownRecord {
  agent_id: string
  task_id: string
  reply: string
  tool_calls: AgentToolCall[]
  tool_call_count: number
  final: false
}

export interface AgentConfirmationIssued extends UnknownRecord {
  confirmation_id: string
  agent_id: string
  tool_name: string
  task_id: string
  status: string
  issued_at: string
  expires_at: string
  ttl_seconds: number
  arguments: UnknownRecord
}

export interface AgentExecutionResponse extends UnknownRecord {
  confirmation_id: string
  agent_id: string
  tool_name: string
  task_id: string
  result: UnknownRecord
  final: false
}

// ---- Business AI Context Preview（Phase 37.2.1，只读契约）----
export interface BusinessAITaskType extends UnknownRecord {
  task_type: string
  business_domain: string
  allowed_execution_modes: string[]
  required_permissions: string[]
  required_authoritative_inputs: string[]
  optional_inputs: string[]
  context_builder: string
  output_type?: string
  review_type?: string
  formal_target?: string | null
  description?: string
}

export interface BusinessAIContextSource extends UnknownRecord {
  category: string
  included: boolean
  required: boolean
  authority_status: string
  source_provenance?: string
  source_version?: string | null
  source_count?: number
  note?: string
}

export interface BusinessAIContextPreview extends UnknownRecord {
  task_type: string
  business_domain: string
  execution_mode: string
  business_target?: UnknownRecord
  context_readiness: string
  included_categories: string[]
  excluded_categories?: string[]
  required_inputs_status?: UnknownRecord
  authoritative_sources: BusinessAIContextSource[]
  knowledge_scope?: UnknownRecord
  missing_required: Array<{ input?: string; category?: string; reason?: string }>
  warnings: string[]
  formal_target?: string | null
  preview_note?: string
}

// ---- Business AI Execution Projection（Phase 37.1，只读投影，非新 authority）----
export interface BusinessAIExecutionView extends UnknownRecord {
  execution_id: string
  mode: string
  job_id?: number | null
  task_type?: string | null
  business_target?: string | null
  status?: string | null
  ux_state?: string
  created_by?: string | null
  created_at?: string | null
  has_result?: boolean
  result_ref?: string | null
  review_status?: string | null
  human_decision?: string | null
  error?: string | null
  attempt_lineage?: UnknownRecord | null
}

// ---- Business AI Launch 响应（Projection + Launcher 元数据）----
export interface BusinessAILaunchResponse extends BusinessAIExecutionView {
  manifest_digest: string
  idempotency_key: string
  idempotent: boolean
}

// ---- Phase 60 废标/否决自查核对状态「招标级」汇总（只读）----
// Phase 62 additive：截止倒计时投影（后端 abolition_check_overview 输出，
// 与 Tender.bid_deadline 同库口径；days_left 为日历日差，负数=已过）。
export type AbolitionDeadlinePressure = 'overdue' | 'critical' | 'soon' | 'normal' | 'none'
export interface AbolitionCheckTenderSummary extends UnknownRecord {
  tender_id: Id
  tender_title: string
  total: number
  satisfied: number
  unsatisfied: number
  unchecked: number
  last_checked_at: string | null
  // Phase 62 additive：投标截止倒计时投影（只读；pressure 仅时间压力，
  // 不构成任何废标/否决判定）
  bid_deadline: string | null
  days_left: number | null
  pressure: AbolitionDeadlinePressure
}
export interface AbolitionCheckOverview extends UnknownRecord {
  tenders: AbolitionCheckTenderSummary[]
  totals: {
    tenders: number
    total: number
    satisfied: number
    unsatisfied: number
    unchecked: number
  }
}

// ---- Phase 53 / D-02 内置官方模板包 ----
export interface BuiltinTemplateSummary extends UnknownRecord {
  code: string
  name: string
  template_type: string
  industry?: string
  summary: string
  chapter_count: number
  source: string
}
export interface BuiltinChapter extends UnknownRecord {
  title: string
  sections: string[]
  guide: string
}
export interface BuiltinTemplateDetail extends BuiltinTemplateSummary {
  chapters: BuiltinChapter[]
}
export interface BuiltinAdoptResult extends UnknownRecord {
  id?: Id
  template_code?: string
  human_approval_state?: string
  adopted: boolean
  source: string
}
// ---- Phase 54 / D-03 AI 决策分歧率报表 ----
export interface DecisionVetoProject extends UnknownRecord {
  project_id: number | null
  suggestions: number
  vetoes: number
  referenced_decisions: number
  veto_rate: number | null
}
export interface DecisionVetoEvent extends UnknownRecord {
  project_id: number | null
  audit_id: number
  ai_suggestion?: string
  human_decision?: string
  suggestion_job?: string
  created_at?: string
}
export interface DecisionVetoReport extends UnknownRecord {
  tenant_id: number
  project_id: number | null
  suggestions: number
  vetoes: number
  referenced_decisions: number
  veto_rate: number | null
  by_project: DecisionVetoProject[]
  veto_events: DecisionVetoEvent[]
}

// Phase 55：招标文件解析一键分发自动填充
export type DocAutofillSectionKey = 'basic' | 'score' | 'abolishments' | 'tasks' | 'inquiries' | 'letters' | 'milestones'

export interface DocAutofillRequest {
  sections: DocAutofillSectionKey[]
  parsed?: UnknownRecord
  document_id?: Id | null
  project_id?: Id | null
  tender_id?: Id | null
  score_card_name?: string
  allow_simulated?: boolean
  replan_milestones?: boolean
}

export interface DocAutofillSectionResult {
  status: 'ok' | 'skipped' | 'error'
  created: number
  skipped: number
  updated?: number
  ids?: UnknownRecord | number[]
  note?: string
}

export interface DocAutofillResult {
  tenant_id: number
  engine: string
  project_id: number | null
  tender_id: number | null
  sections: Record<DocAutofillSectionKey, DocAutofillSectionResult>
  errors: Array<{ section: DocAutofillSectionKey; message: string }>
}

export interface ApiClient {
  login(username: string, password: string): Promise<AuthResponse>
  logout(): Promise<unknown>
  changePassword(currentPassword: string, newPassword: string): Promise<AuthResponse>
  me(): Promise<AuthUser>
  getUsers(): Promise<AuthUser[]>
  createUser(data: UnknownRecord): Promise<AuthUser>
  updateUser(id: Id, data: UnknownRecord): Promise<AuthUser>
  deleteUser(id: Id): Promise<unknown>
  listTenantUsers(tenantId?: Id): Promise<UnknownRecord[]>
  listIdentityBindings(tenantId?: Id): Promise<{ tenant_id: number; count: number; bindings: UnknownRecord[] }>
  bindIdentity(data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  revokeIdentity(data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  getIdentityBindingEvents(userId?: Id, tenantId?: Id): Promise<UnknownRecord>
  systemStatus(): Promise<UnknownRecord>
  bootstrapSystem(bootstrapToken: string): Promise<UnknownRecord>
  listOrphanTenants(): Promise<UnknownRecord[]>
  listSystemUsers(): Promise<UnknownRecord[]>
  bootstrapOrphanTenant(tenantId: Id, targetUserId: Id, reason: string): Promise<UnknownRecord>
  listGovernanceMembers(tenantId?: Id): Promise<UnknownRecord[]>
  listEligibleUsers(tenantId?: Id): Promise<UnknownRecord[]>
  addGovernanceMember(tenantId: Id, userId: Id, actorPassword: string): Promise<UnknownRecord>
  removeGovernanceMember(tenantId: Id, userId: Id, actorPassword: string, reason: string): Promise<UnknownRecord>
  provisionGovernancePrincipal(tenantId: Id, userId: Id, actorPassword: string, initialPassword: string): Promise<UnknownRecord>
  listGovernanceRoles(tenantId?: Id): Promise<UnknownRecord[]>
  createGovernanceRole(tenantId: Id, code: string, name: string, actorPassword: string): Promise<UnknownRecord>
  grantGovernancePermission(tenantId: Id, roleId: Id, permissionCode: string, actorPassword: string): Promise<UnknownRecord>
  grantGovernanceRole(tenantId: Id, tenantUserId: Id, roleId: Id, actorPassword: string): Promise<UnknownRecord>
  governanceEffectivePermissions(tenantId: Id, tenantUserId: Id): Promise<UnknownRecord>
  isLoggedIn(): boolean

  getHome(): Promise<UnknownRecord>
  getProjects(): Promise<UnknownRecord[]>
  getProjectContext(projectId: number): Promise<UnknownRecord>
  projectScoreCards(projectId: number): Promise<UnknownRecord>
  projectAudits(projectId: number, qs?: string): Promise<UnknownRecord>
  projectAssemblies(projectId: number, qs?: string): Promise<UnknownRecord>
  projectArtifacts(projectId: number, qs?: string): Promise<UnknownRecord>
  taskCoverage(projectId: number, taskId: number): Promise<UnknownRecord>
  projectAnalysisItems(projectId: number, domain?: string): Promise<UnknownRecord>
  projectSolutions(projectId: number): Promise<UnknownRecord>
  projectSolutionDetail(projectId: number, solutionId: number): Promise<UnknownRecord>
  getDashboard(id: Id): Promise<UnknownRecord>
  parseProjectBasicInfo(text: string): Promise<ParseBasicInfoResult>
  parseFromDocument(documentId: Id, tenderId?: Id): Promise<ParseBasicInfoResult>
  listTenderDocuments(tenderId: Id): Promise<UnknownRecord[]>
  listOpeningRecords(id: Id, tenderId?: Id): Promise<OpeningRecordsResult>
  addOpeningRecord(id: Id, data: UnknownRecord): Promise<OpeningRecordsResult>
  deleteOpeningRecord(id: Id, recordId: Id): Promise<UnknownRecord>
  getOpeningAnalysis(): Promise<OpeningAnalysis>
  getSampleDoc(): Promise<UnknownRecord>
  getResults(): Promise<UnknownRecord[]>
  getStats(): Promise<UnknownRecord>
  getKnowledge(q?: string): Promise<UnknownRecord[]>
  search(q?: string): Promise<UnknownRecord>
  analyzeDoc(formData: FormData, allowedDocumentIds?: Id[]): Promise<UnknownRecord>
  distributeDocAutofill(payload: DocAutofillRequest): Promise<DocAutofillResult>

  getAIConfig(): Promise<UnknownRecord>
  getAIKnowledgeSources(): Promise<UnknownRecord[]>
  saveAIConfig(data: UnknownRecord): Promise<UnknownRecord>
  testAI(): Promise<UnknownRecord>
  rewriteModule(projectId: Id, module: unknown, category: string, allowedDocumentIds?: Id[]): Promise<UnknownRecord>
  post(url: string, data?: UnknownRecord): Promise<UnknownRecord>
  get(url: string): Promise<UnknownRecord>
  put(url: string, data?: UnknownRecord): Promise<UnknownRecord>
  sourcingSuppliers(): Promise<UnknownRecord>
  sourcingCreateSupplier(payload: UnknownRecord): Promise<UnknownRecord>
  sourcingLinkSupplier(productId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  sourcingProductSuppliers(productId: Id): Promise<UnknownRecord>
  sourcingCandidates(projectId: Id): Promise<UnknownRecord>
  sourcingDeviation(productId: Id): Promise<UnknownRecord>
  selectionSubmit(versionId: Id, payload?: UnknownRecord): Promise<UnknownRecord>
  selectionConfirm(versionId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  sourcingAddToSelection(projectId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  clarificationLetters(projectId: Id): Promise<UnknownRecord>
  createClarification(payload: UnknownRecord): Promise<UnknownRecord>
  getClarification(letterId: Id): Promise<UnknownRecord>
  saveClarification(letterId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  confirmClarification(letterId: Id): Promise<UnknownRecord>
  exportClarification(letterId: Id): Promise<Blob>
  proposalModules(projectId: Id): Promise<UnknownRecord>
  generateModuleDraft(moduleId: Id): Promise<UnknownRecord>
  saveModuleContent(moduleId: Id, content: string, expectedVersion: number): Promise<UnknownRecord>
  suggestStrategy(projectId: Id, item: UnknownRecord): Promise<UnknownRecord>
  // APPLY-01B/C：审批与业务应用
  approveReview(reviewId: string, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  rejectReview(reviewId: string, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  applyReview(reviewId: string, expectedVersion?: number, tenantId?: Id): Promise<UnknownRecord>
  getDocHistory(): Promise<UnknownRecord[]>
  getAgentTools(agentId?: string): Promise<{ tools: AgentTool[]; tool_count: number }>
  getAgentTasks(agentId?: string): Promise<{ tasks: AgentTaskScope[]; task_count: number }>
  chatWithAgent(agentId: string, message: string, taskId: string): Promise<AgentChatResponse>
  issueAgentConfirmation(agentId: string, tool: string, taskId: string, args: UnknownRecord): Promise<AgentConfirmationIssued>
  executeAgentConfirmation(agentId: string, confirmationId: string): Promise<AgentExecutionResponse>

  create(entity: string, data: UnknownRecord): Promise<UnknownRecord>
  update(entity: string, id: Id, data: UnknownRecord): Promise<UnknownRecord>
  remove(entity: string, id: Id): Promise<unknown>
  saveCost(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  saveResult(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  importProducts(projectId: Id, csv: string, mode?: string): Promise<UnknownRecord>
  exportProducts(projectId: Id): Promise<UnknownRecord>
  applyAnalysis(projectId: Id, scoreItems: unknown[], tasks: unknown[]): Promise<UnknownRecord>
  batchTasks(projectId: Id, names: string[], extra?: UnknownRecord): Promise<UnknownRecord>

  listEnterprises(tenantId?: number): Promise<UnknownRecord[]>
  createEnterprise(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  getEnterprise(id: Id): Promise<UnknownRecord>
  listBidProjects(tenantId?: number, enterpriseId?: Id | null): Promise<UnknownRecord[]>
  createBidProject(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  getBidProject(id: Id): Promise<UnknownRecord>
  updateBidProject(tenantId: number, projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  deleteBidProject(tenantId: number, projectId: Id): Promise<UnknownRecord>
  listTenders(tenantId?: number): Promise<UnknownRecord[]>
  createTender(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  // Business AI Context Preview（Phase 37.2.1，只读）
  listBusinessAITaskTypes(tenantId?: number): Promise<{ task_types: BusinessAITaskType[]; count: number }>
  previewBusinessAIContext(payload: UnknownRecord, tenantId?: number): Promise<BusinessAIContextPreview>
  // Business AI Execution Launcher（Phase 37.3）
  executeBusinessAI(payload: UnknownRecord, tenantId?: number): Promise<BusinessAILaunchResponse>
  getTender(id: Id): Promise<UnknownRecord>
  listTenderSections(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  createTenderSection(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  listTenderRequirements(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  createTenderRequirement(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  setTenderRequirementCheck(tenderId: Id, requirementId: Id, checkStatus: string): Promise<UnknownRecord>
  // Phase 60：废标/否决自查项核对状态「招标级」汇总（只读，需 tender.read）
  getAbolitionCheckOverview(tenantId?: number): Promise<AbolitionCheckOverview>
  listTenderDocuments(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  createTenderDocument(id: Id, data: UnknownRecord): Promise<UnknownRecord>

  listScoreCards(tenantId?: number): Promise<UnknownRecord[]>
  createScoreCard(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  getScoreCard(id: Id, tenantId?: number): Promise<UnknownRecord>
  listScoreItems(cardId: Id, tenantId?: number): Promise<UnknownRecord[]>
  createScoreItem(cardId: Id, data: UnknownRecord): Promise<UnknownRecord>
  updateScoreItem(itemId: Id, data: UnknownRecord): Promise<UnknownRecord>
  getWeighted(cardId: Id, tenantId?: number): Promise<UnknownRecord>

  listStrategies(tenantId?: number): Promise<UnknownRecord[]>
  listApprovedStrategies(tenantId?: number): Promise<UnknownRecord[]>
  createStrategy(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  getStrategy(id: Id, tenantId?: number): Promise<UnknownRecord>
  getStrategySwot(id: Id, tenantId?: number): Promise<UnknownRecord>
  addOpportunity(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  addRisk(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  addStrength(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  addWeakness(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  generateSwotFromScoreCard(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  listCapabilities(tenantId?: number): Promise<UnknownRecord[]>
  createCapability(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  generateSwotFromCapabilities(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  submitStrategy(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  approveStrategy(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  rejectStrategy(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  listStrategyVersions(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  getApprovedVersion(id: Id, tenantId?: number): Promise<UnknownRecord | null>

  listSolutions(tenantId?: number): Promise<UnknownRecord[]>
  createSolution(tenantId: number, data: UnknownRecord): Promise<UnknownRecord>
  getSolution(id: Id, tenantId?: number): Promise<UnknownRecord>
  listChapters(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  createChapter(id: Id, data: UnknownRecord): Promise<UnknownRecord>
  createSection(chapterId: Id, data: UnknownRecord): Promise<UnknownRecord>
  writeSectionContent(solutionId: Id, sectionId: Id, data: UnknownRecord): Promise<UnknownRecord>
  listSolutionVersions(id: Id, tenantId?: number): Promise<UnknownRecord[]>
  runReview(solutionId: Id, data: UnknownRecord): Promise<UnknownRecord>
  scoreCardCompleteness(cardId: Id): Promise<{
    expected_total: number; actual_total: number; delta: number
    complete: boolean; status: string; item_count: number
  }>
  confirmScoreCard(cardId: Id): Promise<UnknownRecord>
  createImportSession(): Promise<{ id: number; status: string }>
  addImportSource(sessionId: Id, file?: File, text?: string): Promise<{ source_id: number; sha256: string }>
  parseImportSession(sessionId: Id): Promise<UnknownRecord>
  getImportSession(sessionId: Id): Promise<UnknownRecord>
  patchImportField(fieldId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  commitImportSession(sessionId: Id): Promise<{ project_id: number; idempotent: boolean }>
  workbenchOverview(projectId: Id): Promise<UnknownRecord>
  workbenchSummary(projectId: Id): Promise<{ content: string; exists: boolean }>
  generateWorkbenchSummary(projectId: Id): Promise<{ content: string }>
  saveWorkbenchSummary(projectId: Id, content: string): Promise<UnknownRecord>
  workbenchOutline(projectId: Id): Promise<UnknownRecord>
  generateWorkbenchOutline(projectId: Id): Promise<UnknownRecord>
  workbenchTasks(projectId: Id): Promise<UnknownRecord>
  createWorkbenchTask(projectId: Id, payload: UnknownRecord): Promise<{ id: number; existing: boolean }>
  updateWorkbenchTask(taskId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  workbenchTaskDiff(taskId: Id, fromVersion?: number, toVersion?: number): Promise<UnknownRecord>
  workbenchTaskVersions(taskId: Id): Promise<UnknownRecord>
  workbenchProgress(projectId: Id): Promise<UnknownRecord>
  claimTask(taskId: Id): Promise<UnknownRecord>
  setClaimStatus(taskId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  claimBrief(taskId: Id): Promise<{ text: string }>
  qualityAlerts(qs: string): Promise<UnknownRecord>
  createRemediation(payload: UnknownRecord): Promise<UnknownRecord>
  updateRemediation(id: Id, payload: UnknownRecord): Promise<UnknownRecord>
  qualityCompare(taskId: Id, fromId?: Id, toId?: Id): Promise<UnknownRecord>
  qualityDashboard(): Promise<UnknownRecord>
  qualitySubmitCheck(taskId: Id): Promise<{ blocked: boolean; score: number; threshold: number; message: string; override: boolean }>
  qualityOverride(taskId: Id, reason: string): Promise<UnknownRecord>
  qualityHistory(taskId: Id): Promise<UnknownRecord>
  qualityScore(taskId: Id): Promise<UnknownRecord>
  qualitySkeleton(kind: string): Promise<{ skeleton: UnknownRecord; text: string }>
  qualityProject(projectId: Id): Promise<UnknownRecord>
  qualityItem(projectId: Id, itemId: Id): Promise<UnknownRecord>
  qualityBrief(projectId: Id, itemId: Id): Promise<{ text: string }>
  exportOptions(projectId: Id): Promise<UnknownRecord>
  exportPreview(projectId: Id, payload: UnknownRecord): Promise<UnknownRecord>
  exportGenerate(projectId: Id, payload: UnknownRecord): Promise<Blob>
  aiProviders(): Promise<UnknownRecord>
  aiProviderCreate(payload: UnknownRecord): Promise<UnknownRecord>
  aiProviderUpdate(id: Id, payload: UnknownRecord): Promise<UnknownRecord>
  aiProviderDelete(id: Id): Promise<UnknownRecord>
  aiProviderTest(id: Id): Promise<{ ok: boolean; error?: string }>
  aiAuthoringPreview(payload: UnknownRecord): Promise<UnknownRecord>
  aiAuthoringRun(requestId: string, confirmed: boolean, extra?: UnknownRecord): Promise<UnknownRecord>
  aiAuthoringCancel(requestId: string): Promise<UnknownRecord>
  templateKinds(): Promise<UnknownRecord>
  templateList(kind?: string, q?: string): Promise<UnknownRecord>
  templateBatch(files: File[], meta: UnknownRecord): Promise<UnknownRecord>
  templateContinuations(id: Id): Promise<UnknownRecord>
  decideContinuation(id: Id, mergeId: Id, action: 'merge' | 'keep', note?: string): Promise<UnknownRecord>
  templateReuse(id: Id, projectId: Id, scoreItemId: Id): Promise<UnknownRecord>
  templateDetail(id: Id): Promise<UnknownRecord>
  templateConfirm(id: Id): Promise<UnknownRecord>
  templateMatch(projectId: Id, scoreItemId: Id): Promise<UnknownRecord>
  templateUpload(file: File, meta: UnknownRecord): Promise<UnknownRecord>
  workbenchTaskpack(projectId: Id, payload: UnknownRecord): Promise<{ text: string }>
  importExternalDraft(taskId: Id, content: string, note?: string): Promise<UnknownRecord>
  priceMethods(): Promise<UnknownRecord>
  priceCurve(payload: UnknownRecord): Promise<UnknownRecord>
  priceQuotes(projectId: Id): Promise<{ rows: UnknownRecord[]; note: string }>
  priceExportXlsx(projectId: Id, payload: UnknownRecord): Promise<Blob>
  priceExportPptx(projectId: Id, payload: UnknownRecord): Promise<Blob>
  priceProjectContext(projectId: Id): Promise<UnknownRecord>
  priceSimulate(payload: UnknownRecord): Promise<UnknownRecord>
  platformInfo(): Promise<{ version: string; commit: string; db_revision: string | null; env: string; mode: string; deployed: Record<string, boolean>; table_count: number }>
  myTenants(): Promise<{ tenants: Array<{ id: number; code: string; name: string }> }>
  listReviews(solutionId: Id, tenantId?: number): Promise<UnknownRecord[]>
  getReview(id: Id, tenantId?: number): Promise<UnknownRecord>
  runSimulate(solutionId: Id, data: UnknownRecord): Promise<UnknownRecord>
  listSimulations(solutionId: Id, tenantId?: number): Promise<UnknownRecord[]>
  getSimulation(id: Id, tenantId?: number): Promise<UnknownRecord>
  processJob(jobId: Id): Promise<UnknownRecord>
  humanReviewJob(jobId: Id, decision: string, reviewedBy: Id): Promise<UnknownRecord>
  getJobAssessment(jobId: Id, tenantId?: number): Promise<UnknownRecord>
  listJobReviews(jobId: Id, tenantId?: number): Promise<UnknownRecord[]>
  jobChain(jobId: Id, tenantId?: Id): Promise<UnknownRecord>
  listJobs(tenantId?: number, status?: string | null, projectId?: number | string | null): Promise<UnknownRecord[]>

  listTraces(tenantId?: number, params?: QueryParams): Promise<UnknownRecord[]>
  traceSummary(tenantId?: number, params?: QueryParams): Promise<UnknownRecord>
  getTrace(traceId: Id, tenantId?: number): Promise<UnknownRecord>
  aiPlatformConfig(): Promise<AiPlatformConfigResponse>
  aiPlatformUpdate(kind: string, payload: UnknownRecord): Promise<AiPlatformConfigResponse>
  aiPlatformProbe(body: UnknownRecord): Promise<ProviderProbeResponse>
  aiAlerts(tenantId?: number, params?: QueryParams): Promise<AiAlertsResponse>
  aiMetrics(tenantId?: number, params?: QueryParams): Promise<AiMetricsResponse>
  listAudits(tenantId?: number, params?: QueryParams): Promise<UnknownRecord[]>

  runFlywheel(tenantId: number, tenderId: Id, extra?: UnknownRecord): Promise<UnknownRecord>
  depositKnowledge(tenantId: number, tenderId: Id, extra?: UnknownRecord): Promise<UnknownRecord>
  listKnowledgeBases(tenantId?: number): Promise<UnknownRecord[]>
  listKbDocuments(kbId: Id, tenantId?: number): Promise<UnknownRecord[]>

  getWorkflowCatalog(): Promise<UnknownRecord>
  validateWorkflow(definition: UnknownRecord): Promise<UnknownRecord>
  runWorkflow(definition: UnknownRecord): Promise<UnknownRecord>
  getWorkflowTemplates(): Promise<UnknownRecord[]>
  instantiateWorkflowTemplate(templateId: string, overrides?: UnknownRecord): Promise<UnknownRecord>
  listBidArtifacts(projectId: Id, tenantId?: number): Promise<UnknownRecord[]>
  createBidArtifact(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  getBidDecision(projectId: Id, tenantId?: number): Promise<UnknownRecord | null>
  decideBid(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  submitBidSnapshot(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  listBidSnapshots(projectId: Id, tenantId?: number): Promise<UnknownRecord[]>
  createBidResult(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  listBidResults(projectId: Id, tenantId?: number): Promise<UnknownRecord[]>
  listQuoteSnapshots(projectId: Id, tenantId?: number): Promise<UnknownRecord[]>
  createQuoteSnapshot(projectId: Id, data: UnknownRecord): Promise<UnknownRecord>
  listExternalDispatches(tenantId?: number): Promise<UnknownRecord[]>
  createExternalDispatch(data: UnknownRecord): Promise<UnknownRecord>

  /* Phase 53 — D-02 内置官方模板包（前端入口） */
  listBuiltinTemplates(): Promise<BuiltinTemplateSummary[]>
  getBuiltinTemplate(code: string): Promise<BuiltinTemplateDetail>
  adoptBuiltinTemplate(code: string, tenantId?: number): Promise<BuiltinAdoptResult>
  getDecisionVetoReport(projectId?: Id | null, tenantId?: number): Promise<DecisionVetoReport>

  /* Phase 33 — Structured Tender Analysis */
  getAnalysisSummary(tenderId: Id, tenantId?: Id): Promise<UnknownRecord>
  listAnalysisVersions(tenderId: Id, tenantId?: Id): Promise<UnknownRecord>
  getAnalysisVersion(tenderId: Id, versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  createAnalysisVersion(tenderId: Id, data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  editAnalysisItem(itemId: Id, data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  confirmAnalysisVersion(versionId: Id, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  submitAnalysisVersion(versionId: Id, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  supersedeAnalysisVersion(versionId: Id, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  linkAnalysisScore(itemId: Id, scoreItemId: Id, tenantId?: Id): Promise<UnknownRecord>
  linkAnalysisStrategy(itemId: Id, strategyId: Id, tenantId?: Id): Promise<UnknownRecord>
  listCanonicalTenders(tenantId?: Id): Promise<UnknownRecord>
  listCanonicalProducts(tenantId?: Id): Promise<any>

  /* Phase 34 — Pricing & Quote Engine */
  ensureQuote(tenderId: Id, data?: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  getQuote(tenderId: Id, tenantId?: Id): Promise<UnknownRecord>
  createQuoteVersion(tenderId: Id, data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  listQuoteVersions(tenderId: Id, tenantId?: Id): Promise<UnknownRecord>
  getQuoteVersion(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  previewQuoteFromAnalysis(tenderId: Id, analysisVersionId: Id, tenantId?: Id): Promise<UnknownRecord>
  deliveryPackages(projectId: string): Promise<UnknownRecord>
  deliveryPackage(id: Id): Promise<UnknownRecord>
  createDeliveryPackage(payload: UnknownRecord): Promise<UnknownRecord>
  upsertDeliveryItem(id: Id, payload: UnknownRecord): Promise<UnknownRecord>
  freezeDeliveryPackage(id: Id): Promise<UnknownRecord>
  quoteComparison(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  chooseQuoteOffer(versionId: Id, payload: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  addQuoteItem(versionId: Id, data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  editQuoteItem(itemId: Id, data: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  deleteQuoteItem(itemId: Id, tenantId?: Id): Promise<UnknownRecord>
  bindQuoteAnalysis(versionId: Id, analysisVersionId: Id, tenantId?: Id): Promise<UnknownRecord>
  calculateQuoteVersion(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  submitQuoteVersion(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  reviewQuoteVersion(versionId: Id, approve?: boolean, tenantId?: Id): Promise<UnknownRecord>
  lockQuoteVersion(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  createQuoteRevision(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  createQuoteSnapshot(versionId: Id, tenantId?: Id): Promise<UnknownRecord>
  verifyQuoteSnapshot(versionId: Id, snapshotId: Id, tenantId?: Id): Promise<UnknownRecord>

  /* Phase 35 — Product Selection & Indicator Matching（canonical 选型域） */
  ensureSelection(tenderId: Id, tenantId?: Id): Promise<any>
  getSelectionVersions(selectionId: Id, tenantId?: Id): Promise<any>
  listRetrospectives(params?: string, tenantId?: Id): Promise<{ items: any[]; total: number }>
  createRetrospective(payload: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  getRetrospective(id: Id, tenantId?: Id): Promise<UnknownRecord>
  patchRetrospective(id: Id, payload: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  addRetroFinding(id: Id, payload: UnknownRecord, tenantId?: Id): Promise<UnknownRecord>
  submitRetrospective(id: Id, tenantId?: Id): Promise<UnknownRecord>
  confirmRetrospective(id: Id, tenantId?: Id): Promise<UnknownRecord>
  rejectRetrospective(id: Id, reason: string, tenantId?: Id): Promise<UnknownRecord>
  depositRetrospective(id: Id, tenantId?: Id): Promise<UnknownRecord>
  /* REPAIR-47A-08 — 案例中心（来源为已确认复盘） */
  listCases(params?: string, tenantId?: Id): Promise<{ items: any[]; total: number; count: number }>
  getCase(kind: 'success' | 'failure', caseId: Id, tenantId?: Id): Promise<UnknownRecord>
  listSelections(params?: string, tenantId?: Id): Promise<{ items: any[]; total: number; count: number }>
  getAuthoritativeVersion(selectionId: Id, tenantId?: Id): Promise<any>
  createSelectionVersion(selectionId: Id, data?: UnknownRecord, tenantId?: Id): Promise<any>
  getSelectionVersion(versionId: Id, tenantId?: Id): Promise<any>
  buildSelectionRequirements(versionId: Id, analysisVersionId: Id, tenantId?: Id): Promise<any>
  addSelectionRequirement(versionId: Id, data: UnknownRecord, tenantId?: Id): Promise<any>
  addSelectionCandidate(versionId: Id, canonicalProductId: Id, tenantId?: Id): Promise<any>
  upsertSelectionMatch(versionId: Id, data: UnknownRecord, tenantId?: Id): Promise<any>
  reviewSelectionMatch(matchId: Id, data: UnknownRecord, tenantId?: Id): Promise<any>
  submitSelectionVersion(versionId: Id, tenantId?: Id): Promise<any>
  confirmSelectionVersion(versionId: Id, candidateId: Id, rationale?: string, tenantId?: Id): Promise<any>
  createSelectionRevision(versionId: Id, tenantId?: Id): Promise<any>
  getSelectionSnapshot(snapshotId: Id, tenantId?: Id): Promise<any>
  verifySelectionSnapshot(snapshotId: Id, tenantId?: Id): Promise<any>
  linkQuoteItemSnapshot(quoteItemId: Id, snapshotId: Id, tenantId?: Id): Promise<any>
  ensureBidAssembly(tenderId: Id, tenantId?: Id): Promise<any>
  getBidAssembly(assemblyId: Id, tenantId?: Id): Promise<any>
  createBidAssemblyVersion(assemblyId: Id, tenantId?: Id): Promise<any>
  reviseBidAssembly(versionId: Id, tenantId?: Id): Promise<any>
  addBidManifestItem(versionId: Id, data: UnknownRecord, tenantId?: Id): Promise<any>
  bindBidAssemblySource(itemId: Id, sourceType: string, sourceId: Id, tenantId?: Id): Promise<any>
  validateBidAssembly(versionId: Id, tenantId?: Id): Promise<any>
  submitBidAssemblyReview(versionId: Id, tenantId?: Id): Promise<any>
  freezeBidAssembly(versionId: Id, tenantId?: Id): Promise<any>
  downloadBidArtifact(artifactId: Id, tenantId?: Id): Promise<Blob>

  /* 006D-R — Project Commander Workspace（恰好 3 个 project-scoped 端点） */
  getCommanderSituation(projectId: Id): Promise<SituationResponse>
  getCommanderActions(projectId: Id): Promise<ActionsResponse>
  createCommanderAdvisory(projectId: Id, payload: Record<string, unknown>): Promise<AdvisoryResponse>

  /* Phase 37 — Commercial Terms（最小 canonical 商务域） */
  saveCommercialTerm(tenderId: Id, data?: UnknownRecord, tenantId?: Id): Promise<CommercialTerm>
  getCommercialTerm(tenderId: Id, tenantId?: Id): Promise<CommercialTerm>
  submitCommercialTerm(termId: Id, tenantId?: Id): Promise<CommercialTerm>
  approveCommercialTerm(termId: Id, tenantId?: Id): Promise<CommercialTerm>

  /* Phase 38 — 项目时间控制（里程碑倒排 + 站内提醒） */
  msListMilestones(params?: MilestoneQuery, tenantId?: Id): Promise<MilestoneListResult>
  msCreateMilestone(data: MilestoneCreateInput, tenantId?: Id): Promise<Milestone>
  msUpdateMilestone(id: Id, data: MilestoneUpdateInput, tenantId?: Id): Promise<Milestone>
  msCompleteMilestone(id: Id, data?: { actual_at?: string | null }, tenantId?: Id): Promise<Milestone>
  msCancelMilestone(id: Id, tenantId?: Id): Promise<Milestone>
  msBackplan(data: BackplanInput, tenantId?: Id): Promise<BackplanResult>
  rmListReminders(params?: ReminderQuery, tenantId?: Id): Promise<ReminderListResult>
  rmCreateReminder(data: ReminderCreateInput, tenantId?: Id): Promise<Reminder>
  rmCancelReminder(id: Id, tenantId?: Id): Promise<Reminder>
  rmDismissReminder(id: Id, tenantId?: Id): Promise<Reminder>
  rmScanReminders(data?: { now?: string | null }, tenantId?: Id): Promise<ReminderScanResult>

  /* Phase 39.1 — 递交/封装/开标物流留痕 */
  lgListRecords(params?: LogisticsQuery, tenantId?: Id): Promise<LogisticsListResult>
  lgCreateRecord(data: LogisticsCreateInput, tenantId?: Id): Promise<LogisticsRecord>
  lgConfirmRecord(id: Id, data?: LogisticsConfirmInput, tenantId?: Id): Promise<LogisticsRecord>
  lgCancelRecord(id: Id, tenantId?: Id): Promise<LogisticsRecord>
  lgProgress(tenderId: Id, tenantId?: Id): Promise<LogisticsProgress>

  /* Phase 39.2 — 问询函（AI 起草 advisory） */
  inqListLetters(params?: InquiryLetterQuery, tenantId?: Id): Promise<InquiryLetterListResult>
  inqCreateLetter(data: InquiryLetterCreateInput, tenantId?: Id): Promise<InquiryLetter>
  inqUpdateLetter(id: Id, data: InquiryLetterUpdateInput, tenantId?: Id): Promise<InquiryLetter>
  inqDraftLetter(id: Id, tenantId?: Id): Promise<InquiryLetterDraftResult>
  inqSendLetter(id: Id, data?: { sent_channel?: string }, tenantId?: Id): Promise<InquiryLetter>
  inqReplyLetter(id: Id, data: { reply_body: string; reply_ref?: string }, tenantId?: Id): Promise<InquiryLetter>
  inqCloseLetter(id: Id, tenantId?: Id): Promise<InquiryLetter>
  inqCancelLetter(id: Id, tenantId?: Id): Promise<InquiryLetter>

  /* Phase 39.3 — 指标自动比对（advisory 只读） */
  matchEvaluate(
    data: { selection_version_id?: Id; tender_id?: Id },
    tenantId?: Id,
  ): Promise<MatchEvaluationResult>
  matchAiAssist(
    data: { selection_version_id: Id; requirement_id: Id; candidate_id: Id },
    tenantId?: Id,
  ): Promise<MatchAiAssistResult>
}

/** Phase 39.1 — 物流记录类型（与后端 LOGISTICS_RECORD_TYPES 一一对应）。 */
export type LogisticsRecordType =
  | 'package' | 'upload_receipt' | 'final_submit' | 'opening'

export type LogisticsStatus = 'planned' | 'done' | 'cancelled'
export type LogisticsChannel = 'electronic' | 'onsite' | 'courier'

export interface LogisticsRecord {
  id: number
  tenant_id: number
  tender_id?: number | null
  milestone_id?: number | null
  record_type: LogisticsRecordType
  record_label?: string | null
  status: LogisticsStatus
  status_label?: string | null
  occurred_at?: string | null
  carrier?: string | null
  tracking_no?: string | null
  receipt_no?: string | null
  receipt_channel?: LogisticsChannel | null
  location?: string | null
  handler?: string | null
  note?: string | null
  confirmed_by?: string | null
  confirmed_at?: string | null
  created_by?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface LogisticsQuery {
  tender_id?: Id
  milestone_id?: Id
  record_type?: LogisticsRecordType
  tenant_id?: Id
}

export interface LogisticsCreateInput extends UnknownRecord {
  record_type: LogisticsRecordType
  tender_id?: Id
  milestone_id?: Id
  occurred_at?: string
  carrier?: string
  tracking_no?: string
  receipt_no?: string
  receipt_channel?: LogisticsChannel
  location?: string
  handler?: string
  note?: string
}

export interface LogisticsConfirmInput extends UnknownRecord {
  occurred_at?: string
  receipt_no?: string
  receipt_channel?: LogisticsChannel
  carrier?: string
  tracking_no?: string
  location?: string
  handler?: string
  note?: string
}

export interface LogisticsListResult {
  items: LogisticsRecord[]
  total: number
}

export interface LogisticsProgressStep {
  record_type: LogisticsRecordType
  label: string
  done: boolean
}

export interface LogisticsProgress {
  tender_id: number
  steps: LogisticsProgressStep[]
  done_count: number
  total: number
  next_missing: string | null
  complete: boolean
}

/** Phase 39.2 — 问询函（canonical 域）。 */
export type InquiryLetterStatus = 'DRAFT' | 'SENT' | 'REPLIED' | 'CLOSED' | 'CANCELLED'

export interface InquiryLetter {
  id: number
  tenant_id: number
  tender_id?: number | null
  project_id?: number | null
  reference_no?: string | null
  topic: string
  source_ref?: string | null
  question: string
  draft_body?: string | null
  ai_engine?: string | null
  ai_note?: string | null
  status: InquiryLetterStatus
  sent_at?: string | null
  sent_by?: string | null
  sent_channel?: string | null
  reply_body?: string | null
  replied_at?: string | null
  reply_ref?: string | null
  created_by?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface InquiryLetterQuery {
  tender_id?: Id
  status?: InquiryLetterStatus
  tenant_id?: Id
}

export interface InquiryLetterCreateInput extends UnknownRecord {
  topic: string
  question: string
  tender_id?: Id
  project_id?: Id
  source_ref?: string
  reference_no?: string
  draft_body?: string
}

export interface InquiryLetterUpdateInput extends UnknownRecord {
  topic?: string
  question?: string
  source_ref?: string | null
  reference_no?: string | null
  draft_body?: string | null
}

export interface InquiryLetterDraftResult extends InquiryLetter {
  engine?: string | null
  note?: string | null
}

export interface InquiryLetterSummary {
  tender_id: number | null
  total: number
  counts: Record<string, number>
  awaiting_reply?: number
  ready_to_close?: number
}

export interface InquiryLetterListResult {
  items: InquiryLetter[]
  total: number
  summary: InquiryLetterSummary
}

/** Phase 39.3 — 指标自动比对（advisory）。 */
export interface MatchEvaluationItem {
  candidate_id: number
  candidate_name?: string | null
  canonical_product_id: number
  requirement_id: number
  requirement?: string | null
  required_value?: string | null
  unit?: string | null
  operator?: string | null
  enforcement?: string | null
  spec_id: number | null
  actual_value?: string | null
  compliance_status: 'COMPLIANT' | 'UNKNOWN' | 'PARTIAL' | 'DEVIATION' | 'NOT_COMPLIANT'
  deviation?: string | null
  suggestion: string
  linked: boolean
}

export interface MatchEvaluationResult {
  selection_version_id: number
  status: string
  requirements: number
  candidates: number
  pairs: number
  counts: Record<string, number>
  items: MatchEvaluationItem[]
  advisory_only: boolean
  note: string
}

export interface MatchAiAssistResult {
  selection_version_id: number
  requirement_id: number
  candidate_id: number
  deterministic_status: string
  deterministic_deviation?: string | null
  engine: string
  note: string
  suggestion: {
    verdict?: string
    reason?: string
    actions?: string[]
    requirement?: string | null
    actual_value?: string | null
  }
  advisory_only: boolean
}

/** Phase 38 — 里程碑类型（与后端 MILESTONE_TYPES 一一对应）。 */
export type MilestoneType =
  | 'finalize' | 'print' | 'package' | 'depart' | 'arrive' | 'upload' | 'submit'

export type MilestoneStatus = 'pending' | 'done' | 'missed' | 'cancelled'

export interface Milestone {
  id: number
  tenant_id: number
  biz_project_id?: number | null
  tender_id?: number | null
  milestone_type: MilestoneType
  title: string
  planned_at?: string | null
  actual_at?: string | null
  buffer_minutes?: number | null
  location?: string | null
  transport?: string | null
  lodging?: string | null
  ca_ukey?: string | null
  status: MilestoneStatus
  created_by?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface MilestoneQuery {
  tender_id?: Id
  biz_project_id?: Id
  tenant_id?: Id
}

export interface MilestoneCreateInput extends UnknownRecord {
  milestone_type: MilestoneType
  title?: string
  planned_at?: string
  buffer_minutes?: number
  tender_id?: Id
  biz_project_id?: Id
  location?: string
  transport?: string
  lodging?: string
  ca_ukey?: string
}

export interface MilestoneUpdateInput extends UnknownRecord {
  title?: string
  planned_at?: string | null
  buffer_minutes?: number
  location?: string | null
  transport?: string | null
  lodging?: string | null
  ca_ukey?: string | null
}

export interface BackplanInput extends UnknownRecord {
  tender_id: Id
  replan?: boolean
  anchor?: string | null
  buffer_overrides?: Record<string, number> | null
}

export interface BackplanResult {
  tender_id: number
  anchor: string
  replanned: boolean
  created: number
  updated: number
  skipped: number
  milestones: Milestone[]
}

export interface MilestoneListResult {
  items: Milestone[]
  total: number
}

export type ReminderStatus = 'pending' | 'sent' | 'cancelled' | 'dismissed'

export interface Reminder {
  id: number
  tenant_id: number
  milestone_id: number
  remind_at: string
  lead_minutes?: number | null
  channel: string
  status: ReminderStatus
  message?: string | null
  sent_at?: string | null
  created_by?: string | null
  created_at?: string | null
  milestone_type?: MilestoneType | null
  milestone_title?: string | null
  milestone_planned_at?: string | null
}

export interface ReminderQuery {
  status?: ReminderStatus
  milestone_id?: Id
  tenant_id?: Id
}

export interface ReminderCreateInput extends UnknownRecord {
  milestone_id: Id
  remind_at?: string
  lead_minutes?: number
  message?: string
}

export interface ReminderListResult {
  items: Reminder[]
  total: number
}

export interface ReminderScanResult {
  sent: number
  missed: number
  items: Reminder[]
}

export interface CommercialTerm {
  id: number
  tenant_id: number
  tender_id: number
  name?: string | null
  status: string
  payment?: string | null
  delivery?: string | null
  warranty?: string | null
  risk?: string | null
  note?: string | null
  created_by?: string | null
  approved_by?: string | null
  created_at?: string | null
  approved_at?: string | null
  digest?: string | null
}

export const api: ApiClient

/** 当前租户解析（运行时来自 tenant store）。Phase 35 选型工作台用于注入 tenant_id。 */
export const defaultTenant: () => number

/** Provider 连通性探测结果（不含任何密钥）。 */
export interface ProviderProbeResponse {
  ok: boolean
  message: string
  http_status?: number | null
  latency_ms?: number | null
  model_requested?: string | null
  model_available?: boolean | null
  models_count?: number | null
  secret_source?: string
  secret_configured?: boolean
}

/** 项目基础信息解析结果（附原文证据；缺失项不臆造）。 */
export interface ParseBasicInfoResult {
  ok: boolean
  fields: Record<string, string | number>
  evidence: Record<string, string>
  missing: string[]
  unmatched_sample?: string[]
  message: string
  document_id?: Id
  document_title?: string
  tender_id?: Id
  text_length?: number
}

/** 开标结果列表与统计（无数据时统计为 null）。 */
export interface OpeningRecordsResult {
  records: OpeningRecord[]
  stats: {
    count: number
    quote_count: number
    min_quote: number | null
    max_quote: number | null
    avg_quote: number | null
    self_ranking: number | null
    self_quote: number | null
  }
}

export interface OpeningRecord {
  id: Id
  competitor_name: string
  quote_amount: number | null
  ranking: number | null
  is_self: boolean
  remark: string | null
}

/** 开标结果统计（无数据时为 null，不产出占位数字）。 */
export interface OpeningStats {
  count: number
  quote_count: number
  min_quote: number | null
  max_quote: number | null
  avg_quote: number | null
  self_ranking: number | null
  self_quote: number | null
}

/** 报价区间（无报价时全部为 null，绝不占位）。 */
export interface OpeningQuoteRange {
  min: number | null
  max: number | null
  avg: number | null
}

/** 竞争单位分析（跨项目聚合，租户隔离）。 */
export interface OpeningAnalysis {
  has_data: boolean
  record_count: number
  self: {
    participations: number
    wins: number
    ranking_distribution: Record<string, number>
    quote_range: OpeningQuoteRange
  }
  competitors: Array<{
    name: string
    participations: number
    quote_count: number
    min_quote: number | null
    max_quote: number | null
    avg_quote: number | null
    wins: number
    best_ranking: number | null
    worst_ranking: number | null
    avg_ranking: number | null
    last_seen: string | null
    co_bid_count: number
  }>
}

/** 章节大纲列表。 */
export interface OutlineListResult {
  plan_id: Id
  outlines: OutlineRow[]
}

export interface OutlineRow {
  id: Id
  section_type: string
  section_title: string
  score_item_ids: Id[]
  thinking: string
  outline: string
  status: string
}
