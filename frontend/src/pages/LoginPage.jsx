import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'

const DEMO_ACCOUNTS = [
  { username: 'admin',   name: '管理员',    role: 'admin',   pwd: '123456' },
  { username: 'manager', name: '张伟',      role: 'manager', pwd: '123456' },
  { username: 'member',  name: '李娜',      role: 'member',  pwd: '123456' },
]

export default function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()

  const handleLogin = async (u, p) => {
    const uname = u || username
    const pwd = p || password
    if (!uname.trim() || !pwd.trim()) { setError('请输入用户名和密码'); return }
    setLoading(true)
    setError('')
    try {
      const r = await api.login(uname.trim(), pwd)
      if (r.token) navigate('/')
    } catch (e) {
      setError(e.message || '登录失败')
    } finally {
      setLoading(false)
    }
  }

  const fillDemo = (u) => {
    setUsername(u.username)
    setPassword(u.pwd)
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    handleLogin()
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <div className="login-logo">投</div>
          <div className="login-title">AI 投标作战管理平台</div>
          <div className="login-sub">Bidding Operations Platform</div>
        </div>

        <form className="login-form" onSubmit={handleSubmit}>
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