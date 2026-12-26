// 统一项目上下文 store（UNIFIED_PROJECT_PLATFORM_01）
//
// 设计约束：
// - 全平台只有这一处「当前项目」状态；页面不得各自 holdings 第二套。
// - 持久化到 localStorage，刷新/重开后可恢复；切换租户时项目上下文必须失效重置。
// - 只保存 id，不缓存业务数据（避免跨项目脏读）。
// - 纯模块：不依赖 React 渲染，可在任意位置 getState()。
import { create } from 'zustand'
import { useTenantStore } from './tenantStore'

const STORAGE_KEY = 'bid.currentProjectId'

function readStored(tenantId: number): number | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    // 绑定租户：换租户后旧项目必须失效，否则会带着上一个租户的 project_id 请求
    if (!parsed || parsed.tenantId !== tenantId) return null
    const n = Number(parsed.projectId)
    return Number.isFinite(n) && n > 0 ? Math.trunc(n) : null
  } catch {
    return null
  }
}

export interface ProjectState {
  projectId: number | null
  projectName: string | null
  setProject: (id: number | null, name?: string | null) => void
  clear: () => void
}

export const useProjectStore = create<ProjectState>()((set) => ({
  projectId: readStored(useTenantStore.getState().currentTenantId),
  projectName: null,
  setProject: (id) => {
    const n = id === null ? null : Number(id)
    const pid = Number.isFinite(n as number) && (n as number) > 0 ? Math.trunc(n as number) : null
    const tenantId = useTenantStore.getState().currentTenantId
    try {
      if (pid === null) localStorage.removeItem(STORAGE_KEY)
      else localStorage.setItem(STORAGE_KEY, JSON.stringify({ tenantId, projectId: pid }))
    } catch { /* 隐私模式忽略 */ }
    // 只存 id：名称由服务端 context 端点回填，避免过期缓存
    set({ projectId: pid, projectName: null })
  },
  clear: () => {
    try { localStorage.removeItem(STORAGE_KEY) } catch { /* ignore */ }
    set({ projectId: null, projectName: null })
  },
}))

// 租户切换 → 项目上下文立即失效（跨租户项目不可继续使用）
useTenantStore.subscribe((state, prev) => {
  if (state.currentTenantId !== prev.currentTenantId) {
    useProjectStore.getState().clear()
  }
})

/** 读取当前项目 id（供非 React 模块使用）。 */
export function currentProjectId(): number | null {
  return useProjectStore.getState().projectId
}
