import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
// Vite/Vitest 原生支持 ?raw 导入：把页面源码作为字符串读入，
// 避免依赖 node:fs（本项目未安装 @types/node）。
import AnalysisCenterSrc from '../src/pages/AnalysisCenter.tsx?raw'

import AnalysisCenter from '../src/pages/AnalysisCenter'

// SSR 下无 Router 上下文，保持与 static-pages 一致的桩
vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useSearchParams: () => [new URLSearchParams()],
  }
})

const SRC = AnalysisCenterSrc as unknown as string

describe('Phase 33.6 — Business/Technical/Price 三域视图（同一 Structured Tender Analysis 域）', () => {
  it('三个路由 cat 均映射到唯一 domain（TECHNICAL/BUSINESS/PRICE）', () => {
    expect(SRC).toContain("技术: 'TECHNICAL'")
    expect(SRC).toContain("商务: 'BUSINESS'")
    expect(SRC).toContain("价格: 'PRICE'")
  })

  it('读取真实分析接口（summary/versions/version detail），不再是评分投影', () => {
    expect(SRC).toContain('getAnalysisSummary')
    expect(SRC).toContain('listAnalysisVersions')
    expect(SRC).toContain('getAnalysisVersion')
    expect(SRC).toContain('listCanonicalTenders')
    // 不再走 legacy 评分投影数据源
    expect(SRC).not.toContain('useDashboard')
    expect(SRC).not.toContain('useProjects')
    expect(SRC).not.toContain('d.scores')
  })

  it('按 domain 过滤同一条目集（单一数据源，非三个复制引擎）', () => {
    expect(SRC).toContain('.filter((it) => it.domain === domain)')
    // 全文件仅一处 items 数据源（无第二个独立引擎）
    const hits = SRC.match(/\.filter\(\(it\) => it\.domain/g) || []
    expect(hits.length).toBe(1)
  })

  it('渲染状态徽标 + 强制标记 + 出处证据（证据定位缺失时明示“未提供”，绝不伪造）', () => {
    expect(SRC).toContain('statusTone')
    expect(SRC).toContain('强制')
    expect(SRC).toContain('出处证据')
    expect(SRC).toContain('位置未提供')
    expect(SRC).toContain('page_ref')
    expect(SRC).toContain('location_ref')
  })

  it('SSR 空态：无 Router 上下文下走加载态（模块可加载、类型契约成立）', () => {
    const html = renderToStaticMarkup(<AnalysisCenter cat="商务" />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
  })
})
