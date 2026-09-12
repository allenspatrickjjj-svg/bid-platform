import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'

const DEMO_ACCOUNTS = [
  { username: 'admin',   name: '管理员',    role: 'admin',   pwd: '123456' },
  { username: 'manager', name: '张伟',      role: 'manager', pwd: '123456' },
  { username: 'member',  name: '李娜',      role: 'member',  pwd: '123456' },
]

interface LoginPageProps {
  onLoggedIn?: () => void | Promise<void>
}

export default function LoginPage({ onLoggedIn }: LoginPageProps) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  // V1.0-36：由 api.js 在收到「会话已过期」401 时写入，登录页一次性提示后清除
  const [expired] = useState(() => {
    try {
      const hit = sessionStorage.getItem('sessionExpired') === '1'
      sessionStorage.removeItem('sessionExpired')
      return hit
    } catch { return false }
  })
  const navigate = useNavigate()

  const handleLogin = async (u?: string, p?: string) => {
    const uname = u || username
    const pwd = p || password
    if (!uname.trim() || !pwd.trim()) { setError('请输入用户名和密码'); return }
    setLoading(true)
    setError('')
    try {
      const r = await api.login(uname.trim(), pwd)
      if (r.token) {
        // 通知 App 重新校验登录态并切换到主界面
        onLoggedIn?.()
        navigate('/')
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '登录失败')
    } finally {
      setLoading(false)
    }
  }

  const fillDemo = (u: (typeof DEMO_ACCOUNTS)[number]) => {
    setUsername(u.username)
    setPassword(u.pwd)
  }

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    handleLogin()
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <div className="login-logo">一张图</div>
          <div className="login-title">投标作战管控大数据一张图平台</div>
          <div className="login-sub">企业级投标全过程智能作战与数据资产平台</div>
        </div>

        <form className="login-form" onSubmit={handleSubmit}>
          {expired && <div className="login-err">会话已过期，请重新登录</div>}
          {error && <div className="login-err">{error}</div>}

          <div className="field">
            <label className="f-label">用户名</label>
            <input
              type="text"
              placeholder="请输入用户名"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={loading} />
          </div>

          <div className="field">
            <label className="f-label">密码</label>
            <input
              type="password"
              placeholder="请输入密码"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading} />
          </div>

          <button className="login-btn" type="submit" disabled={loading}>
            {loading ? <><span className="spin" /> 登录中…</> : '登 录'}
          </button>
        </form>

        <div className="login-demo">
          <div className="f-label" style={{ textAlign: 'center', marginBottom: 10 }}>演示账号（密码统一 123456）</div>
          <div className="demo-grid">
            {DEMO_ACCOUNTS.map((u) => (
              <button key={u.username} className="demo-btn" onClick={() => fillDemo(u)} type="button">
                <div className="demo-name">{u.name}</div>
                <div className="demo-role">{u.role}</div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
