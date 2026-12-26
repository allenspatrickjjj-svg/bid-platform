// 项目作用域解析（UNIFIED_PROJECT_PLATFORM_01 / 工作台）
//
// 唯一规则：**路由参数优先，其次 store**；两者都没有 = 未选择项目。
// 明确禁止 `projects[0]` 之类的兜底——那正是旧方式「默认第一个项目」的问题来源。
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useProjectStore } from '../store/projectStore'

/** 纯函数：给定路由 id 与 store id，算出真实作用域（便于单测）。 */
export function resolveScope(
  routeProjectId?: number | null,
  storeProjectId?: number | null,
): { projectId: number | null; source: 'route' | 'store' | 'none' } {
  const valid = (v?: number | null) =>
    (typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : null)
  const r = valid(routeProjectId)
  if (r !== null) return { projectId: r, source: 'route' }
  const s = valid(storeProjectId)
  if (s !== null) return { projectId: s, source: 'store' }
  return { projectId: null, source: 'none' }
}

/**
 * 让「路由 / store / 当前页面」三者保持一致：
 * - 路由带 id → 写回 store（刷新后仍能恢复）；
 * - 路由不带 id 但 store 有 → 跳到带 id 的规范路径；
 * - 都没有 → 返回 null，由页面渲染空态。
 */
export function useProjectScope(routeProjectId?: number) {
  const storeId = useProjectStore((s) => s.projectId)
  const setProject = useProjectStore((s) => s.setProject)
  const navigate = useNavigate()
  const { projectId, source } = resolveScope(routeProjectId, storeId)

  useEffect(() => {
    if (source === 'route' && projectId !== storeId) {
      setProject(projectId)
    }
  }, [source, projectId, storeId, setProject])

  useEffect(() => {
    if (source === 'store' && projectId) {
      navigate(`/projects/${projectId}/workspace`, { replace: true })
    }
  }, [source, projectId, navigate])

  return { projectId, source }
}

/**
 * 页面级「当前项目」读取（不导航）：
 * 与 useProjectScope 的区别——后者会把 store 里的项目同步到 /workspace 路由，
 * 而业务页面只需知道"现在选的是哪个项目"，不应改变用户所在页面。
 *
 * 返回 projectId 为 null 表示"未选择项目"，页面应渲染空态，**不得回退到第一个项目**。
 */
export function useCurrentProject() {
  const projectId = useProjectStore((s) => s.projectId)
  const setProject = useProjectStore((s) => s.setProject)
  return { projectId, setProject, ready: projectId !== null }
}
