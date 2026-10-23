// Phase 13.5 — api.js 行为测试（查询串拼装 / 认证头 / 401 与错误语义）。
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/api.js'

function jsonResponse(body, { status = 200 } = {}) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

function stubFetch(handler) {
  const calls = []
  globalThis.fetch = vi.fn(async (url, options) => {
    calls.push({ url, options })
    return handler(url, options)
  })
  return calls
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  window.location.href = '/'
})

describe('查询串拼装', () => {
  it('aiMetrics 带上全部非空参数', async () => {
    const calls = stubFetch(() => jsonResponse({ series: [] }))
    await api.aiMetrics(7, { window_minutes: 60, bucket_minutes: 60 })
    expect(calls[0].url).toBe('/api/tenants/7/ai/metrics?window_minutes=60&bucket_minutes=60')
  })

  it('aiMetrics 忽略空串 / null / undefined，但保留 false', async () => {
    const calls = stubFetch(() => jsonResponse({}))
    await api.aiMetrics(7, {
      window_minutes: 60, agent: '', provider: null,
      execution_mode: undefined, success: false,
    })
    expect(calls[0].url).toBe('/api/tenants/7/ai/metrics?window_minutes=60&success=false')
  })

  it('aiMetrics 无有效参数时不带问号', async () => {
    const calls = stubFetch(() => jsonResponse({}))
    await api.aiMetrics(1)
    expect(calls[0].url).toBe('/api/tenants/1/ai/metrics')
  })

  it('aiAlerts 传递阈值覆盖参数', async () => {
    const calls = stubFetch(() => jsonResponse({ alerts: [] }))
    await api.aiAlerts(3, { window_minutes: 60, error_rate: 0.1, min_calls: 2 })
    expect(calls[0].url).toBe(
      '/api/tenants/3/ai/alerts?window_minutes=60&error_rate=0.1&min_calls=2')
  })

  it('aiPlatformConfig 为无参只读路径', async () => {
    const calls = stubFetch(() => jsonResponse({}))
    await api.aiPlatformConfig()
    expect(calls[0].url).toBe('/api/platform/ai-config')
  })
})

describe('认证头', () => {
  it('有 token 时附带 Bearer', async () => {
    localStorage.setItem('token', 'tok-123')
    const calls = stubFetch(() => jsonResponse({}))
    await api.aiMetrics(1)
    expect(calls[0].options.headers.Authorization).toBe('Bearer tok-123')
  })

  it('无 token 时不附带 Authorization', async () => {
    const calls = stubFetch(() => jsonResponse({}))
    await api.aiMetrics(1)
    expect(calls[0].options.headers.Authorization).toBeUndefined()
  })
})

describe('错误语义', () => {
  it('401 清 token 并回登录页，抛出未登录', async () => {
    localStorage.setItem('token', 'tok-123')
    stubFetch(() => jsonResponse({ detail: '未登录' }, { status: 401 }))
    await expect(api.aiMetrics(1)).rejects.toThrow('未登录或会话已过期')
    expect(localStorage.getItem('token')).toBeNull()
    expect(window.location.href).toBe('/')
  })

  it('401 且 detail 含「过期」时记录 sessionExpired 供登录页提示', async () => {
    stubFetch(() => jsonResponse({ detail: '会话已过期，请重新登录' }, { status: 401 }))
    await expect(api.aiMetrics(1)).rejects.toThrow()
    expect(sessionStorage.getItem('sessionExpired')).toBe('1')
  })

  it('非 2xx 抛出状态码与服务端 detail', async () => {
    stubFetch(() => jsonResponse(
      { detail: 'window_minutes 必须是 1~43200 的整数' }, { status: 400 }))
    await expect(api.aiAlerts(1, { window_minutes: 0 }))
      .rejects.toThrow('请求失败: 400 — window_minutes 必须是 1~43200 的整数')
  })

  it('非 2xx 且响应体非 JSON 时仍抛出状态码', async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false, status: 503, json: async () => { throw new Error('not json') },
    }))
    await expect(api.aiPlatformConfig()).rejects.toThrow('请求失败: 503')
  })

  // V1.0-42：错误对象携带 status/errorCode，前端写路径据此识别 409 语义
  // （LEGACY_PROJECT_CANONICAL）并给出「作战项目」页指引。
  it('非 2xx 错误对象携带 status 与 errorCode（409 canonical 闸可识别）', async () => {
    stubFetch(() => jsonResponse(
      {
        detail: '项目 7 是 canonical BizProject，legacy 集合不可作为其子键',
        error_code: 'LEGACY_PROJECT_CANONICAL',
        project_id: 7,
      },
      { status: 409 },
    ))
    let caught = null
    try {
      await api.aiMetrics(1)
    } catch (e) {
      caught = e
    }
    expect(caught).toBeInstanceOf(Error)
    expect(caught.status).toBe(409)
    expect(caught.errorCode).toBe('LEGACY_PROJECT_CANONICAL')
    expect(caught.message).toContain('请求失败: 409')
    expect(caught.message).toContain('canonical BizProject')
  })

  it('非 2xx 无 error_code 时不挂 errorCode 字段', async () => {
    stubFetch(() => jsonResponse({ detail: 'bad request' }, { status: 400 }))
    let caught = null
    try {
      await api.aiMetrics(1)
    } catch (e) {
      caught = e
    }
    expect(caught.status).toBe(400)
    expect(caught.errorCode).toBeUndefined()
  })
})

describe('Agent 对话契约', () => {
  it('只发送 message 与 task_id，不发送身份或确认字段', async () => {
    const calls = stubFetch(() => jsonResponse({ reply: 'ok', tool_calls: [], final: false }))
    await api.chatWithAgent('bid-assistant', '查询项目', 'task-7')
    expect(calls[0].url).toBe('/api/agents/bid-assistant/chat')
    expect(JSON.parse(calls[0].options.body)).toEqual({
      message: '查询项目', task_id: 'task-7',
    })
  })

  it('工具与任务范围目录使用编码后的 Agent 路径', async () => {
    const calls = stubFetch(() => jsonResponse({ tools: [], tasks: [] }))
    await api.getAgentTools('bid assistant')
    await api.getAgentTasks('bid assistant')
    expect(calls.map((call) => call.url)).toEqual([
      '/api/agents/bid%20assistant/tools',
      '/api/agents/bid%20assistant/tasks',
    ])
  })
})
