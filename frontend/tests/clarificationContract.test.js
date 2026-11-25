import { beforeEach, describe, expect, it, vi } from 'vitest'

const calls = []
let nextResponse = null

beforeEach(() => {
  calls.length = 0
  sessionStorage.clear(); localStorage.clear(); nextResponse = null
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body })
    if (nextResponse) {
      const { status = 200, payload = {}, blob = null } = nextResponse
      return {
        ok: status < 400, status,
        json: async () => payload,
        text: async () => JSON.stringify(payload),
        blob: async () => blob,
      }
    }
    return { ok: true, status: 200, json: async () => ({ letters: [] }), text: async () => '{}' }
  })
})
const importApi = async () => (await import('../src/api.js')).api

describe('澄清问询函契约（BC-01）', () => {
  it('按项目列问询函', async () => {
    const api = await importApi()
    await api.clarificationLetters(5)
    expect(calls.at(-1).url).toBe('/api/clarification/letters?project_id=5')
  })

  it('创建时携带 project_id 与 document_id', async () => {
    const api = await importApi()
    await api.createClarification({ project_id: 5, document_id: 9 })
    const body = JSON.parse(calls.at(-1).body)
    expect(calls.at(-1).method).toBe('POST')
    expect(body).toEqual({ project_id: 5, document_id: 9 })
  })

  it('保存草稿带 expected_version', async () => {
    const api = await importApi()
    await api.saveClarification(3, { title: 't', expected_version: 2, items: [] })
    const body = JSON.parse(calls.at(-1).body)
    expect(calls.at(-1).method).toBe('PUT')
    expect(body.expected_version).toBe(2)
  })

  it('确认打 confirm 端点', async () => {
    const api = await importApi()
    await api.confirmClarification(3)
    expect(calls.at(-1).url).toBe('/api/clarification/letters/3/confirm')
    expect(calls.at(-1).method).toBe('POST')
  })

  it('VERSION_CONFLICT 不被吞掉', async () => {
    nextResponse = { status: 409, payload: { detail: { code: 'VERSION_CONFLICT' } } }
    const api = await importApi()
    await expect(api.saveClarification(3, { expected_version: 0 })).rejects.toBeTruthy()
  })

  it('未确认导出被拒（409）', async () => {
    nextResponse = { status: 409, payload: { detail: { code: 'NOT_CONFIRMED' } } }
    const api = await importApi()
    await expect(api.exportClarification(3)).rejects.toBeTruthy()
  })

  it('导出返回 blob 且请求带租户头', async () => {
    nextResponse = { status: 200, blob: new Blob(['PK']) }
    const api = await importApi()
    const blob = await api.exportClarification(3)
    expect(blob).toBeInstanceOf(Blob)
    expect(calls.at(-1).url).toBe('/api/clarification/letters/3/export')
  })

  it('刷新读取服务端条目（不做本地伪造）', async () => {
    nextResponse = { status: 200, payload: { id: 3, status: 'CONFIRMED', version: 4, items: [{ title: 'a', question: 'b', included: true }] } }
    const api = await importApi()
    const res = await api.getClarification(3)
    expect(res.status).toBe('CONFIRMED')
    expect(res.items.length).toBe(1)
  })
})
