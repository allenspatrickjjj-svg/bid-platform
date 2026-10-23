/**
 * V1.0-42 — legacy 集合写路径统一错误面。
 *
 * 背景（二次根因）：legacy 集合表（score/product/task/inquiry/scheme）的
 * project_id 外键锁死 legacy projects.id。当靶项目是 canonical BizProject 时，
 * 集合写只会拿到外键 IntegrityError → 500，而页面无 catch，表现为「新增成功
 * 但表格空、KPI 全零」的静默失败。后端已对该靶开 409
 * （LEGACY_PROJECT_CANONICAL，见 canonical_cutover.py），本模块把该语义转成
 * 用户可见的指引：canonical 项目的权威入口是「作战项目」页。
 */

export interface ApiErrorLike extends Error {
  status?: number
  errorCode?: string
}

export const CANONICAL_PROJECT_GATE = 'LEGACY_PROJECT_CANONICAL'

/** 该错误是否命中「legacy 集合写靶 canonical 项目」闸（409）。 */
export function isCanonicalProjectGate(e: unknown): boolean {
  if (!e || typeof e !== 'object') return false
  const err = e as ApiErrorLike
  if (err.errorCode === CANONICAL_PROJECT_GATE) return true
  // 兜底：errorCode 缺失（如非 request() 抛出的错误）时按 409 + detail 文案识别
  return err.status === 409 && typeof err.message === 'string'
    && err.message.includes('canonical BizProject')
}

/**
 * 写操作失败的用户可读文案（供 notify(..., 'err') 使用）。
 * canonical 靶场景追加「作战项目」页指引；其余错误透传服务端 detail。
 */
export function writeFailureMessage(action: string, e: unknown): string {
  const msg = e instanceof Error ? e.message : String(e)
  if (isCanonicalProjectGate(e)) {
    return `${action}失败：${msg}。请改用「作战项目」页管理 canonical 项目（legacy 集合不可挂在其下）`
  }
  return `${action}失败：${msg}`
}
