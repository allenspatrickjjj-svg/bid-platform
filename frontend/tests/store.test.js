// Phase 13.2 — 前端状态管理（zustand store）单测。
// 覆盖三个 store 的初始状态、动作与边界：tenant / observability（纯模块）+
// auth（mock api 后验证 fail-closed 语义）。
import { describe, expect, it, vi, beforeEach } from 'vitest'

// 必须置于 import 之前（vitest 会提升 vi.mock），使 authStore 注入的 api 走 mock
vi.mock('../src/api.js', () => ({
  api: {
    isLoggedIn: vi.fn(() => true),
    me: vi.fn(async () => ({ name: 'tester', must_change_password: false })),
    logout: vi.fn(async () => {}),
  },
}))

import { useTenantStore, DEFAULT_TENANT_ID } from '../src/store/tenantStore'
import { useObservabilityStore, EMPTY_OBS_FILTER } from '../src/store/observabilityStore'
import { useAuthStore } from '../src/store/authStore'

const api = (await import('../src/api.js')).api

beforeEach(() => {
  useTenantStore.setState({ currentTenantId: DEFAULT_TENANT_ID })
  useObservabilityStore.setState({ filter: { ...EMPTY_OBS_FILTER }, windowIdx: 2, metric: 'calls' })
  useAuthStore.setState({ authState: 'loading', user: null })
})

describe('tenantStore', () => {
  it('默认租户为交付租户（DEFAULT_TENANT_ID=3，与 BID_LOCAL_PROVISION_BIZ_ADMIN_TENANT 一致）', () => {
    expect(DEFAULT_TENANT_ID).toBe(3)
    expect(useTenantStore.getState().currentTenantId).toBe(DEFAULT_TENANT_ID)
  })
  it('setTenantId 生效', () => {
    useTenantStore.getState().setTenantId(3)
    expect(useTenantStore.getState().currentTenantId).toBe(3)
  })
  it('非法租户回退默认（防拼错导致跨租户越权）', () => {
    useTenantStore.getState().setTenantId('abc')
    expect(useTenantStore.getState().currentTenantId).toBe(DEFAULT_TENANT_ID)
    useTenantStore.getState().setTenantId(0)
    expect(useTenantStore.getState().currentTenantId).toBe(DEFAULT_TENANT_ID)
  })
})

describe('observabilityStore', () => {
  it('默认值：空过滤器 / 窗口=2(24h) / 指标=calls', () => {
    const s = useObservabilityStore.getState()
    expect(s.filter).toEqual(EMPTY_OBS_FILTER)
    expect(s.windowIdx).toBe(2)
    expect(s.metric).toBe('calls')
  })
  it('setFilter 单键更新并保留其余维度', () => {
    useObservabilityStore.getState().setFilter('agent', 'bid_doc_parse')
    const f = useObservabilityStore.getState().filter
    expect(f.agent).toBe('bid_doc_parse')
    expect(f.provider).toBe('') // 其余维度未被清空
  })
  it('setWindowIdx / setMetric 生效', () => {
    useObservabilityStore.getState().setWindowIdx(0)
    useObservabilityStore.getState().setMetric('cost')
    expect(useObservabilityStore.getState().windowIdx).toBe(0)
    expect(useObservabilityStore.getState().metric).toBe('cost')
  })
  it('resetFilter 回到空过滤器', () => {
    useObservabilityStore.getState().setFilter('model', 'deepseek-v4-flash')
    useObservabilityStore.getState().resetFilter()
    expect(useObservabilityStore.getState().filter).toEqual(EMPTY_OBS_FILTER)
  })
})

describe('authStore', () => {
  it('validate：正常用户 → ready', async () => {
    await useAuthStore.getState().validate()
    expect(useAuthStore.getState().authState).toBe('ready')
    expect(useAuthStore.getState().user.name).toBe('tester')
  })
  it('validate：must_change_password → force-change', async () => {
    api.me.mockResolvedValueOnce({ name: 'x', must_change_password: true })
    await useAuthStore.getState().validate()
    expect(useAuthStore.getState().authState).toBe('force-change')
  })
  it('validate：未登录（isLoggedIn=false）→ login（fail-closed）', async () => {
    api.isLoggedIn.mockReturnValueOnce(false)
    await useAuthStore.getState().validate()
    expect(useAuthStore.getState().authState).toBe('login')
  })
  it('validate：me() 抛错 → login（fail-closed，绝不伪造就绪）', async () => {
    api.me.mockRejectedValueOnce(new Error('401'))
    await useAuthStore.getState().validate()
    expect(useAuthStore.getState().authState).toBe('login')
  })
  it('logout：清用户并回到 login', async () => {
    useAuthStore.setState({ user: { name: 'u' }, authState: 'ready' })
    await useAuthStore.getState().logout()
    expect(useAuthStore.getState().user).toBeNull()
    expect(useAuthStore.getState().authState).toBe('login')
  })
  it('onPasswordChanged：直接进入 ready', () => {
    useAuthStore.getState().onPasswordChanged({ name: 'newuser' })
    expect(useAuthStore.getState().authState).toBe('ready')
    expect(useAuthStore.getState().user.name).toBe('newuser')
  })
})
