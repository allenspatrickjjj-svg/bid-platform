import { useState, useEffect, useCallback } from 'react'
import { EmptyBlock } from '../components'
import { api, type UnknownRecord } from '../api'

// 页内视图模型：不扩张共享契约 AuthUser（仅含 id/name/username/role/title，无 created_at）
interface UserRow {
  id: number
  username: string
  name: string
  role: string
  title?: string
  created_at?: string
}

interface UserForm {
  username: string
  name: string
  role: string
  title: string
  password: string
}

interface UserModalProps {
  user?: UserRow | null
  onClose: () => void
  onSaved: () => void
}

function UserModal({ user, onClose, onSaved }: UserModalProps) {
  const isNew = !user
  const [form, setForm] = useState<UserForm>({ username: '', name: '', role: 'member', title: '', password: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (user) setForm({ username: user.username, name: user.name, role: user.role, title: user.title || '', password: '' })
  }, [user])

  const save = async () => {
    setLoading(true); setError('')
    try {
      if (isNew) {
        if (!form.username.trim()) { setError('用户名不能为空'); setLoading(false); return }
        if (!form.password.trim()) { setError('密码不能为空'); setLoading(false); return }
        await api.createUser({ username: form.username.trim(), name: form.name.trim(), role: form.role, title: form.title.trim(), password: form.password })
      } else if (user) {
        const data: UnknownRecord = { name: form.name.trim(), role: form.role, title: form.title.trim() }
        if (form.password.trim()) data.password = form.password
        await api.updateUser(user.id, data)
      }
      onSaved()
      onClose()
    } catch (e) {
      setError((e as Error).message || '操作失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="mask" onClick={onClose}>
      <div className="modal us-modal-w420"  onClick={(e) => e.stopPropagation()}>
        <div className="modal-h">
          <div className="t">{isNew ? '新建用户' : '编辑用户'}</div>
          <button className="x" onClick={onClose}>✕</button>
        </div>
        <div className="modal-b">
          {error && <div className="login-err us-err-mb" >{error}</div>}
          <div className="form-grid">
            {isNew && (
              <div className="field full">
                <label className="f-label">用户名 <i className="req">*</i></label>
                <input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} placeholder="登录用" />
              </div>
            )}
            <div className={`field ${isNew ? 'half' : 'full'}`}>
              <label className="f-label">显示名 <i className="req">*</i></label>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="姓名" />
            </div>
            {isNew && (
              <div className="field half">
                <label className="f-label">密码 <i className="req">*</i></label>
                <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="至少 6 位" />
              </div>
            )}
            <div className="field half">
              <label className="f-label">角色</label>
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="admin">admin（管理员）</option>
                <option value="manager">manager（经理）</option>
                <option value="member">member（成员）</option>
              </select>
            </div>
            <div className="field half">
              <label className="f-label">岗位</label>
              <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="如：投标项目经理" />
            </div>
            {!isNew && (
              <div className="field full">
                <label className="f-label">重置密码（留空不修改）</label>
                <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="新密码" />
              </div>
            )}
          </div>
        </div>
        <div className="modal-f">
          <button className="btn ghost" onClick={onClose}>取消</button>
          <button className="btn" onClick={save} disabled={loading}>{loading ? '保存中…' : '保存'}</button>
        </div>
      </div>
    </div>
  )
}

interface ConfirmDialogProps {
  message: string
  onConfirm: () => void
  onCancel: () => void
}

function ConfirmDialog({ message, onConfirm, onCancel }: ConfirmDialogProps) {
  return (
    <div className="mask" onClick={onCancel}>
      <div className="modal us-modal-w360"  onClick={(e) => e.stopPropagation()}>
        <div className="modal-b us-confirm-b" >
          <div className="us-confirm-txt">{message}</div>
          <div className="us-btn-row">
            <button className="btn ghost" onClick={onCancel}>取消</button>
            <button className="btn us-btn-danger"  onClick={onConfirm}>确认删除</button>
          </div>
        </div>
      </div>
    </div>
  )
}

// ---- 身份桥绑定管理（管理员）----
interface BindingRow {
  user_id: number
  username: string
  name: string
  role: string
  tenant_user_id: number | null
  tenant_user_username: string | null
  bound_at: string | null
  bound_by: number | null
}

interface TenantUserRow {
  id: number
  username: string
  name: string
  title?: string
  status?: string
}

interface BindingEvent {
  id: number
  user_id: number
  tenant_user_id: number
  action: string
  actor_user_id: number
  reason: string | null
  created_at: string
}

export default function Users() {
  const [users, setUsers] = useState<UserRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [showNew, setShowNew] = useState(false)
  const [editing, setEditing] = useState<UserRow | null>(null)
  const [deleting, setDeleting] = useState<UserRow | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const list = await api.getUsers() as unknown as UserRow[]
      setUsers(list)
      setError('')
    } catch (e) {
      setError((e as Error).message || '加载失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const handleDelete = async () => {
    try {
      if (!deleting) return
      await api.deleteUser(deleting.id)
      setDeleting(null)
      load()
    } catch (e) {
      alert((e as Error).message || '删除失败')
    }
  }

  // ===== 身份桥绑定状态 =====
  const [bindings, setBindings] = useState<BindingRow[]>([])
  const [tenantUsers, setTenantUsers] = useState<TenantUserRow[]>([])
  const [loadingBind, setLoadingBind] = useState(true)
  const [bindErr, setBindErr] = useState('')

  const [bindTarget, setBindTarget] = useState<BindingRow | null>(null)
  const [bindForm, setBindForm] = useState<{ tenant_user_id: string; actor_password: string; reason: string }>({ tenant_user_id: '', actor_password: '', reason: '' })
  const [bindLoading, setBindLoading] = useState(false)
  const [bindMsg, setBindMsg] = useState('')

  const [revokeTarget, setRevokeTarget] = useState<BindingRow | null>(null)
  const [revokeForm, setRevokeForm] = useState<{ actor_password: string; reason: string }>({ actor_password: '', reason: '' })
  const [revokeLoading, setRevokeLoading] = useState(false)
  const [revokeMsg, setRevokeMsg] = useState('')

  const [auditTarget, setAuditTarget] = useState<BindingRow | null>(null)
  const [auditEvents, setAuditEvents] = useState<BindingEvent[]>([])
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditErr, setAuditErr] = useState('')

  const reloadBindings = useCallback(async () => {
    setLoadingBind(true)
    setBindErr('')
    try {
      const [bs, tus] = await Promise.all([
        api.listIdentityBindings() as Promise<UnknownRecord>,
        api.listTenantUsers() as Promise<UnknownRecord[]>,
      ])
      setBindings((bs.bindings as unknown as BindingRow[]) || [])
      setTenantUsers((tus as unknown as TenantUserRow[]) || [])
    } catch (e) {
      setBindErr((e as Error).message || '加载失败')
    } finally {
      setLoadingBind(false)
    }
  }, [])

  useEffect(() => { reloadBindings() }, [reloadBindings])

  const openBind = (b: BindingRow) => {
    setBindTarget(b)
    setBindForm({ tenant_user_id: tenantUsers[0]?.id?.toString() || '', actor_password: '', reason: '' })
    setBindMsg('')
  }

  const doBind = async () => {
    if (!bindTarget) return
    setBindLoading(true); setBindMsg('')
    try {
      await api.bindIdentity({
        user_id: bindTarget.user_id,
        tenant_user_id: Number(bindForm.tenant_user_id),
        actor_password: bindForm.actor_password,
        reason: bindForm.reason || undefined,
      })
      setBindTarget(null)
      reloadBindings()
    } catch (e) {
      setBindMsg((e as Error).message || '绑定失败')
    } finally {
      setBindLoading(false)
    }
  }

  const openRevoke = (b: BindingRow) => {
    setRevokeTarget(b)
    setRevokeForm({ actor_password: '', reason: '' })
    setRevokeMsg('')
  }

  const doRevoke = async () => {
    if (!revokeTarget) return
    setRevokeLoading(true); setRevokeMsg('')
    try {
      await api.revokeIdentity({
        user_id: revokeTarget.user_id,
        actor_password: revokeForm.actor_password,
        reason: revokeForm.reason || undefined,
      })
      setRevokeTarget(null)
      reloadBindings()
    } catch (e) {
      setRevokeMsg((e as Error).message || '撤销失败')
    } finally {
      setRevokeLoading(false)
    }
  }

  const openAudit = async (b: BindingRow) => {
    setAuditTarget(b)
    setAuditLoading(true); setAuditErr(''); setAuditEvents([])
    try {
      const r = await api.getIdentityBindingEvents(b.user_id) as UnknownRecord
      setAuditEvents((r.events as BindingEvent[]) || [])
    } catch (e) {
      setAuditErr((e as Error).message || '加载失败')
    } finally {
      setAuditLoading(false)
    }
  }

  return (
    <>
      <div className="panel us-panel-flush" >
        <div className="panel-h">
          <div className="t">用户管理</div>
          <div className="more" onClick={() => setShowNew(true)}>+ 新建用户</div>
        </div>
        {loading ? (
          <EmptyBlock><div className="spin dark" /></EmptyBlock>
        ) : error ? (
          <div className="us-red"><EmptyBlock>{error}</EmptyBlock></div>
        ) : users.length === 0 ? (
          <EmptyBlock>暂无用户数据</EmptyBlock>
        ) : (
          <table>
            <thead>
              <tr>
                <th>用户名</th>
                <th>显示名</th>
                <th>角色</th>
                <th>岗位</th>
                <th>创建时间</th>
                <th className="us-w120">操作</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="hover-row">
                  <td><code>{u.username}</code></td>
                  <td>{u.name}</td>
                  <td><span className={`tag ${u.role === 'admin' ? 'purple' : u.role === 'manager' ? 'blue' : 'gray'}`}>{u.role}</span></td>
                  <td>{u.title || '—'}</td>
                  <td className="us-meta">{u.created_at || '—'}</td>
                  <td>
                    <div className="row-ops">
                      <span className="op" onClick={() => setEditing(u)}>编辑</span>
                      <span className="op danger" onClick={() => setDeleting(u)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {showNew && <UserModal onClose={() => setShowNew(false)} onSaved={load} />}
        {editing && <UserModal user={editing} onClose={() => setEditing(null)} onSaved={load} />}
        {deleting && (
          <ConfirmDialog
            message={`确定删除用户「${deleting.name}（${deleting.username}）？」`}
            onConfirm={handleDelete}
            onCancel={() => setDeleting(null)} />
        )}
      </div>

      <div className="panel us-panel-flush">
        <div className="panel-h">
          <div className="t">身份桥绑定管理</div>
          <div className="more" onClick={reloadBindings}>刷新</div>
        </div>
        <div className="us-meta us-binding-hint">
          将 legacy 账号绑定到租户身份（TenantUser）：绑定后该账号在 /assistant 等 Agent 链路中方可解析主体并调用工具。
          绑定本身不授予角色，仅建立身份对应关系；撤销后立即 fail closed（不可达）。签发需管理员口令重新认证，且禁止自我签发。
        </div>
        {loadingBind ? (
          <EmptyBlock><div className="spin dark" /></EmptyBlock>
        ) : bindErr ? (
          <div className="us-red"><EmptyBlock>{bindErr}</EmptyBlock></div>
        ) : bindings.length === 0 ? (
          <EmptyBlock>暂无成员关系</EmptyBlock>
        ) : (
          <table>
            <thead>
              <tr>
                <th>账号</th>
                <th>显示名</th>
                <th>角色</th>
                <th>绑定状态</th>
                <th className="us-w120">操作</th>
              </tr>
            </thead>
            <tbody>
              {bindings.map((b) => (
                <tr key={b.user_id} className="hover-row">
                  <td><code>{b.username}</code></td>
                  <td>{b.name}</td>
                  <td><span className={`tag ${b.role === 'admin' ? 'purple' : b.role === 'manager' ? 'blue' : 'gray'}`}>{b.role}</span></td>
                  <td>
                    {b.tenant_user_id != null ? (
                      <span className="tag blue">已绑定 · TU#{b.tenant_user_id}{b.tenant_user_username ? `（${b.tenant_user_username}）` : ''}</span>
                    ) : (
                      <span className="tag gray">未绑定</span>
                    )}
                  </td>
                  <td>
                    <div className="row-ops">
                      {b.tenant_user_id != null ? (
                        <span className="op danger" onClick={() => openRevoke(b)}>解绑</span>
                      ) : (
                        <span className="op" onClick={() => openBind(b)}>绑定</span>
                      )}
                      <span className="op" onClick={() => openAudit(b)}>审计</span>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {bindTarget && (
        <div className="mask" onClick={() => setBindTarget(null)}>
          <div className="modal us-modal-w420" onClick={(e) => e.stopPropagation()}>
            <div className="modal-h">
              <div className="t">绑定身份 · {bindTarget.username}</div>
              <button className="x" onClick={() => setBindTarget(null)}>✕</button>
            </div>
            <div className="modal-b">
              {bindMsg && <div className="login-err us-err-mb">{bindMsg}</div>}
              {tenantUsers.length === 0 ? (
                <div className="us-meta">当前租户暂无可用 TenantUser，请先在组织管理中创建。</div>
              ) : (
                <div className="form-grid">
                  <div className="field full">
                    <label className="f-label">租户身份（TenantUser） <i className="req">*</i></label>
                    <select value={bindForm.tenant_user_id} onChange={(e) => setBindForm({ ...bindForm, tenant_user_id: e.target.value })}>
                      {tenantUsers.map((t) => (
                        <option key={t.id} value={t.id}>TU#{t.id} · {t.username}{t.name ? ` · ${t.name}` : ''}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field full">
                    <label className="f-label">操作者口令（重新认证） <i className="req">*</i></label>
                    <input type="password" value={bindForm.actor_password} onChange={(e) => setBindForm({ ...bindForm, actor_password: e.target.value })} placeholder="当前管理员口令" />
                  </div>
                  <div className="field full">
                    <label className="f-label">备注</label>
                    <input value={bindForm.reason} onChange={(e) => setBindForm({ ...bindForm, reason: e.target.value })} placeholder="如：委派 Agent 操作权限" />
                  </div>
                </div>
              )}
            </div>
            <div className="modal-f">
              <button className="btn ghost" onClick={() => setBindTarget(null)}>取消</button>
              <button className="btn" disabled={bindLoading || tenantUsers.length === 0} onClick={doBind}>{bindLoading ? '签发中…' : '签发绑定'}</button>
            </div>
          </div>
        </div>
      )}

      {revokeTarget && (
        <div className="mask" onClick={() => setRevokeTarget(null)}>
          <div className="modal us-modal-w420" onClick={(e) => e.stopPropagation()}>
            <div className="modal-h">
              <div className="t">撤销绑定 · {revokeTarget.username}</div>
              <button className="x" onClick={() => setRevokeTarget(null)}>✕</button>
            </div>
            <div className="modal-b">
              {revokeMsg && <div className="login-err us-err-mb">{revokeMsg}</div>}
              <div className="us-meta">撤销后该账号在 Agent 链路中立即 fail closed（不可达），历史事件保留不可删。</div>
              <div className="form-grid">
                <div className="field full">
                  <label className="f-label">操作者口令（重新认证） <i className="req">*</i></label>
                  <input type="password" value={revokeForm.actor_password} onChange={(e) => setRevokeForm({ ...revokeForm, actor_password: e.target.value })} placeholder="当前管理员口令" />
                </div>
                <div className="field full">
                  <label className="f-label">备注</label>
                  <input value={revokeForm.reason} onChange={(e) => setRevokeForm({ ...revokeForm, reason: e.target.value })} placeholder="如：权限回收" />
                </div>
              </div>
            </div>
            <div className="modal-f">
              <button className="btn ghost" onClick={() => setRevokeTarget(null)}>取消</button>
              <button className="btn us-btn-danger" disabled={revokeLoading} onClick={doRevoke}>{revokeLoading ? '撤销中…' : '撤销绑定'}</button>
            </div>
          </div>
        </div>
      )}

      {auditTarget && (
        <div className="mask" onClick={() => setAuditTarget(null)}>
          <div className="modal us-modal-w420" onClick={(e) => e.stopPropagation()}>
            <div className="modal-h">
              <div className="t">绑定审计 · {auditTarget.username}</div>
              <button className="x" onClick={() => setAuditTarget(null)}>✕</button>
            </div>
            <div className="modal-b">
              {auditLoading ? (
                <EmptyBlock><div className="spin dark" /></EmptyBlock>
              ) : auditErr ? (
                <div className="us-red"><EmptyBlock>{auditErr}</EmptyBlock></div>
              ) : auditEvents.length === 0 ? (
                <EmptyBlock>暂无审计事件</EmptyBlock>
              ) : (
                <div className="us-audit-list">
                  {auditEvents.map((ev) => (
                    <div key={ev.id} className="us-audit-row">
                      <span className={`tag ${ev.action === 'bind' ? 'blue' : 'gray'}`}>{ev.action}</span>
                      <span className="us-meta">TU#{ev.tenant_user_id}</span>
                      <span className="us-meta">by {ev.actor_user_id}</span>
                      {ev.reason && <span className="us-audit-reason">{ev.reason}</span>}
                      <span className="us-meta us-audit-time">{ev.created_at}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="modal-f">
              <button className="btn ghost" onClick={() => setAuditTarget(null)}>关闭</button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
