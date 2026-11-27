// 租户状态：跨页面唯一租户来源（Phase 13.2 状态管理 / Phase 13.1 类型化）。
// 该 store 为纯模块，不依赖 api / React 渲染，可在任意模块经 getState() 安全读取。
//
// 交付租户口径（2026-10-20）：平台为多租户；本地交付库中的业务主体是
// tenant 3「Local Delivery Business Tenant」（承载招标 / 产品 / 选型版本 / 项目 /
// 报价 / AI 执行），与 deploy/local-prod/docker-compose.yml 的
// BID_LOCAL_PROVISION_BIZ_ADMIN_TENANT=3 保持一致。
// tenant 1「Legacy Default Tenant」仅为遗留默认壳（无治理主体、无业务数据），
// 因此默认租户取 3，使开箱即用的界面直接呈现真实业务数据。
// 若部署库的业务主体为其它租户，只需修改此常量（页面不硬编码租户）。
import { create } from 'zustand'

export const DEFAULT_TENANT_ID = 3
const STORAGE_KEY = 'bid.currentTenantId'

/** 读取上次选择的租户；非法值回退默认租户。 */
function initialTenantId(): number {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const n = Number(raw)
    return Number.isFinite(n) && n > 0 ? Math.trunc(n) : DEFAULT_TENANT_ID
  } catch {
    return DEFAULT_TENANT_ID
  }
}

export interface TenantState {
  currentTenantId: number
  /** 切换租户；非法值回退默认租户，避免拼错导致跨租户越权。 */
  setTenantId: (id: number | string) => void
}

export const useTenantStore = create<TenantState>()((set) => ({
  currentTenantId: initialTenantId(),
  setTenantId: (id: number | string) => {
    const n = Number(id)
    const next = Number.isFinite(n) && n > 0 ? Math.trunc(n) : DEFAULT_TENANT_ID
    try { localStorage.setItem(STORAGE_KEY, String(next)) } catch { /* 隐私模式忽略 */ }
    set({ currentTenantId: next })
  },
}))
