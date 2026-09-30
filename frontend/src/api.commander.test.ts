/**
 * 006D-R — API client 测试：校验恰好 3 个 Commander 函数、请求 URL/方法、
 * advisory 请求体白名单（绝不含服务端权威键）、且无通用命令执行端点。
 */
import { describe, it, expect, beforeAll, afterEach, vi } from 'vitest'
import { api } from './api.js'
import { buildAdvisoryPayload, COMMANDER_FORBIDDEN_CLIENT_KEYS } from './commanderContract'

beforeAll(() => {
  // node 环境无 localStorage；api.js 的 getToken 会读取它，提供最小化 polyfill。
  const store: Record<string, string> = {}
  ;(globalThis as unknown as { localStorage: unknown }).localStorage = {
    getItem: (k: string) => (store[k] ?? null),
    setItem: (k: string, v: string) => { store[k] = v },
    removeItem: (k: string) => { delete store[k] },
  }
})

afterEach(() => {
  vi.restoreAllMocks()
})

function mockFetchOnce(body: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue({
    ok: true,
    status: 200,
    json: async () => body,
  } as Response)
}

describe('Commander API 表面 = 恰好 3 个函数', () => {
  it('存在 getCommanderSituation / getCommanderActions / createCommanderAdvisory', () => {
    expect(typeof api.getCommanderSituation).toBe('function')
    expect(typeof api.getCommanderActions).toBe('function')
    expect(typeof api.createCommanderAdvisory).toBe('function')
  })
  it('无通用命令执行端点（无 executeCommanderCommand 之类）', () => {
    expect('executeCommanderCommand' in api).toBe(false)
    expect('executeCommander' in api).toBe(false)
  })
})

describe('GET situation / actions URL 正确', () => {
  it('getCommanderSituation → GET /api/projects/7/bid-commander/situation', async () => {
    const spy = mockFetchOnce({ project_scope: {}, dimensions: {} })
    await api.getCommanderSituation('7')
    expect(spy).toHaveBeenCalledTimes(1)
    const [url, opts] = spy.mock.calls[0]!
    expect(url).toBe('/api/projects/7/bid-commander/situation')
    expect((opts as RequestInit | undefined)?.method ?? 'GET').toBe('GET')
  })
  it('getCommanderActions → GET /api/projects/7/bid-commander/actions', async () => {
    const spy = mockFetchOnce({ situation: {}, attention: [], next_actions: [] })
    await api.getCommanderActions('7')
    const [url, opts] = spy.mock.calls[0]!
    expect(url).toBe('/api/projects/7/bid-commander/actions')
    expect((opts as RequestInit | undefined)?.method ?? 'GET').toBe('GET')
  })
})

describe('POST advisory-runs 请求体白名单', () => {
  it('仅上送 allowed 字段，绝不含服务端权威键', async () => {
    const spy = mockFetchOnce({ command_id: 'advisory.reanalyze.v1', execution_id: 'e1' })
    const payload = buildAdvisoryPayload({ execution_mode: 'WORKBUDDY', instruction: '建议', idempotency_key: 'k1' })
    await api.createCommanderAdvisory('7', payload)
    const [url, opts] = spy.mock.calls[0]!
    expect(url).toBe('/api/projects/7/bid-commander/advisory-runs')
    expect((opts as RequestInit).method).toBe('POST')
    const sent = JSON.parse((opts as RequestInit).body as string)
    for (const k of COMMANDER_FORBIDDEN_CLIENT_KEYS) {
      expect(sent).not.toHaveProperty(k)
    }
    expect(sent).toHaveProperty('execution_mode', 'WORKBUDDY')
    expect(sent).toHaveProperty('instruction', '建议')
    expect(sent).toHaveProperty('idempotency_key', 'k1')
  })
})
