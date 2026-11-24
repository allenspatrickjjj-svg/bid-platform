import { beforeEach, describe, expect, it, vi } from 'vitest'

const calls = []
let nextResponse = null

beforeEach(() => {
  calls.length = 0
  sessionStorage.clear()
  localStorage.clear()
  nextResponse = null
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body })
    if (nextResponse) {
      const { status = 200, payload = {} } = nextResponse
      return { ok: status < 400, status, json: async () => payload }
    }
    return { ok: true, status: 200, json: async () => ({ modules: [], documents: [] }) }
  })
})

async function importApi() { return (await import('../src/api.js')).api }

describe('技术方案编制契约（TP-02）', () => {
  it('章节列表按 project 读取', async () => {
    const api = await importApi()
    await api.proposalModules(7)
    expect(calls.at(-1).url).toBe('/api/proposal/projects/7/modules')
    expect(calls.at(-1).method).toBe('GET')
  })

  it('保存正文必须携带 expected_version', async () => {
    const api = await importApi()
    await api.saveModuleContent(3, '正文', 2)
    const body = JSON.parse(calls.at(-1).body)
    expect(calls.at(-1).url).toBe('/api/proposal/modules/3')
    expect(calls.at(-1).method).toBe('PUT')
    expect(body).toEqual({ content: '正文', expected_version: 2 })
  })

  it('AI 生成只打 generate 端点，不携带 _target', async () => {
    const api = await importApi()
    await api.generateModuleDraft(3)
    const last = calls.at(-1)
    expect(last.url).toBe('/api/proposal/modules/3/generate')
    expect(last.method).toBe('POST')
    expect(last.body).toBe('{}')
    expect(JSON.stringify(last.body)).not.toContain('_target')
  })

  it('批准后再应用：两条独立请求', async () => {
    const api = await importApi()
    await api.approveReview('req_9', { comments: 'ok' })
    await api.applyReview('req_9')
    const [a, b] = calls.slice(-2)
    expect(a.url).toBe('/api/ai/reviews/req_9/approve')
    expect(b.url).toBe('/api/ai/reviews/req_9/apply')
  })

  it('驳回走 reject 端点', async () => {
    const api = await importApi()
    await api.rejectReview('req_9', { comments: '不合规' })
    expect(calls.at(-1).url).toBe('/api/ai/reviews/req_9/reject')
  })

  it('VERSION_CONFLICT 错误向上抛出，便于页面提示', async () => {
    nextResponse = { status: 409, payload: { detail: { code: 'VERSION_CONFLICT' } } }
    const api = await importApi()
    await expect(api.saveModuleContent(3, 'x', 0)).rejects.toBeTruthy()
  })

  it('重复 Apply 的 409 不被吞掉', async () => {
    nextResponse = { status: 409, payload: { detail: { code: 'ALREADY_APPLIED' } } }
    const api = await importApi()
    await expect(api.applyReview('req_9')).rejects.toBeTruthy()
  })

  it('无权限 403 不被吞掉', async () => {
    nextResponse = { status: 403, payload: { detail: 'forbidden' } }
    const api = await importApi()
    await expect(api.generateModuleDraft(3)).rejects.toBeTruthy()
  })

  it('刷新后读取的是服务端正文（不做本地缓存伪造）', async () => {
    nextResponse = { status: 200, payload: { modules: [{ id: 3, name: '技术方案', version: 4, content: '真实正文' }] } }
    const api = await importApi()
    const res = await api.proposalModules(7)
    expect(res.modules[0].content).toBe('真实正文')
    expect(res.modules[0].version).toBe(4)
  })
})
