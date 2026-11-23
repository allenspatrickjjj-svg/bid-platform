import { beforeEach, describe, expect, it, vi } from 'vitest'

const calls = []

beforeEach(() => {
  calls.length = 0
  sessionStorage.clear()
  localStorage.clear()
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body })
    return {
      ok: true, status: 200,
      json: async () => ({ execution_id: 'req_1', review_state: 'WAITING_HUMAN', strategy: 's' }),
    }
  })
})

async function importApi() {
  const mod = await import('../src/api.js')
  return mod.api
}

describe('AI 策略 Apply 契约', () => {
  it('suggestStrategy 必须携带用户选择的 score_item_id', async () => {
    const api = await importApi()
    await api.suggestStrategy(7, { id: 42, name: '方案', category: '技术' })
    const body = JSON.parse(calls.at(-1).body)
    expect(body.project_id).toBe(7)
    expect(body.score_item_id).toBe(42)
  })

  it('score_item_id 优先于 item 内可能存在的同名字段', async () => {
    const api = await importApi()
    await api.suggestStrategy(7, { id: 42, score_item_id: 999 })
    expect(JSON.parse(calls.at(-1).body).score_item_id).toBe(42)
  })

  it('applyReview 打 POST /api/ai/reviews/{id}/apply', async () => {
    const api = await importApi()
    await api.applyReview('req_1')
    const c = calls.at(-1)
    expect(c.url).toContain('/api/ai/reviews/req_1/apply')
    expect(c.method).toBe('POST')
  })

  it('applyReview 可携带 expected_version', async () => {
    const api = await importApi()
    await api.applyReview('req_1', 3)
    expect(JSON.parse(calls.at(-1).body).expected_version).toBe(3)
  })

  it('409 的 {code,message} 会被展开为 errorCode，页面能区分语义', async () => {
    const api = await importApi()
    globalThis.fetch = vi.fn(async () => ({
      ok: false, status: 409,
      json: async () => ({ detail: { code: 'VERSION_CONFLICT', message: '被他人更新' } }),
    }))
    await expect(api.applyReview('req_1')).rejects.toMatchObject({
      status: 409, errorCode: 'VERSION_CONFLICT',
    })
  })
})
