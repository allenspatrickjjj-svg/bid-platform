import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { Sidebar } from '../src/App'
import {
  LEGACY_TO_CANONICAL,
  HIDDEN_LEGACY_DOMAINS,
  HIDDEN_LEGACY_ROUTES,
  LEGACY_DIAGNOSTICS_STORAGE_KEY,
} from '../src/navConvergence'

vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useLocation: () => ({ pathname: '/' }),
  }
})

describe('Phase 32 / 34.8 导航收敛映射表（AM-4 阶段 B）', () => {
  it('REPLACED 域 = 普通用户隐藏的 legacy 域，且均绑定真实 canonicalRoute', () => {
    const replaced = LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'REPLACED')
    expect(replaced.length).toBe(8)
    for (const e of replaced) {
      expect(e.canonicalRoute).toBeTruthy()
      expect(HIDDEN_LEGACY_DOMAINS.has(e.domain)).toBe(true)
      expect(HIDDEN_LEGACY_ROUTES.has(e.legacyRoute)).toBe(true)
      expect(e.normalUserVisibility).toBe('hidden')
    }
    // /cost 已被 /pricing 取代
    const cost = replaced.find((e) => e.domain === 'cost')
    expect(cost).toBeTruthy()
    expect(cost?.canonicalRoute).toBe('/pricing')
    const notYet = LEGACY_TO_CANONICAL.filter((e) => e.replacementStatus === 'NOT_YET_REPLACEABLE')
    expect(notYet.length).toBeGreaterThan(0)
    for (const e of notYet) {
      expect(HIDDEN_LEGACY_ROUTES.has(e.legacyRoute)).toBe(false)
      expect(e.normalUserVisibility).toBe('visible')
    }
    const selection = replaced.find((e) => e.legacyRoute === '/selection')
    expect(selection?.canonicalRoute).toBe('/selection-workspace')
    expect(
      LEGACY_TO_CANONICAL.find((e) => e.legacyRoute === '/sourcing')?.replacementStatus,
    ).toBe('NOT_YET_REPLACEABLE')
  })

  it('普通用户：legacy 入口隐藏，canonical 入口可达（主导航 0 重复入口）', () => {
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'member', name: 'M' }} onLogout={() => {}} />,
    )
    // canonical 入口可见（含新取代 /cost 的 /pricing）
    expect(html).toContain('作战项目')
    expect(html).toContain('招标作战中心')
    expect(html).toContain('评分拆解中心')
    expect(html).toContain('方案工作台')
    expect(html).toContain('投标策略')
    expect(html).toContain('定价与报价工作区')
    // legacy 入口对普通用户隐藏（含 /cost）
    expect(html).not.toContain('项目作战中心')
    expect(html).not.toContain('招标文件中心')
    expect(html).not.toContain('评审与评分中心')
    expect(html).not.toContain('模块化方案编制')
    expect(html).not.toContain('投标策略中心')
    expect(html).not.toContain('成本与报价中心')
    expect(html).not.toContain('产品选型中心')
    expect(html).toContain('产品选型工作台')
    expect(html).toContain('投标文件组装')
    expect(html).not.toContain('投标文件中心')
    expect(html).toContain('产品寻源中心')
  })

  it('普通用户 /cost 侧边栏入口计数 = 0（被 /pricing 取代）', () => {
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'member', name: 'M' }} onLogout={() => {}} />,
    )
    // 普通用户侧边栏不应出现「成本与报价中心」
    expect(html).not.toContain('成本与报价中心')
  })

  it('管理员默认：legacy 入口隐藏，canonical 入口可达（交付口径）', () => {
    // 2026-10-20 交付口径：legacy 页对 canonical 数据为空/降级，默认一律隐藏，
    // 避免常驻主导航被误认为功能故障；管理员可通过开关临时开启诊断视图。
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'admin', name: 'A' }} onLogout={() => {}} />,
    )
    expect(html).toContain('作战项目')
    expect(html).toContain('招标作战中心')
    expect(html).toContain('评分拆解中心')
    expect(html).toContain('方案工作台')
    expect(html).toContain('投标策略')
    expect(html).toContain('定价与报价工作区')
    expect(html).toContain('投标文件组装')
    expect(html).toContain('产品选型工作台')
    // legacy 诊断入口默认隐藏（仍可经 deep-link 直达）
    expect(html).not.toContain('项目作战中心')
    expect(html).not.toContain('招标文件中心')
    expect(html).not.toContain('评审与评分中心')
    expect(html).not.toContain('模块化方案编制')
    expect(html).not.toContain('投标策略中心')
    expect(html).not.toContain('成本与报价中心')
    expect(html).not.toContain('产品选型中心')
    expect(html).not.toContain('投标文件中心')
  })

  it('管理员开启诊断开关：legacy + canonical 双显（diagnostic / rollback）', () => {
    localStorage.setItem(LEGACY_DIAGNOSTICS_STORAGE_KEY, '1')
    try {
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
      expect(html).toContain('成本与报价中心')
      expect(html).toContain('定价与报价工作区')
      expect(html).toContain('投标文件中心')
      expect(html).toContain('投标文件组装')
    } finally {
      localStorage.removeItem(LEGACY_DIAGNOSTICS_STORAGE_KEY)
    }
  })

  it('未取代的 legacy 能力对普通用户仍可见（不误伤 NOT_YET_REPLACEABLE）', () => {
    const html = renderToStaticMarkup(
      <Sidebar user={{ role: 'member', name: 'M' }} onLogout={() => {}} />,
    )
    // 这些 legacy 域尚无 canonical 页面，必须保留为唯一入口
    expect(html).toContain('产品寻源中心')
    expect(html).not.toContain('产品选型中心')
    expect(html).toContain('产品选型工作台')
    expect(html).toContain('产品/指标知识库')
    expect(html).toContain('项目结果中心')
    expect(html).toContain('商务分析中心')
    expect(html).toContain('技术分析中心')
    expect(html).toContain('价格分析中心')
    expect(html).toContain('问题/问询函中心')
  })
})
