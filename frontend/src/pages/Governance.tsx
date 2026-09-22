import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, notify, StatGrid, EmptyBlock, LoadingBlock,
} from '../components'
import { api, type UnknownRecord } from '../api'
import { useAuthStore } from '../store/authStore'
import { useTenantStore } from '../store/tenantStore'

// =====================================================================
// 治理中心（Governance）
// 两块严格隔离的区域：
//   1) 系统治理（System Administration）：引导开放时显示一次性引导；
//      已获平台治理身份时显示孤儿租户治理。引导关闭不能隐藏后者。
//      ⚠️ 系统引导按钮绝不出现在普通「用户管理」页，仅在此独立页面。
//   2) 租户治理（Tenant Administration）：租户成员 / 身份 / 角色 / 权限管理，
//      由租户治理主体经 RBAC 授权后操作；平台治理主体不直接拥有租户业务权。
// =====================================================================

export default function Governance() {
  const user = useAuthStore((s) => s.user)
  const tenantId = useTenantStore((s) => s.currentTenantId)
  const [status, setStatus] = useState<{ bootstrap_available: boolean; is_platform_admin: boolean } | null>(null)
  const [statusErr, setStatusErr] = useState('')

  const loadStatus = useCallback(() => {
    setStatusErr('')
    api.systemStatus()
      .then((s) => setStatus(s as unknown as { bootstrap_available: boolean; is_platform_admin: boolean }))
      .catch((e) => setStatusErr((e as Error).message))
  }, [])

  useEffect(() => { loadStatus() }, [loadStatus])

  if (statusErr) {
    return (
      <>
        <PageTitle title="🛡️ 治理中心" sub="系统治理与租户治理的严格隔离入口" />
        <Panel title="加载失败"><EmptyBlock compact>⚠️ {statusErr}</EmptyBlock>
          <button className="btn ghost gov-mt8" onClick={loadStatus}>重试</button>
        </Panel>
      </>
    )
  }
  if (!status) return <LoadingBlock />

  return (
    <>
      <PageTitle
        title="🛡️ 治理中心"
        sub="系统治理（一次性引导 / 孤儿租户治理）与租户治理（成员 / 身份 / 角色 / 权限）严格隔离；平台治理主体不直接拥有租户业务权"
        extra={<button className="btn ghost" onClick={loadStatus}>刷新状态</button>}
      />

      <StatGrid cols={3}>
        <StatCard label="平台治理主体" value={status.is_platform_admin ? '已就位' : '空缺'}
          icon="🛡️" bg="var(--ic-blue)" tone={status.is_platform_admin ? 'down' : 'up'} />
        <StatCard label="系统引导通道" value={status.bootstrap_available ? '开放' : '已关闭'}
          icon="🔓" bg="var(--ic-amber)" tone={status.bootstrap_available ? 'up' : 'down'} />
        <StatCard label="当前操作者" value={user?.name || user?.username || '—'}
          icon="👤" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      {(status.bootstrap_available || status.is_platform_admin) && (
        <SystemAdministration
          bootstrapAvailable={status.bootstrap_available}
          isPlatformAdmin={status.is_platform_admin}
          onChanged={loadStatus}
        />
      )}

      <TenantAdministration tenantId={tenantId} onChanged={loadStatus} />
    </>
  )
}

// ----------------------------------------------------------------- 系统治理
function SystemAdministration({ bootstrapAvailable, isPlatformAdmin, onChanged }: {
  bootstrapAvailable: boolean
  isPlatformAdmin: boolean
  onChanged: () => void
}) {
  const [tab, setTab] = useState<'bootstrap' | 'orphan'>('bootstrap')
  return (
    <Panel title="⚙️ 系统治理（System Administration）">
      <div className="gov-caption">系统引导仅开放一次；孤儿租户治理仅由已认证的平台治理主体显式执行，不授予隐式租户业务权限</div>
      <div className="gov-tabs">
        {bootstrapAvailable && <button className={`btn ${tab === 'bootstrap' ? 'primary' : 'ghost'}`}
          onClick={() => setTab('bootstrap')}>一次性系统引导</button>}
        <button className={`btn ${tab === 'orphan' || !bootstrapAvailable ? 'primary' : 'ghost'}`}
          onClick={() => setTab('orphan')}
          disabled={!isPlatformAdmin}>孤儿租户治理 {!isPlatformAdmin && '（需平台治理主体）'}</button>
      </div>
      {bootstrapAvailable && tab === 'bootstrap'
        ? <SystemBootstrap onBootstrapped={onChanged} />
        : <OrphanGovernance onChanged={onChanged} />}
    </Panel>
  )
}

function SystemBootstrap({ onBootstrapped }: { onBootstrapped: () => void }) {
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const run = async () => {
    if (!token.trim()) { setErr('请输入部署层引导令牌（BID_SYSTEM_BOOTSTRAP_TOKEN）'); return }
    if (!confirm('确认执行一次性系统引导？该操作将创建首位平台治理主体，且通道此后永久关闭。')) return
    setBusy(true); setErr('')
    try {
      await api.bootstrapSystem(token.trim())
      notify('系统引导成功：首位平台治理主体已创建', 'ok')
      setToken('')
      onBootstrapped()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <div className="gov-pad">
      <EmptyBlock compact>
        系统引导用于在没有平台治理主体时，由部署层凭据 + 显式操作者动作建立第一位系统治理主体。
        凭据由部署环境注入，绝不入库 / 不写入日志 / 不进入审计明文。
      </EmptyBlock>
      <label className="gov-field">部署层引导令牌
        <input className="inp" type="password" value={token}
          placeholder="BID_SYSTEM_BOOTSTRAP_TOKEN" onChange={(e) => setToken(e.target.value)} />
      </label>
      {err && <div className="gov-err">⚠️ {err}</div>}
      <button className="btn primary" disabled={busy} onClick={run}>
        {busy ? '引导中…' : '执行一次性系统引导'}
      </button>
    </div>
  )
}

function OrphanGovernance({ onChanged }: { onChanged: () => void }) {
  const [orphans, setOrphans] = useState<UnknownRecord[]>([])
  const [users, setUsers] = useState<UnknownRecord[]>([])
  const [loaded, setLoaded] = useState(false)
  const [selTenant, setSelTenant] = useState('')
  const [selUser, setSelUser] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    setErr(''); setBusy(true)
    try {
      const [o, u] = await Promise.all([api.listOrphanTenants(), api.listSystemUsers()])
      setOrphans(o as UnknownRecord[])
      setUsers(u as UnknownRecord[])
      setLoaded(true)
    } catch (e) { setErr((e as Error).message); notify((e as Error).message, 'err') }
    finally { setBusy(false) }
  }, [])

  useEffect(() => { load() }, [load])

  const run = async () => {
    if (!selTenant || !selUser) { setErr('请选择孤儿租户与目标用户'); return }
    if (!reason.trim()) { setErr('请填写指派理由'); return }
    if (!confirm('确认将所选用户指派为该孤儿租户的首位治理主体？')) return
    setBusy(true); setErr('')
    try {
      await api.bootstrapOrphanTenant(Number(selTenant), Number(selUser), reason.trim())
      notify('孤儿租户治理主体已指派', 'ok')
      setSelTenant(''); setSelUser(''); setReason('')
      onChanged()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <div className="gov-pad">
      <EmptyBlock compact>
        孤儿租户 = 不存在任何治理主体的租户。仅平台治理主体可指派其首位治理主体；
        该操作不会把平台治理主体自动加入租户业务成员。
      </EmptyBlock>
      {!loaded && <button className="btn ghost" disabled={busy} onClick={load}>加载孤儿租户与用户</button>}
      {loaded && (
        <>
          <div className="gov-row">
            <label className="gov-field">孤儿租户
              <select className="inp" value={selTenant} onChange={(e) => setSelTenant(e.target.value)}>
                <option value="">（请选择）</option>
                {orphans.map((t) => (
                  <option key={t.id as number} value={t.id as number}>
                    #{t.id as number} {String(t.name)}（{String(t.code)}）
                  </option>
                ))}
              </select>
            </label>
            <label className="gov-field">目标用户
              <select className="inp" value={selUser} onChange={(e) => setSelUser(e.target.value)}>
                <option value="">（请选择）</option>
                {users.map((u) => (
                  <option key={u.id as number} value={u.id as number}>
                    #{u.id as number} {String(u.name)}（{String(u.username)}）
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="gov-field">指派理由
            <textarea className="inp" rows={2} value={reason}
              placeholder="例如：客户 A 首次入驻，需独立治理主体" onChange={(e) => setReason(e.target.value)} />
          </label>
          {err && <div className="gov-err">⚠️ {err}</div>}
          <button className="btn primary" disabled={busy} onClick={run}>
            {busy ? '指派中…' : '指派租户治理主体'}
          </button>
        </>
      )}
    </div>
  )
}

// ----------------------------------------------------------------- 租户治理
function TenantAdministration({ tenantId, onChanged }: {
  tenantId: number
  onChanged: () => void
}) {
  const [tab, setTab] = useState<'members' | 'roles' | 'perms'>('members')
  const [accessErr, setAccessErr] = useState('')
  const [ok, setOk] = useState(false)

  useEffect(() => {
    setAccessErr(''); setOk(false)
    api.listGovernanceMembers(tenantId)
      .then(() => setOk(true))
      .catch((e) => setAccessErr((e as Error).message))
  }, [tenantId, tab, onChanged])

  return (
    <Panel title="🏢 租户治理（Tenant Administration）">
      <div className="gov-caption">成员 / 身份 / 角色 / 权限管理；必须由租户治理主体经 RBAC 授权，平台治理主体不直接越权</div>
      {accessErr && (
        <EmptyBlock compact>⚠️ 您当前不是租户 {tenantId} 的治理主体或成员，无法访问租户治理（{accessErr}）</EmptyBlock>
      )}
      {ok && (
        <>
          <div className="gov-tabs">
            <button className={`btn ${tab === 'members' ? 'primary' : 'ghost'}`} onClick={() => setTab('members')}>成员管理</button>
            <button className={`btn ${tab === 'roles' ? 'primary' : 'ghost'}`} onClick={() => setTab('roles')}>角色与权限</button>
            <button className={`btn ${tab === 'perms' ? 'primary' : 'ghost'}`} onClick={() => setTab('perms')}>有效权限</button>
          </div>
          {tab === 'members' && <MemberManagement tenantId={tenantId} onChanged={onChanged} />}
          {tab === 'roles' && <RoleManagement tenantId={tenantId} onChanged={onChanged} />}
          {tab === 'perms' && <PermissionView tenantId={tenantId} />}
        </>
      )}
    </Panel>
  )
}

function MemberManagement({ tenantId, onChanged }: { tenantId: number; onChanged: () => void }) {
  const [members, setMembers] = useState<UnknownRecord[]>([])
  const [eligible, setEligible] = useState<UnknownRecord[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [selUser, setSelUser] = useState('')
  const [actorPwd, setActorPwd] = useState('')
  const [initPwd, setInitPwd] = useState('')

  const load = useCallback(async () => {
    setErr('')
    try {
      const [m, e] = await Promise.all([
        api.listGovernanceMembers(tenantId),
        api.listEligibleUsers(tenantId),
      ])
      setMembers(m as UnknownRecord[])
      setEligible(e as UnknownRecord[])
    } catch (e) { setErr((e as Error).message) }
  }, [tenantId])

  useEffect(() => { load() }, [load, onChanged])

  const add = async () => {
    if (!selUser) { setErr('请选择要加入的用户'); return }
    setBusy(true); setErr('')
    try {
      if (initPwd.trim()) {
        await api.provisionGovernancePrincipal(tenantId, Number(selUser), actorPwd, initPwd.trim())
      } else {
        await api.addGovernanceMember(tenantId, Number(selUser), actorPwd)
      }
      notify('已加入租户成员', 'ok')
      setSelUser(''); setActorPwd(''); setInitPwd('')
      load(); onChanged()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  const remove = async (userId: number) => {
    if (!confirm(`确认将用户 #${userId} 移出租户 ${tenantId}？`)) return
    setBusy(true); setErr('')
    try {
      await api.removeGovernanceMember(tenantId, userId, actorPwd, '治理中心移除成员')
      notify('已移出成员', 'ok')
      load(); onChanged()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <div className="gov-pad">
      <table>
        <thead><tr><th>用户</th><th>租户身份 ID</th><th>治理主体</th><th>操作</th></tr></thead>
        <tbody>
          {members.map((m) => (
            <tr key={m.user_id as number}>
              <td>{String(m.username)}</td>
              <td><code>{m.tenant_user_id as number ?? '—'}</code></td>
              <td>{m.governor ? <Tag tone="blue">治理主体</Tag> : <Tag tone="gray">成员</Tag>}</td>
              <td>
                <button className="btn ghost" disabled={busy}
                  onClick={() => remove(m.user_id as number)}>移出</button>
              </td>
            </tr>
          ))}
          {members.length === 0 && (
            <tr><td colSpan={4}><EmptyBlock compact>暂无成员</EmptyBlock></td></tr>
          )}
        </tbody>
      </table>

      <div className="gov-divider" />
      <div className="gov-row">
        <label className="gov-field">加入现有用户
          <select className="inp" value={selUser} onChange={(e) => setSelUser(e.target.value)}>
            <option value="">（请选择）</option>
            {eligible.map((u) => (
              <option key={u.id as number} value={u.id as number}>
                #{u.id as number} {String(u.name)}（{String(u.username)}）
              </option>
            ))}
          </select>
        </label>
        <label className="gov-field">操作者口令
          <input className="inp" type="password" value={actorPwd}
            placeholder="当前账号口令（显式授权）" onChange={(e) => setActorPwd(e.target.value)} />
        </label>
        <label className="gov-field">初始口令（可选·新建身份）
          <input className="inp" type="password" value={initPwd}
            placeholder="留空=仅加入；填写=同时开通租户身份" onChange={(e) => setInitPwd(e.target.value)} />
        </label>
      </div>
      {err && <div className="gov-err">⚠️ {err}</div>}
      <button className="btn primary" disabled={busy || !selUser} onClick={add}>
        {busy ? '处理中…' : '加入 / 开通租户身份'}
      </button>
    </div>
  )
}

function RoleManagement({ tenantId, onChanged }: { tenantId: number; onChanged: () => void }) {
  const [roles, setRoles] = useState<UnknownRecord[]>([])
  const [members, setMembers] = useState<UnknownRecord[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // 创建角色
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [actorPwd, setActorPwd] = useState('')
  // 授权权限
  const [permRole, setPermRole] = useState('')
  const [permCode, setPermCode] = useState('')
  // 授权角色
  const [grantTuid, setGrantTuid] = useState('')
  const [grantRole, setGrantRole] = useState('')

  const load = useCallback(async () => {
    setErr('')
    try {
      const [r, m] = await Promise.all([
        api.listGovernanceRoles(tenantId),
        api.listGovernanceMembers(tenantId),
      ])
      setRoles(r as UnknownRecord[])
      setMembers(m as UnknownRecord[])
    } catch (e) { setErr((e as Error).message) }
  }, [tenantId])

  useEffect(() => { load() }, [load, onChanged])

  const createRole = async () => {
    if (!code.trim() || !name.trim()) { setErr('角色编码与名称必填'); return }
    setBusy(true); setErr('')
    try {
      await api.createGovernanceRole(tenantId, code.trim(), name.trim(), actorPwd)
      notify('角色已创建', 'ok')
      setCode(''); setName(''); setActorPwd('')
      load(); onChanged()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  const grantPerm = async () => {
    if (!permRole || !permCode.trim()) { setErr('请选择角色并填写权限码'); return }
    setBusy(true); setErr('')
    try {
      await api.grantGovernancePermission(tenantId, Number(permRole), permCode.trim(), actorPwd)
      notify('权限已授予角色', 'ok')
      setPermCode('')
      load()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  const submitGrantRole = async () => {
    if (!grantTuid || !grantRole) { setErr('请选择身份与目标角色'); return }
    setBusy(true); setErr('')
    try {
      await api.grantGovernanceRole(tenantId, Number(grantTuid), Number(grantRole), actorPwd)
      notify('角色已授予身份', 'ok')
      setGrantTuid(''); setGrantRole('')
      load(); onChanged()
    } catch (e) { notify((e as Error).message, 'err'); setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <div className="gov-pad">
      <table>
        <thead><tr><th>角色编码</th><th>名称</th></tr></thead>
        <tbody>
          {roles.map((r) => (
            <tr key={r.id as number}>
              <td><code>{String(r.code)}</code></td>
              <td>{String(r.name)}</td>
            </tr>
          ))}
          {roles.length === 0 && (
            <tr><td colSpan={2}><EmptyBlock compact>暂无租户角色</EmptyBlock></td></tr>
          )}
        </tbody>
      </table>

      <div className="gov-divider" />
      <div className="gov-grid3">
        <div className="gov-card">
          <div className="gov-card-title">新建角色</div>
          <label className="gov-field">编码
            <input className="inp" value={code} placeholder="如 reviewer" onChange={(e) => setCode(e.target.value)} />
          </label>
          <label className="gov-field">名称
            <input className="inp" value={name} placeholder="如 评审员" onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="gov-field">操作者口令
            <input className="inp" type="password" value={actorPwd} onChange={(e) => setActorPwd(e.target.value)} />
          </label>
          <button className="btn primary" disabled={busy} onClick={createRole}>创建角色</button>
        </div>

        <div className="gov-card">
          <div className="gov-card-title">授予权限 → 角色</div>
          <label className="gov-field">角色
            <select className="inp" value={permRole} onChange={(e) => setPermRole(e.target.value)}>
              <option value="">（请选择）</option>
              {roles.map((r) => <option key={r.id as number} value={r.id as number}>{String(r.name)}</option>)}
            </select>
          </label>
          <label className="gov-field">权限码
            <input className="inp" value={permCode} placeholder="如 review.accept" onChange={(e) => setPermCode(e.target.value)} />
          </label>
          <button className="btn primary" disabled={busy || !permRole} onClick={grantPerm}>授予权限</button>
        </div>

        <div className="gov-card">
          <div className="gov-card-title">授予角色 → 身份</div>
          <label className="gov-field">租户身份
            <select className="inp" value={grantTuid} onChange={(e) => setGrantTuid(e.target.value)}>
              <option value="">（请选择）</option>
              {members.map((m) => (
                <option key={m.user_id as number} value={m.tenant_user_id as number}>
                  {String(m.username)} (#{m.tenant_user_id as number})
                </option>
              ))}
            </select>
          </label>
          <label className="gov-field">目标角色
            <select className="inp" value={grantRole} onChange={(e) => setGrantRole(e.target.value)}>
              <option value="">（请选择）</option>
              {roles.map((r) => <option key={r.id as number} value={r.id as number}>{String(r.name)}</option>)}
            </select>
          </label>
          <button className="btn primary" disabled={busy || !grantTuid || !grantRole} onClick={submitGrantRole}>授予角色</button>
        </div>
      </div>
      {err && <div className="gov-err">⚠️ {err}</div>}
    </div>
  )
}

function PermissionView({ tenantId }: { tenantId: number }) {
  const [members, setMembers] = useState<UnknownRecord[]>([])
  const [selTuid, setSelTuid] = useState('')
  const [perms, setPerms] = useState<string[]>([])
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    setErr('')
    try { setMembers((await api.listGovernanceMembers(tenantId)) as UnknownRecord[]) }
    catch (e) { setErr((e as Error).message) }
  }, [tenantId])
  useEffect(() => { load() }, [load])

  const view = async (tuid: number) => {
    setSelTuid(String(tuid)); setErr('')
    try { setPerms((await api.governanceEffectivePermissions(tenantId, tuid)).permissions as string[]) }
    catch (e) { setErr((e as Error).message); setPerms([]) }
  }

  return (
    <div className="gov-pad">
      <label className="gov-field">选择租户身份查看有效权限
        <select className="inp" value={selTuid} onChange={(e) => view(Number(e.target.value))}>
          <option value="">（请选择）</option>
          {members.map((m) => (
            <option key={m.user_id as number} value={m.tenant_user_id as number}>
              {String(m.username)} (#{m.tenant_user_id as number})
            </option>
          ))}
        </select>
      </label>
      {err && <div className="gov-err">⚠️ {err}</div>}
      {selTuid && (
        <div className="gov-pad">
          {perms.length === 0
            ? <EmptyBlock compact>该身份当前无任何有效权限</EmptyBlock>
            : perms.map((p) => <Tag key={p} tone="green">{p}</Tag>)}
        </div>
      )}
    </div>
  )
}
