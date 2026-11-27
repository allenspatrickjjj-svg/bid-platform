import { useEffect, useState } from 'react'
import { api } from './api'
import { useTenantStore } from './store/tenantStore'

interface T { id: number; code: string; name: string }

/**
 * 租户切换器：登录后选择「当前在哪个租户下工作」。
 *
 * 刻意不用原生 <select>：页面里已有不少「第一个 select」式的既有选择器，
 * 顶部再放一个下拉会改变它们的命中目标。这里用按钮 + 菜单，DOM 上不引入 select。
 * 切换只改变请求上下文，不授予任何权限 —— 后端逐请求校验成员关系。
 */
export default function TenantSwitcher() {
  const current = useTenantStore((s) => s.currentTenantId)
  const setTenantId = useTenantStore((s) => s.setTenantId)
  const [tenants, setTenants] = useState<T[]>([])
  const [open, setOpen] = useState(false)

  useEffect(() => {
    void (async () => {
      try {
        const res = await api.myTenants()
        const list = res?.tenants ?? []
        setTenants(list)
        if (list.length > 0 && !list.some((t) => t.id === current)) {
          const first = list[0]
          // 当前租户不在授权列表才自动纠正，且每会话最多一次，避免刷新死循环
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
  const active = tenants.find((t) => t.id === current) ?? tenants[0]
  const switchable = tenants.length > 1

  return (
    <div className="tenant-switch" data-testid="tenant-switcher">
      <span className="tenant-switch-label">租户</span>
      <button className="tenant-switch-btn" data-testid="tenant-current"
              disabled={!switchable}
              onClick={() => setOpen((v) => !v)}>
        {active?.name} <span className="tenant-switch-id">#{active?.id}</span>
      </button>
      {open && switchable && (
        <div className="tenant-switch-menu" data-testid="tenant-menu">
          {tenants.map((t) => (
            <button key={t.id} data-testid={`tenant-option-${t.id}`}
                    className={t.id === current ? 'is-active' : ''}
                    onClick={() => {
                      setOpen(false)
                      if (t.id === current) return
                      setTenantId(t.id)
                      window.location.reload()
                    }}>
              {t.name} <span className="tenant-switch-id">#{t.id}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
