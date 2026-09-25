import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import PricingWorkspaceSrc from '../src/pages/PricingWorkspace.tsx?raw'
import PricingWorkspace from '../src/pages/PricingWorkspace'

vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useSearchParams: () => [new URLSearchParams()],
  }
})

const SRC = PricingWorkspaceSrc as unknown as string

describe('Phase 34.6 — 定价/报价工作区（/pricing）', () => {
  it('金额一律读服务端计算结果，前端不做任何算术汇总', () => {
    // 所有展示金额取自 calculation_result.totals
    expect(SRC).toContain('calculation_result?.totals')
    expect(SRC).toContain('total_excl_tax')
    expect(SRC).toContain('total_incl_tax')
    // 禁止前端自行计算毛利/合计：不得出现 reduce/自己相减求毛利
    expect(SRC).not.toContain('.reduce(')
    expect(SRC).not.toContain('totalBid - totalCost')
    expect(SRC).not.toContain('/ totalBid')
  })

  it('锁定版本只读：仅 DRAFT/PENDING_REVIEW 可编辑，LOCKED 显示只读标记', () => {
    expect(SRC).toContain("v.status === 'DRAFT' || v.status === 'PENDING_REVIEW'")
    expect(SRC).toContain('锁定只读')
    // LOCKED 后不再提供编辑/删除入口，只提供快照与改价（新版本）
    expect(SRC).toContain('生成快照')
    expect(SRC).toContain('改价（新版本）')
  })

  it('税口径明示：UNSET 不得静默假定税率，展示四种口径标签', () => {
    expect(SRC).toContain("UNSET: '未设定'")
    expect(SRC).toContain("EXCLUSIVE: '不含税单价 + 税另计'")
    expect(SRC).toContain("INCLUSIVE: '含税单价'")
    expect(SRC).toContain("EXEMPT: '免税'")
  })

  it('告警分阻断/提示两级：阻断级明示不得锁定', () => {
    expect(SRC).toContain("w.severity === 'blocker'")
    expect(SRC).toContain('不得锁定')
  })

  it('PRICE 分析溯源：仅 CONFIRMED 为权威，草稿/评审中仅预览', () => {
    expect(SRC).toContain('source_analysis_version_id')
    expect(SRC).toContain("=== 'CONFIRMED' ? 'green' : 'amber'")
    expect(SRC).toContain('仅可预览')
    // 页面不写入锁定人/评审人（服务端派生）
    expect(SRC).not.toContain('locked_by:')
    expect(SRC).not.toContain('reviewed_by:')
  })

  it('SSR 空态：无 Router 上下文下走加载态（模块可加载、类型契约成立）', () => {
    const html = renderToStaticMarkup(<PricingWorkspace />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
  })
})
