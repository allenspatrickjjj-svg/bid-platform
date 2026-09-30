/**
 * 006D-R-C1 §4/§5 — Commander canonical 路由 + 动态当前项目解析（纯函数，可单测，无 node 依赖）。
 *
 * 决策：Commander 浏览器路由统一为 canonical /projects/:projectId/commander；
 * legacy 驾驶舱 /project/:id 保留（不在本任务迁移）。MODULES 中以占位符 '/project/1'（驾驶舱）
 * 与 '/projects/1'（指挥台）表示「当前项目根」，运行时按真实 projectId 替换，杜绝硬编码。
 */
export const COMMANDER_CANONICAL_ROUTE = '/projects/:projectId/commander'
export const COMMANDER_NAV_PLACEHOLDER = '/projects/1/commander'

/** 从当前 pathname 推导真实当前项目 id（兼容 legacy /project/:id 与 canonical /projects/:projectId）。 */
export function currentProjectIdFrom(pathname: string): string {
  const m = pathname.match(/\/projects?\/(\d+)/)
  return m?.[1] ?? '1'
}

/** 将 MODULES 中的「当前项目占位符」解析为带真实 projectId 的路径（保留 legacy 驾驶舱 /project/1）。 */
export function resolveModulePath(p: string, currentProjectId: string): string {
  return p
    .replace('/project/1', `/project/${currentProjectId}`)
    .replace('/projects/1', `/projects/${currentProjectId}`)
}
