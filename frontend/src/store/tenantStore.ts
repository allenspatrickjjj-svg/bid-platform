// 租户状态：跨页面唯一租户来源（Phase 13.2 状态管理 / Phase 13.1 类型化）。
// 当前平台为单租户（默认租户 1），此处集中默认并预留 setTenantId 供后续多租户切换。
// 该 store 为纯模块，不依赖 api / React 渲染，可在任意模块经 getState() 安全读取。
import { create } from 'zustand'

export const DEFAULT_TENANT_ID = 1

export interface TenantState {
  currentTenantId: number
  /** 切换租户；非法值回退默认租户，避免拼错导致跨租户越权。 */
  setTenantId: (id: number | string) => void
}

export const useTenantStore = create<TenantState>()((set) => ({
  currentTenantId: DEFAULT_TENANT_ID,
  setTenantId: (id: number | string) => {
    const n = Number(id)
    set({ currentTenantId: Number.isFinite(n) && n > 0 ? Math.trunc(n) : DEFAULT_TENANT_ID })
  },
}))
