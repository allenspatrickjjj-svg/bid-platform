// 统一项目上下文选择器（UNIFIED_PROJECT_PLATFORM_01）
//
// 职责边界：
// - 全平台唯一「当前项目」入口，读写 projectStore；
// - 切换后：更新 store → 若当前路由带 projectId 则替换该段并跳转，否则原地刷新页面数据；
// - 不做业务取数，只消费 `/api/projects/{id}/context` 的项目元信息。
import { useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from './api.js'
import { useProjectStore } from './store/projectStore'
import { useTenantStore } from './store/tenantStore'

/** 把路由里的项目 id 段替换为新值（兼容 /project/:id 与 /projects/:projectId）。 */
function replaceProjectInPath(pathname, newId) {
  return pathname.replace(/\/(projects?)\/(\d+)/, (_, seg, __) => `/${seg}/${newId}`)
}

export default function ProjectContextBar() {
  const navigate = useNavigate()
  const location = useLocation()
  const tenantId = useTenantStore((s) => s.currentTenantId)
  const projectId = useProjectStore((s) => s.projectId)
  const setProject = useProjectStore((s) => s.setProject)

  const [projects, setProjects] = useState([])
  const [error, setError] = useState('')

  // 租户变化 → 重新拉项目列表（跨租户项目不可复用）
  useEffect(() => {
    let alive = true
    setProjects([])
    setError('')
    api.getProjects()
      .then((rows) => { if (alive) setProjects(Array.isArray(rows) ? rows : []) })
      .catch((e) => { if (alive) setError(e instanceof Error ? e.message : '项目加载失败') })
    return () => { alive = false }
  }, [tenantId])

  // 服务端校验：当前 projectId 若不属本租户，context 返回 404 → 清空，避免带脏 id 请求
  useEffect(() => {
    if (!projectId) return
    let alive = true
    api.getProjectContext(projectId)
      .then((ctx) => {
        if (!alive) return
        useProjectStore.setState({ projectName: ctx?.project?.project_name ?? null })
      })
      .catch(() => { if (alive) useProjectStore.getState().clear() })
    return () => { alive = false }
  }, [projectId, tenantId])

  const current = useMemo(
    () => projects.find((p) => p.id === projectId) || null,
    [projects, projectId],
  )

  function onChange(e) {
    const id = Number(e.target.value) || null
    setProject(id)
    if (id && /\/(projects?)\/\d+/.test(location.pathname)) {
      navigate(replaceProjectInPath(location.pathname, id) + location.search, { replace: true })
    } else if (id && typeof window !== 'undefined') {
      // 该页未携带项目段：刷新以让页面用新 context 重新取数，杜绝旧项目数据残留
      window.dispatchEvent(new CustomEvent('bid:project-changed', { detail: { projectId: id } }))
    }
  }

  if (error) {
    return <span className="pctx-err" title={error}>项目不可用</span>
  }

  return (
    <label className="pctx">
      <span className="pctx-label">当前项目</span>
      <select
        className="pctx-select"
        value={projectId ?? ''}
        onChange={onChange}
        title={current ? `${current.name}（#${current.id}）` : '请选择当前项目'}
      >
        <option value="">未选择</option>
        {projects.map((p) => (
          <option key={p.id} value={p.id}>{p.name}</option>
        ))}
      </select>
    </label>
  )
}
