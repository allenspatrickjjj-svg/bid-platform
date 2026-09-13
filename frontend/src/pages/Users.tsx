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
      <div className="modal" style={{ width: 420 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-h">
          <div className="t">{isNew ? '新建用户' : '编辑用户'}</div>
          <button className="x" onClick={onClose}>✕</button>
        </div>
        <div className="modal-b">
          {error && <div className="login-err" style={{ marginBottom: 12 }}>{error}</div>}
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
      <div className="modal" style={{ width: 360 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-b" style={{ padding: 24, textAlign: 'center' }}>
          <div style={{ fontSize: 15, marginBottom: 18, lineHeight: 1.7 }}>{message}</div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
            <button className="btn ghost" onClick={onCancel}>取消</button>
            <button className="btn" style={{ background: 'var(--red)' }} onClick={onConfirm}>确认删除</button>
          </div>
        </div>
      </div>
    </div>
  )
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

  return (
    <div className="panel" style={{ marginTop: 0 }}>
      <div className="panel-h">
        <div className="t">用户管理</div>
        <div className="more" onClick={() => setShowNew(true)}>+ 新建用户</div>
      </div>
      {loading ? (
        <EmptyBlock><div className="spin dark" /></EmptyBlock>
      ) : error ? (
        <EmptyBlock style={{ color: 'var(--red)' }}>{error}</EmptyBlock>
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
              <th style={{ width: 120 }}>操作</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id} className="hover-row">
                <td><code>{u.username}</code></td>
                <td>{u.name}</td>
                <td><span className={`tag ${u.role === 'admin' ? 'purple' : u.role === 'manager' ? 'blue' : 'gray'}`}>{u.role}</span></td>
                <td>{u.title || '—'}</td>
                <td style={{ color: 'var(--text-3)', fontSize: 12 }}>{u.created_at || '—'}</td>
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
  )
}
