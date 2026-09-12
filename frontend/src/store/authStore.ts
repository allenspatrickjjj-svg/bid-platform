// 认证状态：跨页面集中管理登录态与当前用户（Phase 13.2 / Phase 13.1 类型化）。
// 取代此前散落在 App.jsx 的 useState（authState/user）与一堆 useCallback。
// 失败时一律 fail-closed：me() 失败 / 未登录 → 回到登录态，绝不伪造就绪态。
import { create } from 'zustand'
import { api } from '../api'

/** loading=校验中；login=需登录；force-change=强制改密；ready=就绪。 */
export type AuthStateName = 'loading' | 'login' | 'force-change' | 'ready'

/** /api/auth/me 返回的用户；其余字段随后端演进，故保留索引签名。 */
export interface AuthUser {
  name?: string
  username?: string
  role?: string
  title?: string
  must_change_password?: boolean
  [key: string]: unknown
}

export interface AuthStore {
  authState: AuthStateName
  user: AuthUser | null
  validate: () => Promise<void>
  logout: () => Promise<void>
  onPasswordChanged: (updatedUser: AuthUser | null) => void
}

export const useAuthStore = create<AuthStore>()((set) => ({
  authState: 'loading',
  user: null,

  // 挂载时 + 登录/改密成功后复用：校验当前 token 是否有效并填充用户
  validate: async () => {
    if (!api.isLoggedIn()) {
      set({ authState: 'login' })
      return
    }
    try {
      const u = (await api.me()) as AuthUser
      set({ user: u, authState: u.must_change_password ? 'force-change' : 'ready' })
    } catch {
      // 401 / 网络错误：回到登录态（api.js 会清 token 并回根路径）
      set({ authState: 'login' })
    }
  },

  // 退出登录：清空本地态与 token
  logout: async () => {
    await api.logout().catch(() => {})
    set({ user: null, authState: 'login' })
  },

  // 强制改密成功：后端已轮换 token 并返回更新后的用户，直接进入系统
  onPasswordChanged: (updatedUser: AuthUser | null) =>
    set({ user: updatedUser ?? null, authState: 'ready' }),
}))
