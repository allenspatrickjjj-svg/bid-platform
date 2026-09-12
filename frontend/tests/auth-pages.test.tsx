import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import ForceChangePassword from '../src/pages/ForceChangePassword'
import LoginPage from '../src/pages/LoginPage'

vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return { ...original, useNavigate: () => () => {} }
})

describe('认证入口 TSX 页面', () => {
  it('登录页保留账号、密码与演示账号入口', () => {
    const html = renderToStaticMarkup(<LoginPage onLoggedIn={() => {}} />)
    expect(html).toContain('投标作战管控大数据一张图平台')
    expect(html).toContain('type="password"')
    expect(html).toContain('管理员')
    expect(html).toContain('manager')
  })

  it('强制改密页保留当前用户提示与唯一安全出口', () => {
    const html = renderToStaticMarkup(
      <ForceChangePassword
        user={{ id: 7, username: 'member', name: '李娜', must_change_password: true }}
        onChanged={() => {}}
        onLogout={() => {}}
      />,
    )
    expect(html).toContain('欢迎，李娜')
    expect(html).toContain('current-password')
    expect(html).toContain('new-password')
    expect(html).toContain('退出登录')
  })
})
