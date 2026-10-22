import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import ProjectDashboardSrc from '../src/pages/ProjectDashboard.tsx?raw'
import ProjectDashboard from '../src/pages/ProjectDashboard'
import apiSrc from '../src/api.js?raw'
import apiDts from '../src/api.d.ts?raw'

vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useParams: () => ({ id: '1' }),
  }
})

const SRC = ProjectDashboardSrc as unknown as string
const API = apiSrc as unknown as string
const DTS = apiDts as unknown as string

describe('V1.0-38 — 竞争单位分析（跨项目）', () => {
  it('API 层：getOpeningAnalysis 打租户级分析端点', () => {
    expect(API).toContain("getOpeningAnalysis: () => request('/api/projects/opening-records/analysis')")
    expect(DTS).toContain('getOpeningAnalysis(): Promise<OpeningAnalysis>')
  })

  it('类型契约：OpeningAnalysis 覆盖我方战绩与对手画像字段', () => {
    for (const field of ['has_data', 'record_count', 'participations', 'wins',
                         'ranking_distribution', 'quote_range', 'co_bid_count',
                         'best_ranking', 'worst_ranking', 'avg_ranking', 'last_seen']) {
      expect(DTS, `api.d.ts 缺少字段 ${field}`).toContain(field)
    }
  })

  it('页面：与看板一并加载分析，失败如实置空（不阻断看板）', () => {
    expect(SRC).toContain('api.getOpeningAnalysis()')
    expect(SRC).toContain('.catch(() => setOpeningAnalysis(null))')
  })

  it('页面：无数据时展示空态引导，不渲染任何统计数字', () => {
    expect(SRC).toContain('竞争单位分析（跨项目）')
    expect(SRC).toContain('尚未登记开标结果，暂无法进行竞争分析')
    expect(SRC).toContain('!openingAnalysis || !openingAnalysis.has_data')
  })

  it('红线：未登记的数值一律 — 占位，绝不编造', () => {
    expect(SRC).toContain("c.best_ranking ?? '—'")
    expect(SRC).toContain("c.avg_ranking ?? '—'")
    expect(SRC).toContain("c.avg_quote ?? '—'")
    expect(SRC).toContain("c.last_seen ?? '—'")
    expect(SRC).toContain('未登记报价')
  })

  it('样式：分析面板走 pd-analysis-* 语义类（定义校验由 design-system 守卫覆盖）', () => {
    for (const cls of ['pd-analysis-self', 'pd-analysis-chip',
                       'pd-analysis-table', 'pd-analysis-note']) {
      expect(SRC, `页面未使用 ${cls}`).toContain(cls)
    }
    // 全部以 pd- 前缀落入 ProjectDashboard 的 CONVERGED 守卫：
    // 「引用的每个 pd-* 类都在 styles.css 中有定义」由 design-system.test.js 断言
  })

  it('内联配额不增：仍为 3 处动态内联（TD-13 守卫口径）', () => {
    const hits = SRC.match(/style=\{\{/g) || []
    expect(hits.length).toBeLessThanOrEqual(3)
  })

  it('SSR：无数据依赖时走加载态（模块可加载、类型契约成立）', () => {
    const html = renderToStaticMarkup(<ProjectDashboard />)
    expect(html).toContain('加载中')
  })
})
