import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { Sidebar } from '../src/App'
import { LEGACY_TO_CANONICAL, HIDDEN_LEGACY_DOMAINS } from '../src/navConvergence'

vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useLocation: () => ({ pathname: '/' }),
  }
})

describe('Phase 32 导航收敛映射表（AM-4 阶段 B）', () => {
  it('REPLACED 域 = 普通用户隐藏的 legacy 域，且均绑定真实 canonicalRoute', () => {
    const replaced = LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'REPLACED')
    expect(replaced.length).toBe(5)
    for (const e of replaced) {
      expect(e.canonicalRoute).toBeTruthy()
      expect(HIDDEN_LEGACY_DOMAINS.has(e.domain)).toBe(true)
      expect(e.normalUserVisibility).toBe('hidden')
    }
    const notYet = LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'NOT_YET_REPLACEABLE')
    expect(notYet.length).toBeGreaterThan(0)
    for (const e of notYet) {
      expect(HIDDEN_LEGACY_DOMAINS.has(e.domain)).toBe(false)
      expect(e.normalUserVisibility).toBe('visible')
    }
  })

  it('普通用户：legacy 入口隐藏，canonical 入口可达（主导航 0 重复入口）', () => {
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'member', name: 'M' }} onLogout={() => {}} />,
    )
    // canonical 入口可见
    expect(html).toContain('作战项目')
    expect(html).toContain('招标作战中心')
    expect(html).toContain('评分拆解中心')
    expect(html).toContain('方案工作台')
    expect(html).toContain('投标策略')
    // legacy 入口对普通用户隐藏
    expect(html).not.toContain('项目作战中心')
    expect(html).not.toContain('招标文件中心')
    expect(html).not.toContain('评审与评分中心')
    expect(html).not.toContain('模块化方案编制')
    expect(html).not.toContain('投标策略中心')
  })

  it('管理员：legacy + canonical 双显（diagnostic / rollback）', () => {
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'admin', name: 'A' }} onLogout={() => {}} />,
    )
    expect(html).toContain('项目作战中心')
    expect(html).toContain('作战项目')
    expect(html).toContain('招标文件中心')
    expect(html).toContain('招标作战中心')
    expect(html).toContain('评审与评分中心')
    expect(html).toContain('评分拆解中心')
    expect(html).toContain('模块化方案编制')
    expect(html).toContain('方案工作台')
    expect(html).toContain('投标策略中心')
    expect(html).toContain('投标策略')
  })
})
