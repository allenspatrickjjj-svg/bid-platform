// 统一 API 封装：前后端同源时用相对路径；开发时经 Vite 代理转发。
const BASE = ''

function getToken() {
  return localStorage.getItem('token')
}

function setToken(t) {
  if (t) localStorage.setItem('token', t)
  else localStorage.removeItem('token')
}

function gotoLogin() {
  setToken(null)
  window.location.hash = '#/login'
  window.location.reload()
}

async function request(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch(`${BASE}${path}`, { ...options, headers })
  if (res.status === 401) {
    gotoLogin()
    throw new Error('未登录或会话已过期')
  }
  if (!res.ok) {
    let detail = ''
    try {
      const j = await res.json()
      detail = j.detail ? ` — ${j.detail}` : ''
    } catch { /* 忽略解析失败 */ }
    throw new Error(`请求失败: ${res.status}${detail}`)
  }
  return res.json()
}

const body = (data) => ({ method: 'POST', body: JSON.stringify(data) })
const patch = (data) => ({ method: 'PATCH', body: JSON.stringify(data) })

export const api = {
  // ---- 认证 ----
  login: (username, password) =>
    request('/api/auth/login', body({ username, password })).then((r) => {
      setToken(r.token)
      return r
    }),
  logout: () => request('/api/auth/logout', { method: 'POST' }).finally(() => setToken(null)),
  me: () => request('/api/auth/me'),
  getUsers: () => request('/api/auth/users'),
  createUser: (data) => request('/api/auth/users', body(data)),
  updateUser: (id, data) => request(`/api/auth/users/${id}`, patch(data)),
  deleteUser: (id) => request(`/api/auth/users/${id}`, { method: 'DELETE' }),

  isLoggedIn: () => !!getToken(),

  // ---- 读 ----
  getHome: () => request('/api/home'),
  getProjects: () => request('/api/projects'),
  getDashboard: (id) => request(`/api/projects/${id}/dashboard`),
  getSampleDoc: () => request('/api/biddoc/sample'),
  getResults: () => request('/api/results'),
  getStats: () => request('/api/stats'),
  getKnowledge: (q = '') => request(`/api/knowledge/products?q=${encodeURIComponent(q)}`),
  search: (q = '') => request(`/api/search?q=${encodeURIComponent(q)}`),
  analyzeDoc: (formData) => {
    const headers = {}
    const token = getToken()
    if (token) headers['Authorization'] = `Bearer ${token}`
    return fetch(`${BASE}/api/biddoc/analyze`, { method: 'POST', body: formData, headers }).then((r) => {
      if (r.status === 401) { gotoLogin(); throw new Error('未登录或会话已过期') }
      if (!r.ok) throw new Error(`请求失败: ${r.status}`)
      return r.json()
    })
  },

  // ---- AI 能力 ----
  getAIConfig: () => request('/api/ai/config'),
  saveAIConfig: (data) => request('/api/ai/config', { method: 'PUT', body: JSON.stringify(data) }),
  testAI: () => request('/api/ai/test', body({})),
  rewriteModule: (projectId, module, category) =>
    request('/api/ai/rewrite', body({ project_id: projectId, module, category })),
  suggestStrategy: (projectId, item) =>
    request('/api/ai/strategy', body({ project_id: projectId, ...item })),
  getDocHistory: () => request('/api/ai/documents'),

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
  applyAnalysis: (projectId, scoreItems, tasks) =>
    request('/api/biddoc/apply', body({ project_id: projectId, score_items: scoreItems, tasks })),
  batchTasks: (projectId, names, extra = {}) =>
    request(`/api/projects/${projectId}/tasks/batch`, body({ names, ...extra })),

  // ---- 投标作战新域（V1.0-07 bidops REST：企业 / 作战项目 / 招标）----
  // 新多租户域（enterprise/tender/...）归属默认租户 1；服务端仍强制租户隔离，
  // 跨租户 / 未授权访问一律 404。tenantId 由前端显式传入以便后续多租户切换。
  listEnterprises: (tenantId = 1) => request(`/api/tenants/${tenantId}/enterprises`),
  createEnterprise: (tenantId, data) => request(`/api/tenants/${tenantId}/enterprises`, body(data)),
  getEnterprise: (id) => request(`/api/enterprises/${id}`),

  listBidProjects: (tenantId = 1, enterpriseId = null) =>
    request(`/api/tenants/${tenantId}/projects${enterpriseId ? `?enterprise_id=${enterpriseId}` : ''}`),
  createBidProject: (tenantId, data) => request(`/api/tenants/${tenantId}/projects`, body(data)),
  getBidProject: (id) => request(`/api/projects/${id}`),

  listTenders: (tenantId = 1) => request(`/api/tenants/${tenantId}/tenders`),
  createTender: (tenantId, data) => request(`/api/tenants/${tenantId}/tenders`, body(data)),
  getTender: (id) => request(`/api/tenders/${id}`),
  listTenderSections: (id, tenantId = 1) => request(`/api/tenders/${id}/sections?tenant_id=${tenantId}`),
  createTenderSection: (id, data) => request(`/api/tenders/${id}/sections`, body({ tenant_id: 1, ...data })),
  listTenderRequirements: (id, tenantId = 1) => request(`/api/tenders/${id}/requirements?tenant_id=${tenantId}`),
  createTenderRequirement: (id, data) => request(`/api/tenders/${id}/requirements`, body({ tenant_id: 1, ...data })),
  listTenderDocuments: (id, tenantId = 1) => request(`/api/tenders/${id}/documents?tenant_id=${tenantId}`),
  createTenderDocument: (id, data) => request(`/api/tenders/${id}/documents`, body({ tenant_id: 1, ...data })),
}