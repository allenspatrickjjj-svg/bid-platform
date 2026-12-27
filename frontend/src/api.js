// 统一 API 封装：前后端同源时用相对路径；开发时经 Vite 代理转发。
// Phase 13.1：编译期契约见相邻 api.d.ts；本文件继续承载原始运行时实现。
const BASE = ''

// Phase 13.2：租户统一来源。默认 tenantId 从 tenantStore 读取（当前单租户=1），
// 调用方显式传值不受影响；避免「1」在百余处重复且漂移。
import { useTenantStore } from './store/tenantStore'
export const defaultTenant = () => useTenantStore.getState().currentTenantId

function getToken() {
  return localStorage.getItem('token')
}

function setToken(t) {
  if (t) localStorage.setItem('token', t)
  else localStorage.removeItem('token')
}

function gotoLogin() {
  setToken(null)
  // V1.0-36：项目使用 BrowserRouter，写 hash 不会切换路由；且在子路径
  // （如 /project/1）reload 会因相对资源路径白屏。统一回根路径重新加载，
  // 由 App 的 authState 渲染登录页。
  window.location.href = '/'
}

// REPAIR-42：统一错误语义（不改成功响应结构）。
// 页面读 err.status / err.errorCode / err.retryable / err.fieldErrors 决定展示，
// err.message 仍保留「请求失败: <status> — <detail>」兼容既有调用点。
const STATUS_HINT = {
  400: '请求参数有误',
  401: '未登录或会话已过期',
  403: '没有权限执行该操作',
  404: '资源不存在或无权访问',
  409: '操作冲突，请刷新后重试',
  422: '提交内容校验未通过',
  429: '请求过于频繁，请稍后再试',
  500: '服务内部错误，请稍后重试',
  503: '服务暂时不可用，请稍后重试',
  0: '网络异常或请求超时',
}

async function request(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  // 租户作用域统一注入：后端 require_legacy_tenant 以 Header X-Tenant-ID 解析租户
  // （query 参数对其无效），未显式声明该头的请求一律 403「缺少唯一有效的租户
  // 成员关系」。在此单点注入当前租户，避免每个调用点散落传参；
  // 调用方若显式传入 X-Tenant-ID 则以其为准。
  if (!('X-Tenant-ID' in headers)) headers['X-Tenant-ID'] = String(defaultTenant())

  // 30s 超时：避免页面无限 loading（长任务接口可显式传 timeoutMs）
  const timeoutMs = Number(options.timeoutMs || 30000)
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), timeoutMs)
  let res
  try {
    res = await fetch(`${BASE}${path}`, { ...options, headers, signal: ctl.signal })
  } catch (e) {
    clearTimeout(timer)
    const err = new Error(`请求失败: 0 — ${STATUS_HINT[0]}`)
    err.status = 0
    err.retryable = true
    throw err
  } finally {
    clearTimeout(timer)
  }
  if (res.status === 401) {
    // V1.0-36：区分「会话过期」与「未登录」，登录页据此给出提示
    let detail = ''
    try { detail = (await res.json())?.detail || '' } catch { /* 忽略解析失败 */ }
    try {
      if (String(detail).includes('过期')) sessionStorage.setItem('sessionExpired', '1')
    } catch { /* 隐私模式下 sessionStorage 不可用时忽略 */ }
    gotoLogin()
    throw new Error('未登录或会话已过期')
  }
  if (!res.ok) {
    let detail = ''
    let errorCode = ''
    let errPayload = null
    let parsed = null
    try {
      const j = await res.json()
      parsed = j
      errorCode = j.error_code || ''
      if (j.detail && typeof j.detail === 'object') {
        errPayload = j.detail
        // APPLY 系列返回 {code, message}，需要保留 code 供页面区分 409 语义
        errorCode = j.detail.code || errorCode
        detail = j.detail.message ? ` — ${j.detail.message}` : ''
      } else {
        detail = j.detail ? ` — ${j.detail}` : ''
      }
    } catch { /* 忽略解析失败 */ }
    // V1.0-42：错误对象携带 status/errorCode，前端写路径据此识别 409 语义
    // （如 LEGACY_PROJECT_CANONICAL）并给出页面级指引，而非裸的「请求失败: 409」。
    const hint = STATUS_HINT[res.status] || '请求失败'
    const err = new Error(detail ? `请求失败: ${res.status}${detail}` : `请求失败: ${res.status} — ${hint}`)
    err.status = res.status
    err.hint = hint
    err.retryable = res.status === 0 || res.status === 429 || res.status >= 500
    if (errPayload) err.payload = errPayload
    if (errorCode) err.errorCode = errorCode
    if (parsed) {
      if (Array.isArray(parsed.field_errors)) err.fieldErrors = parsed.field_errors
      if (typeof parsed.retryable === 'boolean') err.retryable = parsed.retryable
    }
    throw err
  }
  return res.json()
}

const body = (data) => ({ method: 'POST', body: JSON.stringify(data) })

// Phase 38：GET 查询串构造（自动剔除 null/undefined/空串，避免 `?a=` 噪声）。
const withQuery = (path, params = {}) => {
  const q = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    .join('&')
  return q ? `${path}?${q}` : path
}
const patch = (data) => ({ method: 'PATCH', body: JSON.stringify(data) })

async function rawJson(path, init = {}) {
  const headers = { ...(init.headers || {}) }
  const token = localStorage.getItem('token')
  if (token) headers.Authorization = `Bearer ${token}`
  headers['X-Tenant-ID'] = String(useTenantStore.getState().currentTenantId)
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail = `请求失败: ${res.status}`
    let payload = null
    try {
      const j = await res.json()
      if (j && typeof j.detail === 'object' && j.detail) {
        payload = j.detail
        detail = j.detail.message || detail
      } else if (typeof j.detail === 'string') {
        detail = j.detail
      }
    } catch { /* noop */ }
    // M1B：409 等结构化错误需要 status/payload 供页面区分语义
    const err = new Error(detail)
    err.status = res.status
    if (payload) { err.payload = payload; err.errorCode = payload.code }
    throw err
  }
  return res.json()
}

async function postBlob(path, payload) {
  const token = localStorage.getItem('token')
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      'X-Tenant-ID': String(useTenantStore.getState().currentTenantId) },
    body: JSON.stringify(payload || {}),
  })
  if (!res.ok) {
    let detail = `导出失败：${res.status}`
    try { const j = await res.json(); detail = typeof j.detail === 'string' ? j.detail : detail } catch { /* noop */ }
    throw new Error(detail)
  }
  return res.blob()
}

export const api = {
  createImportSession: () => rawJson('/api/import/sessions', { method: 'POST' }),
  addImportSource: async (sessionId, file, text) => {
    const fd = new FormData()
    if (file) fd.append('file', file)
    if (text) { fd.append('text', text); fd.append('filename', '粘贴文本.txt') }
    return rawJson(`/api/import/sessions/${sessionId}/sources`, { method: 'POST', body: fd })
  },
  parseImportSession: (sessionId) => rawJson(`/api/import/sessions/${sessionId}/parse`, { method: 'POST' }),
  getImportSession: (sessionId) => rawJson(`/api/import/sessions/${sessionId}`),
  patchImportField: (fieldId, payload) => rawJson(`/api/import/fields/${fieldId}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  commitImportSession: (sessionId) => rawJson(`/api/import/sessions/${sessionId}/commit`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }),

  // ---- 评分工作台（SCORING_WORKBENCH_01）
  workbenchOverview: (projectId) => rawJson(`/api/workbench/projects/${projectId}`),
  workbenchSummary: (projectId) => rawJson(`/api/workbench/projects/${projectId}/summary`),
  generateWorkbenchSummary: (projectId) => rawJson(`/api/workbench/projects/${projectId}/summary/generate`, { method: 'POST' }),
  saveWorkbenchSummary: (projectId, content) => rawJson(`/api/workbench/projects/${projectId}/summary`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content }) }),
  workbenchOutline: (projectId) => rawJson(`/api/workbench/projects/${projectId}/outline`),
  generateWorkbenchOutline: (projectId) => rawJson(`/api/workbench/projects/${projectId}/outline`, { method: 'POST' }),
  workbenchTasks: (projectId) => rawJson(`/api/workbench/projects/${projectId}/tasks`),
  createWorkbenchTask: (projectId, payload) => rawJson(`/api/workbench/projects/${projectId}/tasks`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  updateWorkbenchTask: (taskId, payload) => rawJson(`/api/workbench/tasks/${taskId}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  workbenchTaskDiff: (taskId, fromVersion, toVersion) => rawJson(`/api/workbench/tasks/${taskId}/diff?${new URLSearchParams({ ...(fromVersion ? { from_version: String(fromVersion) } : {}), ...(toVersion ? { to_version: String(toVersion) } : {}) })}`),
  workbenchTaskVersions: (taskId) => rawJson(`/api/workbench/tasks/${taskId}/versions`),
  workbenchProgress: (projectId) => rawJson(`/api/workbench/projects/${projectId}/progress`),
  platformInfo: () => rawJson('/api/platform/info'),
  claimTask: (taskId) => rawJson(`/api/claims/tasks/${taskId}`),
  setClaimStatus: (taskId, payload) => rawJson(`/api/claims/tasks/${taskId}/status`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  claimBrief: (taskId) => rawJson(`/api/claims/tasks/${taskId}/brief`, { method: 'POST' }),
  qualityAlerts: (qs) => rawJson(`/api/quality/alerts?${qs}`),
  createRemediation: (payload) => rawJson('/api/quality/remediations', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  updateRemediation: (id, payload) => rawJson(`/api/quality/remediations/${id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  qualityCompare: (taskId, fromId, toId) => rawJson(`/api/quality/tasks/${taskId}/compare?${new URLSearchParams({ ...(fromId ? { from_id: String(fromId) } : {}), ...(toId ? { to_id: String(toId) } : {}) })}`),
  qualityDashboard: () => rawJson('/api/quality/dashboard'),
  qualitySubmitCheck: (taskId) => rawJson(`/api/quality/tasks/${taskId}/submit-check`),
  qualityOverride: (taskId, reason) => rawJson(`/api/quality/tasks/${taskId}/override`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }) }),
  qualityHistory: (taskId) => rawJson(`/api/quality/tasks/${taskId}/history`),
  qualityScore: (taskId) => rawJson(`/api/quality/tasks/${taskId}/score`),
  qualitySkeleton: (kind) => rawJson(`/api/quality/skeletons/${kind}`),
  qualityProject: (projectId) => rawJson(`/api/quality/projects/${projectId}`),
  qualityItem: (projectId, itemId) => rawJson(`/api/quality/projects/${projectId}/items/${itemId}`),
  qualityBrief: (projectId, itemId) => rawJson(`/api/quality/projects/${projectId}/items/${itemId}/brief`, { method: 'POST' }),
  exportOptions: (projectId) => rawJson(`/api/multiformat/projects/${projectId}/options`),
  exportPreview: (projectId, payload) => rawJson(`/api/multiformat/projects/${projectId}/preview`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  exportGenerate: async (projectId, payload) => {
    const token = localStorage.getItem('token')
    const res = await fetch(`/api/multiformat/projects/${projectId}/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        'X-Tenant-ID': String(useTenantStore.getState().currentTenantId) },
      body: JSON.stringify(payload || {}),
    })
    if (!res.ok) {
      let detail = `生成失败：${res.status}`
      try { const j = await res.json(); detail = typeof j.detail === 'string' ? j.detail : detail } catch { /* noop */ }
      throw new Error(detail)
    }
    return res.blob()
  },
  aiProviders: () => rawJson('/api/ai-providers'),
  aiProviderCreate: (payload) => rawJson('/api/ai-providers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  aiProviderUpdate: (id, payload) => rawJson(`/api/ai-providers/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  aiProviderDelete: (id) => rawJson(`/api/ai-providers/${id}`, { method: 'DELETE' }),
  aiProviderTest: (id) => rawJson(`/api/ai-providers/${id}/test`, { method: 'POST' }),
  aiAuthoringPreview: (payload) => rawJson('/api/ai-authoring/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  aiAuthoringRun: (requestId, confirmed, extra) => rawJson('/api/ai-authoring/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ request_id: requestId, confirmed, ...(extra || {}) }) }),
  aiAuthoringCancel: (requestId) => rawJson('/api/ai-authoring/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ request_id: requestId }) }),
  templateKinds: () => rawJson('/api/templates/kinds'),
  templateList: (kind, q) => rawJson(`/api/templates?${new URLSearchParams({ ...(kind ? { kind } : {}), ...(q ? { q } : {}) })}`),
  templateBatch: async (files, meta) => {
    const fd = new FormData()
    for (const f of files) fd.append('files', f)
    Object.entries(meta || {}).forEach(([k, v]) => { if (v !== undefined && v !== '') fd.append(k, String(v)) })
    const token = localStorage.getItem('token')
    const res = await fetch('/api/templates/batch', { method: 'POST', body: fd,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), 'X-Tenant-ID': String(useTenantStore.getState().currentTenantId) } })
    if (!res.ok) throw new Error(`批量上传失败：${res.status}`)
    return res.json()
  },
  templateContinuations: (id) => rawJson(`/api/templates/${id}/continuations`),
  decideContinuation: (id, mergeId, action, note) => rawJson(`/api/templates/${id}/continuations/${mergeId}/decide`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, note }) }),
  templateReuse: (id, projectId, scoreItemId) => rawJson(`/api/templates/${id}/reuse?project_id=${projectId}&score_item_id=${scoreItemId}`),
  templateDetail: (id) => rawJson(`/api/templates/${id}`),
  templateConfirm: (id) => rawJson(`/api/templates/${id}/confirm`, { method: 'POST' }),
  templateMatch: (projectId, scoreItemId) => rawJson(`/api/templates/match/for-score?project_id=${projectId}&score_item_id=${scoreItemId}`),
  templateUpload: async (file, meta) => {
    const fd = new FormData()
    fd.append('file', file)
    Object.entries(meta || {}).forEach(([k, v]) => { if (v) fd.append(k, v) })
    const token = localStorage.getItem('token')
    const res = await fetch('/api/templates', { method: 'POST', body: fd,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), 'X-Tenant-ID': String(useTenantStore.getState().currentTenantId) } })
    if (!res.ok) throw new Error(`上传失败：${res.status}`)
    return res.json()
  },
  workbenchTaskpack: (projectId, payload) => rawJson(`/api/workbench/projects/${projectId}/taskpack`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  importExternalDraft: (taskId, content, note) => rawJson(`/api/workbench/tasks/${taskId}/import-external`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content, note }) }),
  priceMethods: () => rawJson('/api/price-eval/methods'),
  priceCurve: (payload) => rawJson('/api/price-eval/curve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),
  priceQuotes: (projectId) => rawJson(`/api/price-eval/projects/${projectId}/quotes`),
  priceExportXlsx: async (projectId, payload) => postBlob(`/api/price-eval/projects/${projectId}/export.xlsx`, payload),
  priceExportPptx: async (projectId, payload) => postBlob(`/api/price-eval/projects/${projectId}/export.pptx`, payload),
  priceProjectContext: (projectId) => rawJson(`/api/price-eval/projects/${projectId}/context`),
  priceSimulate: (payload) => rawJson('/api/price-eval/simulate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}) }),

  // ---- 通用 GET（部分页面以 api.get('/api/xxx') 直接调用）----
  // request() 内部已统一注入 X-Tenant-ID 与鉴权头（见上方 request 实现），
  // 因此这里只需转发，调用方无需也不能再自行拼租户参数。
  get: (url) => request(url),
  post: (url, data = {}) => request(url, { method: 'POST', body: JSON.stringify(data) }),
  put: (url, data = {}) => request(url, { method: 'PUT', body: JSON.stringify(data) }),
  // ---- AI Review & Audit (W2-A05) ----
  scoreCardCompleteness: (cardId) => request(`/api/score-cards/${cardId}/completeness`),
  confirmScoreCard: (cardId) =>
    request(`/api/score-cards/${cardId}/confirm`, { method: 'POST', body: '{}' }),
  myTenants: () => request('/api/me/tenants'),
  listReviews: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/ai/reviews?tenant_id=${tenantId}${qs ? `&${qs}` : ''}`)
  },
  
  getReview: (reviewId, tenantId = defaultTenant()) => 
    request(`/api/ai/reviews/${reviewId}?tenant_id=${tenantId}`),
  
  approveReview: (reviewId, data, tenantId = defaultTenant()) =>
    request(`/api/ai/reviews/${reviewId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ tenant_id: tenantId, ...data }),
    }),
  
  rejectReview: (reviewId, data, tenantId = defaultTenant()) =>
    request(`/api/ai/reviews/${reviewId}/reject`, {
      method: 'POST',
      body: JSON.stringify({ tenant_id: tenantId, ...data }),
    }),
  
  // Audit API - Timeline and History
  getExecutionTimeline: (executionId, tenantId = defaultTenant()) =>
    request(`/api/ai/audit/${executionId}/timeline?tenant_id=${tenantId}`),
  
  getProviderHistory: (tenantId = defaultTenant(), limit = 50) =>
    request(`/api/ai/audit/history/providers?tenant_id=${tenantId}&limit=${limit}`),
  
  getFallbackHistory: (tenantId = defaultTenant(), limit = 50) =>
    request(`/api/ai/audit/history/fallbacks?tenant_id=${tenantId}&limit=${limit}`),
  
  getHumanApprovalHistory: (tenantId = defaultTenant(), limit = 50) =>
    request(`/api/ai/audit/history/human-approvals?tenant_id=${tenantId}&limit=${limit}`),
  
  getSecurityEvents: (tenantId = defaultTenant(), limit = 50) =>
    request(`/api/ai/audit/history/security?tenant_id=${tenantId}&limit=${limit}`),
  
  listAuditEvents: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/ai/audit/events?tenant_id=${tenantId}${qs ? `&${qs}` : ''}`)
  },

  // ---- 认证 ----
  login: (username, password) =>
    request('/api/auth/login', body({ username, password })).then((r) => {
      setToken(r.token)
      return r
    }),
  logout: () => request('/api/auth/logout', { method: 'POST' }).finally(() => setToken(null)),
  changePassword: (currentPassword, newPassword) =>
    request('/api/auth/change-password', body({ current_password: currentPassword, new_password: newPassword })).then((r) => {
      setToken(r.token) // 后端改密后轮换会话，写入新 token
      return r
    }),
  me: () => request('/api/auth/me'),
  getUsers: () => request('/api/auth/users'),
  createUser: (data) => request('/api/auth/users', body(data)),
  updateUser: (id, data) => request(`/api/auth/users/${id}`, patch(data)),
  deleteUser: (id) => request(`/api/auth/users/${id}`, { method: 'DELETE' }),

  // ---- 身份桥绑定管理（管理员）----
  listTenantUsers: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/users`),
  listIdentityBindings: (tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/identity-bindings`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  bindIdentity: (data, tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/identity-bindings`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  revokeIdentity: (data, tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/identity-bindings/revoke`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  getIdentityBindingEvents: (userId, tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/identity-bindings/events${userId ? `?user_id=${userId}` : ''}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),

  systemStatus: () => request('/api/governance/system/status'),
  bootstrapSystem: (bootstrapToken) => request('/api/governance/system/bootstrap', body({ bootstrap_token: bootstrapToken })),
  listOrphanTenants: () => request('/api/governance/system/orphans'),
  listSystemUsers: () => request('/api/governance/system/users'),
  bootstrapOrphanTenant: (tenantId, targetUserId, reason) => request(`/api/governance/system/orphans/${tenantId}/governor`, body({ target_user_id: Number(targetUserId), reason })),
  listGovernanceMembers: (tenantId = defaultTenant()) => request(`/api/governance/tenants/${tenantId}/members`),
  listEligibleUsers: (tenantId = defaultTenant()) => request(`/api/governance/tenants/${tenantId}/eligible-users`),
  addGovernanceMember: (tenantId, userId, actorPassword) => request(`/api/governance/tenants/${tenantId}/members`, body({ user_id: Number(userId), actor_password: actorPassword })),
  removeGovernanceMember: (tenantId, userId, actorPassword, reason) => request(`/api/governance/tenants/${tenantId}/members/${userId}/remove`, body({ actor_password: actorPassword, reason })),
  provisionGovernancePrincipal: (tenantId, userId, actorPassword, initialPassword) => request(`/api/governance/tenants/${tenantId}/principals`, body({ user_id: Number(userId), actor_password: actorPassword, initial_password: initialPassword })),
  listGovernanceRoles: (tenantId = defaultTenant()) => request(`/api/governance/tenants/${tenantId}/roles`),
  createGovernanceRole: (tenantId, code, name, actorPassword) => request(`/api/governance/tenants/${tenantId}/roles`, body({ code, name, actor_password: actorPassword })),
  grantGovernancePermission: (tenantId, roleId, permissionCode, actorPassword) => request(`/api/governance/tenants/${tenantId}/roles/${roleId}/permissions`, body({ permission_code: permissionCode, actor_password: actorPassword })),
  grantGovernanceRole: (tenantId, tenantUserId, roleId, actorPassword) => request(`/api/governance/tenants/${tenantId}/principals/${tenantUserId}/roles`, body({ role_id: Number(roleId), actor_password: actorPassword })),
  governanceEffectivePermissions: (tenantId, tenantUserId) => request(`/api/governance/tenants/${tenantId}/principals/${tenantUserId}/permissions`),

  isLoggedIn: () => !!getToken(),

  // ---- 读 ----
  getHome: () => request('/api/home'),
  getProjects: () => request('/api/projects'),
  // 统一项目上下文（UNIFIED_PROJECT_PLATFORM_01）：租户由服务端会话解析
  getProjectContext: (projectId) => request(`/api/projects/${projectId}/context`),
  projectScoreCards: (projectId) => rawJson(`/api/projects/${projectId}/score-cards`),
  projectAudits: (projectId, qs = '') => rawJson(`/api/projects/${projectId}/audits${qs}`),
  projectAssemblies: (projectId, qs = '') => rawJson(`/api/projects/${projectId}/assemblies${qs}`),
  projectArtifacts: (projectId, qs = '') => rawJson(`/api/projects/${projectId}/artifacts${qs}`),
  taskCoverage: (projectId, taskId) => rawJson(`/api/projects/${projectId}/tasks/${taskId}/coverage`),
  projectAnalysisItems: (projectId, domain) =>
    rawJson(`/api/projects/${projectId}/analysis-items${domain ? `?domain=${encodeURIComponent(domain)}` : ''}`),
  projectSolutions: (projectId) => rawJson(`/api/projects/${projectId}/solutions`),
  projectSolutionDetail: (projectId, solutionId) =>
    rawJson(`/api/projects/${projectId}/solutions/${solutionId}`),
  getDashboard: (id) => request(`/api/projects/${id}/dashboard`),
  // 项目基础信息智能解析（粘贴文本 → 抽取字段）
  parseProjectBasicInfo: (text) =>
    request('/api/projects/parse-basic-info', body({ text })),
  // 从已上传招标文件原文解析（整份文档，无需手工整理）
  parseFromDocument: (documentId, tenderId) =>
    request('/api/projects/parse-from-document', body({ document_id: documentId, tender_id: tenderId })),
  // 可选文档来源（按招标列出）
  listTenderDocuments: (tenderId) => request(`/api/tenders/${tenderId}/documents`),
  // 开标结果登记
  listOpeningRecords: (id, tenderId) =>
    request(`/api/projects/${id}/opening-records${tenderId ? `?tender_id=${tenderId}` : ''}`),
  addOpeningRecord: (id, data) =>
    request(`/api/projects/${id}/opening-records`, body(data)),
  deleteOpeningRecord: (id, recordId) =>
    request(`/api/projects/${id}/opening-records/${recordId}`, { method: 'DELETE' }),
  // 竞争单位分析（跨项目聚合，租户隔离；无数据不产数字）
  getOpeningAnalysis: () => request('/api/projects/opening-records/analysis'),
  getSampleDoc: () => request('/api/biddoc/sample'),
  getResults: () => request('/api/results'),
  getStats: () => request('/api/stats'),
  getKnowledge: (q = '') => request(`/api/knowledge/products?q=${encodeURIComponent(q)}`),
  search: (q = '') => request(`/api/search?q=${encodeURIComponent(q)}`),
  analyzeDoc: (formData, allowedDocumentIds = []) => {
    if (allowedDocumentIds.length) formData.set('allowed_document_ids', JSON.stringify(allowedDocumentIds))
    // 裸 fetch 不经 request() 统一注入 → 必须显式带 X-Tenant-ID（与 downloadBidArtifact
    // 同款）：require_legacy_tenant 以该头解析租户，多租户成员关系下缺头即 403。
    const headers = { 'X-Tenant-ID': String(defaultTenant()) }
    const token = getToken()
    if (token) headers['Authorization'] = `Bearer ${token}`
    return fetch(`${BASE}/api/biddoc/analyze`, { method: 'POST', body: formData, headers }).then((r) => {
      if (r.status === 401) { gotoLogin(); throw new Error('未登录或会话已过期') }
      if (!r.ok) throw new Error(`请求失败: ${r.status}`)
      return r.json()
    })
  },

  // ---- Phase 55：招标文件解析结果「一键分发自动填充」----
  // 把一次解析结果按人工勾选区段（basic/score/tasks/inquiries/milestones）
  // 分发到 canonical 表单。simulated 解析默认被后端 409 拦截，需调用方在用户
  // 显式确认后置 allowSimulated=true。错误对象带 status/errorCode（见 request()）。
  distributeDocAutofill: (payload) =>
    request('/api/v11/doc-autofill', body({ tenant_id: defaultTenant(), ...payload })),

  // ---- AI 能力 ----
  getAIConfig: () => request('/api/ai/config'),
  getAIKnowledgeSources: () => request('/api/ai/knowledge-sources'),
  saveAIConfig: (data) => request('/api/ai/config', { method: 'PUT', body: JSON.stringify(data) }),
  testAI: () => request('/api/ai/test', body({})),
  rewriteModule: (projectId, module, category, allowedDocumentIds = []) =>
    request('/api/ai/rewrite', body({ project_id: projectId, module, category, allowed_document_ids: allowedDocumentIds })),
  // APPLY-01C：score_item_id 必须是用户明确选择的评分点（服务端据此盖章 _target）
  suggestStrategy: (projectId, item) =>
    request('/api/ai/strategy', body({ project_id: projectId, ...item, score_item_id: item?.id })),
  // APPLY-01B：把已审批的 AI 产出应用到业务对象
  applyReview: (reviewId, expectedVersion = undefined, tenantId = defaultTenant()) =>
    request(`/api/ai/reviews/${reviewId}/apply`, {
      method: 'POST',
      headers: { 'X-Tenant-ID': String(tenantId) },
      body: JSON.stringify(expectedVersion === undefined ? {} : { expected_version: expectedVersion }),
    }),
  getDocHistory: () => request('/api/ai/documents'),

  // ---- Phase 9.3 对话式投标助手（服务端身份 / Task Scope 权威）----
  getAgentTools: (agentId = 'bid-assistant') =>
    request(`/api/agents/${encodeURIComponent(agentId)}/tools`),
  getAgentTasks: (agentId = 'bid-assistant') =>
    request(`/api/agents/${encodeURIComponent(agentId)}/tasks`),
  chatWithAgent: (agentId, message, taskId) =>
    request(`/api/agents/${encodeURIComponent(agentId)}/chat`,
      body({ message, task_id: taskId })),
  issueAgentConfirmation: (agentId, tool, taskId, args) =>
    request(`/api/agents/${encodeURIComponent(agentId)}/confirmations`,
      body({ tool, task_id: taskId, arguments: args })),
  executeAgentConfirmation: (agentId, confirmationId) =>
    request(`/api/agents/${encodeURIComponent(agentId)}/executions`,
      body({ confirmation_id: confirmationId })),

  // ---- 写：通用 CRUD ----
  create: (entity, data) => request(`/api/crud/${entity}`, body(data)),
  update: (entity, id, data) => request(`/api/crud/${entity}/${id}`, patch(data)),
  remove: (entity, id) => request(`/api/crud/${entity}/${id}`, { method: 'DELETE' }),

  // ---- 写：项目级 ----
  saveCost: (projectId, data) => request(`/api/projects/${projectId}/cost`, { method: 'PUT', body: JSON.stringify(data) }),
  saveResult: (projectId, data) => request(`/api/projects/${projectId}/result`, { method: 'PUT', body: JSON.stringify(data) }),
  importProducts: (projectId, csv, mode = 'append') =>
    request(`/api/projects/${projectId}/products/import`, body({ csv, mode })),
  exportProducts: (projectId) => request(`/api/projects/${projectId}/products/export`),

  // BS-01 产品寻源：供应商与偏差
  sourcingSuppliers: () => request('/api/sourcing/suppliers'),
  sourcingCreateSupplier: (payload) =>
    request('/api/sourcing/suppliers', { method: 'POST', body: JSON.stringify(payload) }),
  sourcingLinkSupplier: (productId, payload) =>
    request(`/api/sourcing/products/${productId}/suppliers`, {
      method: 'POST', body: JSON.stringify(payload),
    }),
  sourcingProductSuppliers: (productId) =>
    request(`/api/sourcing/products/${productId}/suppliers`),
  sourcingCandidates: (projectId) => request(`/api/sourcing/projects/${projectId}/candidates`),
  sourcingDeviation: (productId) => request(`/api/sourcing/products/${productId}/deviation`),
  selectionSubmit: (versionId, payload) =>
    request(`/api/selection-versions/${versionId}/submit`, {
      method: 'POST', body: JSON.stringify(payload || {}),
    }),
  selectionConfirm: (versionId, payload) =>
    request(`/api/selection-versions/${versionId}/confirm`, {
      method: 'POST', body: JSON.stringify(payload),
    }),
  sourcingAddToSelection: (projectId, payload) =>
    request(`/api/sourcing/projects/${projectId}/selection-bridge`, {
      method: 'POST', body: JSON.stringify(payload),
    }),

  // BC-01 澄清问询函
  clarificationLetters: (projectId) =>
    request(`/api/clarification/letters?project_id=${projectId}`),
  createClarification: (payload) =>
    request('/api/clarification/letters', { method: 'POST', body: JSON.stringify(payload) }),
  getClarification: (letterId) => request(`/api/clarification/letters/${letterId}`),
  saveClarification: (letterId, payload) =>
    request(`/api/clarification/letters/${letterId}`, {
      method: 'PUT', body: JSON.stringify(payload),
    }),
  confirmClarification: (letterId) =>
    request(`/api/clarification/letters/${letterId}/confirm`, { method: 'POST', body: '{}' }),
  exportClarification: async (letterId) => {
    const token = getToken()
    const headers = { 'X-Tenant-ID': String(defaultTenant()) }
    if (token) headers.Authorization = `Bearer ${token}`
    const res = await fetch(`${BASE}/api/clarification/letters/${letterId}/export`, { headers })
    if (!res.ok) throw new Error(await res.text())
    return res.blob()
  },

  // TP-02 技术方案编制
  proposalModules: (projectId) => request(`/api/proposal/projects/${projectId}/modules`),
  generateModuleDraft: (moduleId) =>
    request(`/api/proposal/modules/${moduleId}/generate`, { method: 'POST', body: JSON.stringify({}) }),
  saveModuleContent: (moduleId, content, expectedVersion) =>
    request(`/api/proposal/modules/${moduleId}`, {
      method: 'PUT',
      body: JSON.stringify({ content, expected_version: expectedVersion }),
    }),
  applyAnalysis: (projectId, scoreItems, tasks) =>
    request('/api/biddoc/apply', body({ project_id: projectId, score_items: scoreItems, tasks })),
  batchTasks: (projectId, names, extra = {}) =>
    request(`/api/projects/${projectId}/tasks/batch`, body({ names, ...extra })),

  // ---- 投标作战新域（V1.0-07 bidops REST：企业 / 作战项目 / 招标）----
  // 新多租户域（enterprise/tender/...）归属默认租户 1；服务端仍强制租户隔离，
  // 跨租户 / 未授权访问一律 404。tenantId 由前端显式传入以便后续多租户切换。
  listEnterprises: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/enterprises`),
  createEnterprise: (tenantId, data) => request(`/api/tenants/${tenantId}/enterprises`, body(data)),
  getEnterprise: (id) => request(`/api/enterprises/${id}`),

  listBidProjects: (tenantId = defaultTenant(), enterpriseId = null) =>
    request(`/api/tenants/${tenantId}/projects${enterpriseId ? `?enterprise_id=${enterpriseId}` : ''}`),
  createBidProject: (tenantId, data) => request(`/api/tenants/${tenantId}/projects`, body(data)),
  updateBidProject: (tenantId, projectId, data) =>
    request(`/api/tenants/${tenantId}/projects/${projectId}`, patch(data)),
  deleteBidProject: (tenantId, projectId) =>
    request(`/api/tenants/${tenantId}/projects/${projectId}`, { method: 'DELETE' }),
  getBidProject: (id) => request(`/api/projects/${id}`),

  listTenders: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/tenders`),
  createTender: (tenantId, data) => request(`/api/tenants/${tenantId}/tenders`, body(data)),

  // ---- Business AI Context Preview（Phase 37.2.1，只读，非 execution）----
  // tenant_id 走 query（后端 business_ai router 用 Query 参数解析租户）。
  listBusinessAITaskTypes: (tenantId = defaultTenant()) =>
    request(`/api/business-ai/task-types?tenant_id=${tenantId}`),
  previewBusinessAIContext: (payload, tenantId = defaultTenant()) =>
    request(`/api/business-ai/context-preview?tenant_id=${tenantId}`, body(payload)),
  // ---- Business AI Execution Launcher（Phase 37.3，复用既有 execution authority）----
  executeBusinessAI: (payload, tenantId = defaultTenant()) =>
    request(`/api/business-ai/execute?tenant_id=${tenantId}`, body(payload)),
  getTender: (id) => request(`/api/tenders/${id}`),
  listTenderSections: (id, tenantId = defaultTenant()) => request(`/api/tenders/${id}/sections?tenant_id=${tenantId}`),
  createTenderSection: (id, data) => request(`/api/tenders/${id}/sections`, body({ tenant_id: defaultTenant(), ...data })),
  listTenderRequirements: (id, tenantId = defaultTenant()) => request(`/api/tenders/${id}/requirements?tenant_id=${tenantId}`),
  createTenderRequirement: (id, data) => request(`/api/tenders/${id}/requirements`, body({ tenant_id: defaultTenant(), ...data })),
  // Phase 59：人工核对废标/否决自查项（仅 disqualification 行后端接受；状态只能人工设置）
  setTenderRequirementCheck: (tenderId, requirementId, checkStatus) =>
    request(`/api/tenders/${tenderId}/requirements/${requirementId}/check`, {
      method: 'PATCH',
      body: JSON.stringify({ tenant_id: defaultTenant(), check_status: checkStatus }),
    }),
  // Phase 60：废标/否决自查项核对状态「招标级」汇总（只读；仅人工把关提示，
  // 不自动判定废标）。无 tender.read 权限的成员调用会 403，调用方须独立容错。
  getAbolitionCheckOverview: (tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/tenders/abolition-check-overview`),
  listTenderDocuments: (id, tenantId = defaultTenant()) => request(`/api/tenders/${id}/documents?tenant_id=${tenantId}`),
  createTenderDocument: (id, data) => request(`/api/tenders/${id}/documents`, body({ tenant_id: defaultTenant(), ...data })),

  // ---- 评分域（V1.0-09）----
  listScoreCards: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/score-cards`),
  createScoreCard: (tenantId, data) => request(`/api/tenants/${tenantId}/score-cards`, body(data)),
  getScoreCard: (id, tenantId = defaultTenant()) => request(`/api/score-cards/${id}?tenant_id=${tenantId}`),
  listScoreItems: (cardId, tenantId = defaultTenant()) => request(`/api/score-cards/${cardId}/items?tenant_id=${tenantId}`),
  createScoreItem: (cardId, data) => request(`/api/score-cards/${cardId}/items`, body({ tenant_id: defaultTenant(), ...data })),
  updateScoreItem: (itemId, data) => request(`/api/score-items/${itemId}`, { method: 'PATCH', body: JSON.stringify({ tenant_id: defaultTenant(), ...data }) }),
  getWeighted: (cardId, tenantId = defaultTenant()) => request(`/api/score-cards/${cardId}/weighted?tenant_id=${tenantId}`),

  // ---- 策略域（V1.0-09）----
  listStrategies: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/strategies`),
  // Phase 12.5b — 方案关联策略时，下拉只列已批准策略
  listApprovedStrategies: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/strategies?status=approved`),
  createStrategy: (tenantId, data) => request(`/api/tenants/${tenantId}/strategies`, body(data)),
  getStrategy: (id, tenantId = defaultTenant()) => request(`/api/strategies/${id}?tenant_id=${tenantId}`),
  getStrategySwot: (id, tenantId = defaultTenant()) => request(`/api/strategies/${id}/swot?tenant_id=${tenantId}`),
  addOpportunity: (id, data) => request(`/api/strategies/${id}/opportunities`, body({ tenant_id: defaultTenant(), ...data })),
  addRisk: (id, data) => request(`/api/strategies/${id}/risks`, body({ tenant_id: defaultTenant(), ...data })),
  addStrength: (id, data) => request(`/api/strategies/${id}/strengths`, body({ tenant_id: defaultTenant(), ...data })),
  addWeakness: (id, data) => request(`/api/strategies/${id}/weaknesses`, body({ tenant_id: defaultTenant(), ...data })),
  // Phase 12.3 — 评分驱动策略：由评分卡确定性生成 SWOT（provenance=score_item）
  generateSwotFromScoreCard: (id, data) => request(`/api/strategies/${id}/swot/from-score-card`, body(data)),
  // Phase 12.4 — 企业能力（Capability Matching）
  listCapabilities: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/capabilities`),
  generateSwotFromCapabilities: (id, data) => request(`/api/strategies/${id}/swot/from-capabilities`, body(data)),
  // Phase 12.5a — 策略状态流转与版本快照（Human Approval）
  submitStrategy: (id, data) => request(`/api/strategies/${id}/submit`, body(data)),
  approveStrategy: (id, data) => request(`/api/strategies/${id}/approve`, body(data)),
  rejectStrategy: (id, data) => request(`/api/strategies/${id}/reject`, body(data)),
  listStrategyVersions: (id, tenantId = defaultTenant()) => request(`/api/strategies/${id}/versions?tenant_id=${tenantId}`),
  getApprovedVersion: (id, tenantId = defaultTenant()) => request(`/api/strategies/${id}/approved-version?tenant_id=${tenantId}`),

  // ---- 方案工作台 + AI 闭环（V1.0-10）----
  listSolutions: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/solutions`),
  createSolution: (tenantId, data) => request(`/api/tenants/${tenantId}/solutions`, body(data)),
  getSolution: (id, tenantId = defaultTenant()) => request(`/api/solutions/${id}?tenant_id=${tenantId}`),
  listChapters: (id, tenantId = defaultTenant()) => request(`/api/solutions/${id}/chapters?tenant_id=${tenantId}`),
  createChapter: (id, data) => request(`/api/solutions/${id}/chapters`, body({ tenant_id: defaultTenant(), ...data })),
  createSection: (chapterId, data) => request(`/api/chapters/${chapterId}/sections`, body({ tenant_id: defaultTenant(), ...data })),
  writeSectionContent: (solutionId, sectionId, data) =>
    request(`/api/solutions/${solutionId}/sections/${sectionId}/content`, body({ tenant_id: defaultTenant(), ...data })),
  listSolutionVersions: (id, tenantId = defaultTenant()) => request(`/api/solutions/${id}/versions?tenant_id=${tenantId}`),
  runReview: (solutionId, data) => request(`/api/solutions/${solutionId}/review`, body({ tenant_id: defaultTenant(), ...data })),
  listReviews: (solutionId, tenantId = defaultTenant()) => request(`/api/solutions/${solutionId}/reviews?tenant_id=${tenantId}`),
  getReview: (id, tenantId = defaultTenant()) => request(`/api/reviews/${id}?tenant_id=${tenantId}`),
  runSimulate: (solutionId, data) => request(`/api/solutions/${solutionId}/simulate`, body({ tenant_id: defaultTenant(), ...data })),
  listSimulations: (solutionId, tenantId = defaultTenant()) => request(`/api/solutions/${solutionId}/simulations?tenant_id=${tenantId}`),
  getSimulation: (id, tenantId = defaultTenant()) => request(`/api/simulations/${id}?tenant_id=${tenantId}`),
  processJob: (jobId) => request(`/api/jobs/${jobId}/process`, body({ tenant_id: defaultTenant() })),
  humanReviewJob: (jobId, decision, reviewedBy) =>
    request(`/api/jobs/${jobId}/review`, body({ tenant_id: defaultTenant(), decision, reviewed_by: reviewedBy })),
  getJobAssessment: (jobId, tenantId = defaultTenant()) =>
    request(`/api/jobs/${jobId}/assessment?tenant_id=${tenantId}`),
  listJobReviews: (jobId, tenantId = defaultTenant()) => request(`/api/jobs/${jobId}/reviews?tenant_id=${tenantId}`),
  jobChain: (jobId, tenantId = defaultTenant()) =>
    rawJson(`/api/jobs/${jobId}/chain?tenant_id=${tenantId}`),
  listJobs: (tenantId = defaultTenant(), status = null, projectId = null) => {
    const q = new URLSearchParams()
    if (status) q.set('status', String(status))
    if (projectId) q.set('project_id', String(projectId))
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/jobs${qs ? `?${qs}` : ''}`)
  },

  // Observability（V1.0-15）：AITrace / 聚合 / Audit
  listTraces: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/traces${qs ? `?${qs}` : ''}`)
  },
  traceSummary: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/traces/summary${qs ? `?${qs}` : ''}`)
  },
  getTrace: (traceId, tenantId = defaultTenant()) => request(`/api/traces/${traceId}?tenant_id=${tenantId}`),
  // Phase 13.3 AI 平台配置台（V1.0-58，只读，admin）
  aiPlatformConfig: () => request('/api/platform/ai-config'),
  // Phase 13.3 写入收口（V1.0-69，admin 写回：merge-by-id，密钥永不入库）
  aiPlatformUpdate: (kind, payload) =>
    request(`/api/platform/ai-config/${kind}`, {
      method: 'POST',
      body: JSON.stringify({ payload }),
    }),
  // Provider 连通性探测（可带一次性密钥，仅验证、绝不落盘）
  aiPlatformProbe: (body) =>
    request('/api/platform/ai-config/test-provider', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  // Phase 11.3 告警（V1.0-57）：按窗口指标做阈值判定
  aiAlerts: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/ai/alerts${qs ? `?${qs}` : ''}`)
  },
  // Phase 11.2 指标采集（V1.0-55）：时间窗口 + 分桶序列 + p50/p95 + 错误率
  aiMetrics: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/ai/metrics${qs ? `?${qs}` : ''}`)
  },
  listAudits: (tenantId = defaultTenant(), params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/tenants/${tenantId}/audits${qs ? `?${qs}` : ''}`)
  },

  // V1.0-23 飞轮复盘 → 知识回流
  runFlywheel: (tenantId, tenderId, extra = {}) =>
    request(`/api/tenants/${tenantId}/flywheel/run`, body({ tenant_id: tenantId, tender_id: tenderId, ...extra })),
  depositKnowledge: (tenantId, tenderId, extra = {}) =>
    request(`/api/tenants/${tenantId}/tenders/${tenderId}/deposit-knowledge`,
      body({ tenant_id: tenantId, confirmed: true, ...extra })),
  listKnowledgeBases: (tenantId = defaultTenant()) => request(`/api/tenants/${tenantId}/knowledge/bases`),
  listKbDocuments: (kbId, tenantId = defaultTenant()) =>
    request(`/api/tenants/${tenantId}/knowledge/bases/${kbId}/documents`),

  // ---- 可视化流程编排（V1.0-46 / Phase 10.2）----
  // 校验与试运行以服务端为准：前端只提交定义，DAG 规则由 10.1 引擎裁决。
  getWorkflowCatalog: () => request('/api/workflow/catalog'),
  validateWorkflow: (definition) => request('/api/workflow/validate', body(definition)),
  runWorkflow: (definition) => request('/api/workflow/run', body(definition)),

  // ---- 投标流程模板（V1.0-48 / Phase 10.3）----
  // 模板由服务端实例化：前端只能选模板，不能注入自定义节点结构。
  getWorkflowTemplates: () => request('/api/workflow/templates'),
  instantiateWorkflowTemplate: (templateId, overrides = {}) =>
    request(`/api/workflow/templates/${encodeURIComponent(templateId)}/instantiate`,
      body(overrides)),

  // V1.1 Bid Execution Foundation (Phases 22-24)
  listBidArtifacts: (projectId, tenantId = defaultTenant()) => request(`/api/v11/projects/${projectId}/artifacts?tenant_id=${tenantId}`),
  createBidArtifact: (projectId, data) => request(`/api/v11/projects/${projectId}/artifacts`, body({ tenant_id: defaultTenant(), ...data })),
  getBidDecision: (projectId, tenantId = defaultTenant()) => request(`/api/v11/projects/${projectId}/decision?tenant_id=${tenantId}`),
  decideBid: (projectId, data) => request(`/api/v11/projects/${projectId}/decision`, body({ tenant_id: defaultTenant(), ...data })),
  submitBidSnapshot: (projectId, data) => request(`/api/v11/projects/${projectId}/submit`, body({ tenant_id: defaultTenant(), ...data })),
  listBidSnapshots: (projectId, tenantId = defaultTenant()) => request(`/api/v11/projects/${projectId}/snapshots?tenant_id=${tenantId}`),
  createBidResult: (projectId, data) => request(`/api/v11/projects/${projectId}/result`, body({ tenant_id: defaultTenant(), ...data })),
  listBidResults: (projectId, tenantId = defaultTenant()) => request(`/api/v11/projects/${projectId}/results?tenant_id=${tenantId}`),
  listQuoteSnapshots: (projectId, tenantId = defaultTenant()) => request(`/api/v11/projects/${projectId}/quote-snapshots?tenant_id=${tenantId}`),
  createQuoteSnapshot: (projectId, data) => request(`/api/v11/projects/${projectId}/quote-snapshots`, body({ tenant_id: defaultTenant(), ...data })),
  listExternalDispatches: (tenantId = defaultTenant()) => request(`/api/external-dispatch?tenant_id=${tenantId}`),
  createExternalDispatch: (data) => request('/api/external-dispatch', body(data)),

  // Phase 53 — D-02 内置官方模板包（前端入口）。
  // 目录/详情为平台预置只读资源（无需租户作用域）；采纳是写端点，body 带 tenant_id
  // 作为端点租户选择器（request() 已注入 X-Tenant-ID，此处与既有写端点口径一致）。
  listBuiltinTemplates: () => request('/api/solution-templates/builtin'),
  getBuiltinTemplate: (code) =>
    request(`/api/solution-templates/builtin/${encodeURIComponent(code)}`),
  adoptBuiltinTemplate: (code, tenantId = defaultTenant()) =>
    request(`/api/solution-templates/builtin/${encodeURIComponent(code)}/adopt`,
      body({ tenant_id: tenantId })),

  // Phase 54 — D-03 AI 建议 vs 人工决策分歧率报表（只读审计聚合）。
  // 不传 projectId 时为租户级；veto_rate 分母只含「引用了 AI 建议的人工决策」，
  // 分母为 0 时后端返回 null（不伪造 0%）。
  getDecisionVetoReport: (projectId = null, tenantId = defaultTenant()) =>
    request(withQuery('/api/v11/decision-veto-report',
      { tenant_id: tenantId, project_id: projectId })),

  // Phase 33 — Structured Tender Analysis（结构化招标分析）
  // 三个 Analysis 工作区（商务/技术/价格）共享同一 Structured Tender Analysis 域：
  // 读取同一 confirmed 版本，仅按 domain 过滤（单一数据源，非三个复制引擎）。
  getAnalysisSummary: (tenderId, tenantId = defaultTenant()) =>
    request(`/api/tenders/${tenderId}/analysis`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  listAnalysisVersions: (tenderId, tenantId = defaultTenant()) =>
    request(`/api/tenders/${tenderId}/analysis/versions`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  getAnalysisVersion: (tenderId, versionId, tenantId = defaultTenant()) =>
    request(`/api/tenders/${tenderId}/analysis/versions/${versionId}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  createAnalysisVersion: (tenderId, data, tenantId = defaultTenant()) =>
    request(`/api/tenders/${tenderId}/analysis/versions`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  editAnalysisItem: (itemId, data, tenantId = defaultTenant()) =>
    request(`/api/analysis-items/${itemId}`, { ...patch(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  confirmAnalysisVersion: (versionId, data = {}, tenantId = defaultTenant()) =>
    request(`/api/analysis-versions/${versionId}/confirm`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  submitAnalysisVersion: (versionId, data = {}, tenantId = defaultTenant()) =>
    request(`/api/analysis-versions/${versionId}/submit`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  supersedeAnalysisVersion: (versionId, data = {}, tenantId = defaultTenant()) =>
    request(`/api/analysis-versions/${versionId}/supersede`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  linkAnalysisScore: (itemId, scoreItemId, tenantId = defaultTenant()) =>
    request(`/api/analysis-items/${itemId}/score-links`, { ...body({ score_item_id: scoreItemId }), headers: { 'X-Tenant-ID': String(tenantId) } }),
  linkAnalysisStrategy: (itemId, strategyId, tenantId = defaultTenant()) =>
    request(`/api/analysis-items/${itemId}/strategy-links`, { ...body({ strategy_id: strategyId }), headers: { 'X-Tenant-ID': String(tenantId) } }),
  // canonical 招标（用于选择 tender）；带 X-Tenant-ID 头，区别于上方 legacy listTenders
  listCanonicalTenders: (tenantId = defaultTenant()) =>
    request('/api/canonical/tenders', { headers: { 'X-Tenant-ID': String(tenantId) } }),
  // canonical 产品主数据（C2）；带 X-Tenant-ID 头，区别于上方 legacy 产品 API
  listCanonicalProducts: (tenantId = defaultTenant()) =>
    request('/api/canonical/products', { headers: { 'X-Tenant-ID': String(tenantId) } }),

  // Phase 34 — Pricing & Quote Engine（定价/报价引擎）
  // 金额一律读服务端确定性计算结果（前端不做任何汇总/算术）。
  ensureQuote: (tenderId, data = {}, tenantId = defaultTenant()) =>
    request(`/api/pricing/tenders/${tenderId}/quote`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  getQuote: (tenderId, tenantId = defaultTenant()) =>
    request(`/api/pricing/tenders/${tenderId}/quote`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  createQuoteVersion: (tenderId, data, tenantId = defaultTenant()) =>
    request(`/api/pricing/tenders/${tenderId}/quote-versions`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  listQuoteVersions: (tenderId, tenantId = defaultTenant()) =>
    request(`/api/pricing/tenders/${tenderId}/quote-versions`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  getQuoteVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  previewQuoteFromAnalysis: (tenderId, analysisVersionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/tenders/${tenderId}/quote-preview?analysis_version_id=${analysisVersionId}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  deliveryPackages: (projectId) =>
    request(`/api/delivery/packages?project_id=${projectId}`),
  deliveryPackage: (id) => request(`/api/delivery/packages/${id}`),
  createDeliveryPackage: (payload) =>
    request('/api/delivery/packages', { method: 'POST', body: JSON.stringify(payload) }),
  upsertDeliveryItem: (id, payload) =>
    request(`/api/delivery/packages/${id}/items`,
      { method: 'POST', body: JSON.stringify(payload) }),
  freezeDeliveryPackage: (id) =>
    request(`/api/delivery/packages/${id}/freeze`, { method: 'POST', body: '{}' }),
  quoteComparison: (versionId, tenant) =>
    request(`/api/pricing/quote-versions/${versionId}/comparison`, {}, tenant),
  chooseQuoteOffer: (versionId, payload, tenant) =>
    request(`/api/pricing/quote-versions/${versionId}/choose`,
      { method: 'POST', body: JSON.stringify(payload) }, tenant),
  addQuoteItem: (versionId, data, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/items`, { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  editQuoteItem: (itemId, data, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-items/${itemId}`, { ...patch(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  deleteQuoteItem: (itemId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-items/${itemId}`, { method: 'DELETE', headers: { 'X-Tenant-ID': String(tenantId) } }),
  bindQuoteAnalysis: (versionId, analysisVersionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/bind-analysis`, { ...body({ analysis_version_id: analysisVersionId }), headers: { 'X-Tenant-ID': String(tenantId) } }),
  calculateQuoteVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/calculate`, { ...body({}), headers: { 'X-Tenant-ID': String(tenantId) } }),
  submitQuoteVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/submit`, { ...body({}), headers: { 'X-Tenant-ID': String(tenantId) } }),
  reviewQuoteVersion: (versionId, approve = true, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/review`, { ...body({ approve }), headers: { 'X-Tenant-ID': String(tenantId) } }),
  lockQuoteVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/lock`, { ...body({}), headers: { 'X-Tenant-ID': String(tenantId) } }),
  createQuoteRevision: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/revision`, { ...body({}), headers: { 'X-Tenant-ID': String(tenantId) } }),
  createQuoteSnapshot: (versionId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/snapshot`, { ...body({}), headers: { 'X-Tenant-ID': String(tenantId) } }),
  verifyQuoteSnapshot: (versionId, snapshotId, tenantId = defaultTenant()) =>
    request(`/api/pricing/quote-versions/${versionId}/snapshot/verify?snapshot_id=${snapshotId}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),

  // ---- Phase 35 — Product Selection & Indicator Matching（canonical 选型域）----
  // 租户一律经 请求体 tenant_id（POST）/ 查询参数 tenant_id（GET）传递；服务端 fail-closed 解析。
  ensureSelection: (tenderId, tenantId = defaultTenant()) =>
    request('/api/selections', { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), tender_id: Number(tenderId) }) }),
  getSelectionVersions: (selectionId, tenantId = defaultTenant()) =>
    request(`/api/selections/${selectionId}/versions?tenant_id=${tenantId}`),
  // REPAIR-24：飞轮复盘（租户头 + 状态机）
  listRetrospectives: (params = '', tenantId = defaultTenant()) =>
    request(`/api/retrospectives${params}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  createRetrospective: (payload, tenantId = defaultTenant()) =>
    request('/api/retrospectives', { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: JSON.stringify(payload) }),
  getRetrospective: (id, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  patchRetrospective: (id, payload, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}`, { method: 'PATCH', headers: { 'X-Tenant-ID': String(tenantId) }, body: JSON.stringify(payload) }),
  addRetroFinding: (id, payload, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}/findings`, { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: JSON.stringify(payload) }),
  submitRetrospective: (id, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}/submit`, { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: '{}' }),
  confirmRetrospective: (id, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}/confirm`, { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: '{}' }),
  rejectRetrospective: (id, reason, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}/reject`, { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: JSON.stringify({ reason }) }),
  depositRetrospective: (id, tenantId = defaultTenant()) =>
    request(`/api/retrospectives/${id}/deposit`, { method: 'POST', headers: { 'X-Tenant-ID': String(tenantId) }, body: '{}' }),
  // REPAIR-47A-08：案例中心读取（仅来源为已确认复盘的案例；success/failure 分表聚合）
  listCases: (params = '', tenantId = defaultTenant()) =>
    request(`/api/cases${params}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  getCase: (kind, caseId, tenantId = defaultTenant()) =>
    request(`/api/cases/${kind}/${caseId}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  // REPAIR-05：选型工作区列表（租户隔离 + 项目过滤 + 分页）
  listSelections: (params = '', tenantId = defaultTenant()) =>
    request(`/api/selections${params}`, { headers: { 'X-Tenant-ID': String(tenantId) } }),
  getAuthoritativeVersion: (selectionId, tenantId = defaultTenant()) =>
    request(`/api/selections/${selectionId}/confirmed?tenant_id=${tenantId}`),
  createSelectionVersion: (selectionId, data = {}, tenantId = defaultTenant()) =>
    request(`/api/selections/${selectionId}/versions`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), ...data }) }),
  getSelectionVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}?tenant_id=${tenantId}`),
  buildSelectionRequirements: (versionId, analysisVersionId, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/build-requirements`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), analysis_version_id: Number(analysisVersionId) }) }),
  addSelectionRequirement: (versionId, data, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/requirements`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), ...data }) }),
  addSelectionCandidate: (versionId, canonicalProductId, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/candidates`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), canonical_product_id: Number(canonicalProductId) }) }),
  upsertSelectionMatch: (versionId, data, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/matches`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), ...data }) }),
  reviewSelectionMatch: (matchId, data, tenantId = defaultTenant()) =>
    request(`/api/selection-matches/${matchId}/review`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), ...data }) }),
  submitSelectionVersion: (versionId, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/submit`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId) }) }),
  confirmSelectionVersion: (versionId, candidateId, rationale = '', tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/confirm`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), candidate_id: Number(candidateId), rationale }) }),
  createSelectionRevision: (versionId, tenantId = defaultTenant()) =>
    request(`/api/selection-versions/${versionId}/revision`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId) }) }),
  getSelectionSnapshot: (snapshotId, tenantId = defaultTenant()) =>
    request(`/api/selected-snapshots/${snapshotId}?tenant_id=${tenantId}`),
  verifySelectionSnapshot: (snapshotId, tenantId = defaultTenant()) =>
    request(`/api/selected-snapshots/${snapshotId}/verify?tenant_id=${tenantId}`),
  linkQuoteItemSnapshot: (quoteItemId, snapshotId, tenantId = defaultTenant()) =>
    request(`/api/quote-items/${quoteItemId}/link-snapshot`, { method: 'POST', body: JSON.stringify({ tenant_id: Number(tenantId), snapshot_id: Number(snapshotId) }) }),

  // Phase 36 — canonical bid document assembly
  ensureBidAssembly: (tenderId, tenantId = defaultTenant()) =>
    request('/api/bid-assemblies', body({ tenant_id: Number(tenantId), tender_id: Number(tenderId) })),
  getBidAssembly: (assemblyId, tenantId = defaultTenant()) =>
    request(`/api/bid-assemblies/${assemblyId}?tenant_id=${tenantId}`),
  createBidAssemblyVersion: (assemblyId, tenantId = defaultTenant()) =>
    request(`/api/bid-assemblies/${assemblyId}/versions`, body({ tenant_id: Number(tenantId) })),
  reviseBidAssembly: (versionId, tenantId = defaultTenant()) =>
    request(`/api/bid-assembly-versions/${versionId}/revision`, body({ tenant_id: Number(tenantId) })),
  addBidManifestItem: (versionId, data, tenantId = defaultTenant()) =>
    request(`/api/bid-assembly-versions/${versionId}/manifest`, body({ tenant_id: Number(tenantId), ...data })),
  bindBidAssemblySource: (itemId, sourceType, sourceId, tenantId = defaultTenant()) =>
    request(`/api/bid-manifest-items/${itemId}/sources`, body({ tenant_id: Number(tenantId), source_type: sourceType, source_id: Number(sourceId) })),
  validateBidAssembly: (versionId, tenantId = defaultTenant()) =>
    request(`/api/bid-assembly-versions/${versionId}/validate`, body({ tenant_id: Number(tenantId) })),
  submitBidAssemblyReview: (versionId, tenantId = defaultTenant()) =>
    request(`/api/bid-assembly-versions/${versionId}/submit-review`, body({ tenant_id: Number(tenantId) })),
  freezeBidAssembly: (versionId, tenantId = defaultTenant()) =>
    request(`/api/bid-assembly-versions/${versionId}/freeze`, body({ tenant_id: Number(tenantId) })),
  downloadBidArtifact: async (artifactId, tenantId = defaultTenant()) => {
    const headers = { 'X-Tenant-ID': String(tenantId) }
    const token = getToken(); if (token) headers.Authorization = `Bearer ${token}`
    const res = await fetch(`/api/bid-artifacts/${artifactId}/download?tenant_id=${tenantId}`, { headers })
    if (!res.ok) throw new Error(`下载失败: ${res.status}`)
    return res.blob()
  },

  // ---- Phase 37 — Commercial Terms（最小 canonical 商务域）----
  // 租户一律经 请求体 tenant_id（POST）/ 查询参数 tenant_id（GET）传递；服务端 fail-closed 解析。
  saveCommercialTerm: (tenderId, data = {}, tenantId = defaultTenant()) =>
    request('/api/commercial/terms', {
      method: 'POST',
      body: JSON.stringify({ tenant_id: Number(tenantId), tender_id: Number(tenderId), ...data }),
    }),
  getCommercialTerm: (tenderId, tenantId = defaultTenant()) =>
    request(`/api/commercial/terms?tenant_id=${tenantId}&tender_id=${tenderId}`),
  submitCommercialTerm: (termId, tenantId = defaultTenant()) =>
    request(`/api/commercial/terms/${termId}/submit?tenant_id=${tenantId}`, { method: 'POST' }),
  approveCommercialTerm: (termId, tenantId = defaultTenant()) =>
    request(`/api/commercial/terms/${termId}/approve?tenant_id=${tenantId}`, { method: 'POST' }),

  // ---- 006D-R — Project Commander Workspace（恰好 3 个 project-scoped 端点，消费 sealed API）----
  // 仅消费 006C 冻结契约：GET situation / GET actions / POST advisory-runs。
  // 不新增任何 Commander API、不直连 Provider/WorkBuddy、无 /commands/{id}/execute 通用执行端点。
  // payload 须由 commanderContract.buildAdvisoryPayload 白名单构造（绝不含服务端权威键）。
  getCommanderSituation: (projectId) => request(`/api/projects/${projectId}/bid-commander/situation`),
  getCommanderActions: (projectId) => request(`/api/projects/${projectId}/bid-commander/actions`),
  createCommanderAdvisory: (projectId, payload) =>
    request(`/api/projects/${projectId}/bid-commander/advisory-runs`, body(payload)),

  // ---- TASK-AI-BID-006 — Proposal Generation Workbench ----
  // 租户由服务端会话推导（require_legacy_tenant，fail closed），前端不传 tenant_id。
  // 前端只发请求，绝不自行决定权限/状态机状态/审批有效性；Draft-only 红线由服务端强制。
  pgCreatePlan: (data) => request('/api/proposal-generation/plans', body(data)),
  pgListPlans: (params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') q.set(k, String(v))
    })
    const qs = q.toString()
    return request(`/api/proposal-generation/plans${qs ? `?${qs}` : ''}`)
  },
  pgGetPlan: (planId) => request(`/api/proposal-generation/plans/${planId}`),
  pgGenerateSections: (planId) =>
    request(`/api/proposal-generation/plans/${planId}/generate-sections`, body({})),
  pgPlanStatus: (planId) => request(`/api/proposal-generation/plans/${planId}/status`),
  pgPlanContext: (planId) => request(`/api/proposal-generation/plans/${planId}/context`),
  pgPlanQuality: (planId, runReview = true) =>
    request(`/api/proposal-generation/plans/${planId}/quality?run_review=${runReview}`),
  pgAssemble: (planId) =>
    request(`/api/proposal-generation/plans/${planId}/assemble`, body({})),
  pgDraftPreview: (planId) =>
    request(`/api/proposal-generation/plans/${planId}/draft-preview`),
  pgGetSectionTask: (stId) => request(`/api/proposal-generation/section-tasks/${stId}`),
  pgExecuteInternal: (stId, instruction = '') =>
    request(`/api/proposal-generation/section-tasks/${stId}/execute-internal`, body({ instruction })),
  pgExecuteExternal: (stId, instruction = '') =>
    request(`/api/proposal-generation/section-tasks/${stId}/execute-external`, body({ instruction })),
  pgAdvanceExternal: (stId) =>
    request(`/api/proposal-generation/section-tasks/${stId}/advance-external`, body({})),
  // 章节任务包（多执行端共用的写作依据，含可直接复制的中文提示词）
  pgTaskPackage: (stId) =>
    request(`/api/proposal-generation/section-tasks/${stId}/task-package`),
  // 章节编写思路与框架大纲
  pgGenerateOutlines: (planId, useLlm = false, context = '') =>
    request(`/api/proposal-generation/plans/${planId}/outlines/generate`,
      body({ use_llm: useLlm, context })),
  pgListOutlines: (planId) =>
    request(`/api/proposal-generation/plans/${planId}/outlines`),
  pgSaveOutline: (planId, sectionType, data) =>
    request(`/api/proposal-generation/plans/${planId}/outlines/${encodeURIComponent(sectionType)}`,
      { method: 'PUT', body: JSON.stringify(data) }),
  pgReviewSection: (stId, approved, notes = '') =>
    request(`/api/proposal-generation/section-tasks/${stId}/review`, body({ approved, notes })),
  // 外部执行端结果回传（正文 → 待人工审核，绝不自动成为正式版本）
  pgSubmitExternalResult: (stId, content, executor = '', note = '') =>
    request(`/api/proposal-generation/section-tasks/${stId}/submit-external-result`,
      body({ content, executor, note })),
  pgRetrySection: (stId) =>
    request(`/api/proposal-generation/section-tasks/${stId}/retry`, body({})),
  pgCancelSection: (stId, reason = '') =>
    request(`/api/proposal-generation/section-tasks/${stId}/cancel`, body({ reason })),

  // Phase 38 — 项目时间控制（里程碑倒排 + 站内提醒）
  // 租户统一由 request() 注入 X-Tenant-ID；服务端 fail-closed 解析。
  // 红线：actual_at 只能经 complete 端点由服务端写入；status 不可直写。
  msListMilestones: (params = {}, tenantId = defaultTenant()) =>
    request(withQuery('/api/milestones', params), { headers: { 'X-Tenant-ID': String(tenantId) } }),
  msCreateMilestone: (data, tenantId = defaultTenant()) =>
    request('/api/milestones', { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  msUpdateMilestone: (id, data, tenantId = defaultTenant()) =>
    request(`/api/milestones/${id}`, {
      method: 'PATCH', body: JSON.stringify(data),
      headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  msCompleteMilestone: (id, data = {}, tenantId = defaultTenant()) =>
    request(`/api/milestones/${id}/complete`, {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  msCancelMilestone: (id, tenantId = defaultTenant()) =>
    request(`/api/milestones/${id}/cancel`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  msBackplan: (data, tenantId = defaultTenant()) =>
    request('/api/milestones/backplan', {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  rmListReminders: (params = {}, tenantId = defaultTenant()) =>
    request(withQuery('/api/reminders', params), { headers: { 'X-Tenant-ID': String(tenantId) } }),
  rmCreateReminder: (data, tenantId = defaultTenant()) =>
    request('/api/reminders', { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  rmCancelReminder: (id, tenantId = defaultTenant()) =>
    request(`/api/reminders/${id}/cancel`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  rmDismissReminder: (id, tenantId = defaultTenant()) =>
    request(`/api/reminders/${id}/dismiss`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  rmScanReminders: (data = {}, tenantId = defaultTenant()) =>
    request('/api/reminders/scan', {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),

  // Phase 39.1 — 递交/封装/开标物流留痕
  // 红线：confirmed_by 由服务端派生，绝不传；确认走专用端点。
  lgListRecords: (params = {}, tenantId = defaultTenant()) =>
    request(withQuery('/api/logistics/records', params), { headers: { 'X-Tenant-ID': String(tenantId) } }),
  lgCreateRecord: (data, tenantId = defaultTenant()) =>
    request('/api/logistics/records', { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  lgConfirmRecord: (id, data = {}, tenantId = defaultTenant()) =>
    request(`/api/logistics/records/${id}/confirm`, {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  lgCancelRecord: (id, tenantId = defaultTenant()) =>
    request(`/api/logistics/records/${id}/cancel`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  lgProgress: (tenderId, tenantId = defaultTenant()) =>
    request(withQuery('/api/logistics/progress', { tender_id: tenderId }),
      { headers: { 'X-Tenant-ID': String(tenantId) } }),

  // Phase 39.2 — 问询函（AI 起草 advisory；发函须人工触发）
  inqListLetters: (params = {}, tenantId = defaultTenant()) =>
    request(withQuery('/api/inquiry-letters', params), { headers: { 'X-Tenant-ID': String(tenantId) } }),
  inqCreateLetter: (data, tenantId = defaultTenant()) =>
    request('/api/inquiry-letters', { ...body(data), headers: { 'X-Tenant-ID': String(tenantId) } }),
  inqUpdateLetter: (id, data, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}`, {
      method: 'PATCH', body: JSON.stringify(data),
      headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  inqDraftLetter: (id, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}/draft`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  inqSendLetter: (id, data = {}, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}/send`, {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  inqReplyLetter: (id, data, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}/reply`, {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  inqCloseLetter: (id, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}/close`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  inqCancelLetter: (id, tenantId = defaultTenant()) =>
    request(`/api/inquiry-letters/${id}/cancel`, {
      ...body({}), headers: { 'X-Tenant-ID': String(tenantId) },
    }),

  // Phase 39.3 — 指标自动比对（advisory 只读，不写正式匹配结论）
  matchEvaluate: (data, tenantId = defaultTenant()) =>
    request('/api/matches/evaluate', {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
  matchAiAssist: (data, tenantId = defaultTenant()) =>
    request('/api/matches/ai-assist', {
      ...body(data), headers: { 'X-Tenant-ID': String(tenantId) },
    }),
}
