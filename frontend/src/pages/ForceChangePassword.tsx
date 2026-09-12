import { useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api.js'
import type { AuthUser } from '../api'

// 首登 / 被管理员重置密码后的强制改密界面：全屏遮罩、不可关闭、不能进入业务界面。
// 仅允许两个动作：完成改密（进入系统）或退出登录。
interface ForceChangePasswordProps {
  user: AuthUser | null
  onChanged?: (user: AuthUser) => void
  onLogout?: () => void | Promise<void>
}

export default function ForceChangePassword({ user, onChanged, onLogout }: ForceChangePasswordProps) {
  const [currentPassword, setCurrent] = useState('')
  const [newPassword, setNew] = useState('')
  const [confirm, setConfirm] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const displayName = user?.name || user?.username || ''

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    setError('')
    if (!currentPassword) return setError('请输入原密码')
    if (newPassword.length < 8) return setError('新密码至少 8 位')
    if (newPassword === currentPassword) return setError('新密码不能与原密码相同')
    if (newPassword !== confirm) return setError('两次输入的新密码不一致')

    setLoading(true)
    try {
      const r = await api.changePassword(currentPassword, newPassword)
      // 成功后后端已轮换 token（api 层写入新 token），回主界面
      onChanged?.(r.user)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '修改失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-card" style={{ maxWidth: 420 }}>
        <div className="login-brand">
          <div className="login-logo">一张图</div>
          <div className="login-title">首次登录请修改密码</div>
          <div className="login-sub">
            {displayName ? `欢迎，${displayName}。` : ''}为保障账户安全，使用初始密码登录后必须先设置新密码。
          </div>
        </div>

        <form className="login-form" onSubmit={submit}>
          {error && <div className="login-err">{error}</div>}

          <div className="field">
            <label className="f-label">原密码</label>
            <input
              type="password"
              placeholder="请输入当前密码"
              value={currentPassword}
              onChange={(e) => setCurrent(e.target.value)}
              autoComplete="current-password"
              disabled={loading} />
          </div>

          <div className="field">
            <label className="f-label">新密码<i className="req">（至少 8 位，且不能与原密码相同）</i></label>
            <input
              type="password"
              placeholder="请输入新密码"
              value={newPassword}
              onChange={(e) => setNew(e.target.value)}
              autoComplete="new-password"
              disabled={loading} />
          </div>

          <div className="field">
            <label className="f-label">确认新密码</label>
            <input
              type="password"
              placeholder="请再次输入新密码"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              disabled={loading} />
          </div>

          <button className="login-btn" type="submit" disabled={loading}>
            {loading ? <><span className="spin" /> 提交中…</> : '修改密码并进入系统'}
          </button>
        </form>

        <div style={{ textAlign: 'center' }}>
          <button
            type="button"
            className="demo-btn"
            style={{ padding: '6px 16px' }}
            onClick={onLogout}
            disabled={loading}>
            退出登录
          </button>
        </div>
      </div>
    </div>
  )
}
