import { useEffect, useState } from 'react'
import { api } from './api'
import { useTenantStore } from './store/tenantStore'

interface T { id: number; code: string; name: string }

/**
 * 租户切换器：登录后选择「当前在哪个租户下工作」。
 *
 * 切换只改变请求上下文，不授予任何权限 —— 后端对每个请求重新校验成员关系。
 * 切换后整页重载，确保旧租户的项目/评分/报价缓存与选中对象全部丢弃。
 */
export default function TenantSwitcher() {
  const current = useTenantStore((s) => s.currentTenantId)
  const setTenantId = useTenantStore((s) => s.setTenantId)
  const [tenants, setTenants] = useState<T[]>([])

  useEffect(() => {
    void (async () => {
      try {
        const res = await api.myTenants()
        const list = res?.tenants ?? []
        setTenants(list)
        // 当前租户不在授权范围内（例如换了账号）→ 自动落到第一个可用租户
        if (list.length > 0 && !list.some((t) => t.id === current)) {
          const first = list[0]
          // 只有「当前租户不在授权列表」才自动纠正，且每个会话最多纠正一次，
          // 避免任何异常情况下出现刷新死循环。
          if (first && !sessionStorage.getItem('bid.tenantAutofix')) {
            sessionStorage.setItem('bid.tenantAutofix', '1')
            setTenantId(first.id)
            window.location.reload()
          }
        }
      } catch {
        setTenants([])
      }
    })()
  }, [current, setTenantId])

  if (tenants.length === 0) return null
  const active = tenants.find((t) => t.id === current)

  return (
    <label className="tenant-switch" data-testid="tenant-switcher"
           title="切换后页面会重新加载">
      <span className="tenant-switch-label">租户</span>
      <select data-testid="tenant-select" value={current}
              onChange={(e) => {
                const id = Number(e.target.value)
                if (!Number.isFinite(id) || id === current) return
                setTenantId(id)
                window.location.reload()
              }}>
        {tenants.map((t) => (
          <option key={t.id} value={t.id}>{t.name}</option>
        ))}
      </select>
      {active && <span className="tenant-switch-id" data-testid="tenant-current">#{active.id}</span>}
    </label>
  )
}
