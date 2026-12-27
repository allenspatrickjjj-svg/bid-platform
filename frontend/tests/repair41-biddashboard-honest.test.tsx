import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import BidDashboardSrc from '../src/pages/BidDashboard.jsx?raw'
import BidDashboard from '../src/pages/BidDashboard.jsx'

const SRC = BidDashboardSrc as unknown as string

describe('REPAIR-41 — 投标项目驾驶舱接真实接口，零伪造指标', () => {
  it('移除全部 mock 数据与「简单假数据」注释', () => {
    for (const fake of ['园区网络建设项目', '数据中心项目', 'Simple mock data', 'setProjects([']) {
      expect(SRC, `仍残留假数据: ${fake}`).not.toContain(fake)
    }
  })

  it('数据来自真实接口：项目 + canonical 招标，失败/空态显式呈现', () => {
    expect(SRC).toContain('api.getProjects()')
    expect(SRC).toContain('api.listCanonicalTenders()')
    expect(SRC).toContain('data-testid="bd-error"')
    expect(SRC).toContain('data-testid="bd-empty"')
    expect(SRC).toContain("setPhase('error')")
    expect(SRC).toContain("setPhase(plist.length ? 'ready' : 'empty')")
  })

  it('拿不到的指标显示 —：中标项目/中标率不伪造 0%、预算缺失不显示 ¥0万', () => {
    // 中标项目卡不再误用中标率百分比
    expect(SRC).toContain('>—</dd>\n                    <div className="text-xs text-gray-400">投标结果数据接入后显示</div>')
    expect(SRC).toContain("stats.totalBidAmount == null ? '—'")
    expect(SRC).toContain("project.budgetAmount ? `¥${(project.budgetAmount / 10000).toFixed(0)}万` : '—'")
  })

  it('风险等级未知显示 —（中性样式），不得把缺失数据渲染成「低风险」', () => {
    expect(SRC).toContain("project.riskLevel === 'low' ? 'bg-green-100 text-green-800'")
    expect(SRC).toContain("'bg-gray-100 text-gray-600'")
    expect(SRC).toContain("project.riskLevel === 'low' ? '低风险' : '—'")
  })

  it('SSR：模块可加载且停在加载态（不触发副作用）', () => {
    const html = renderToStaticMarkup(<BidDashboard />)
    expect(html).toContain('投标项目驾驶舱')
    expect(html).toContain('正在加载真实数据…')
  })
})
