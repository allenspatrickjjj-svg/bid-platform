import { describe, expect, it } from 'vitest'
import PageSrc from '../src/pages/TenderCenter.tsx?raw'
import ApiSrc from '../src/api.js?raw'
import ApiDts from '../src/api.d.ts?raw'

// 注意：本文件是 .tsx 测试，会被 `tsc --noEmit` 纳入检查，CI 干净
// npm ci 无 @types/node，因此严禁 import 'node:fs' 等（与 Phase 58/59 同）。
// tc-* 类是否在 styles.css 定义、页面是否零内联，由 design-system.test.js
// 对 TenderCenter（prefix 'tc-', allowInline 0）的收敛守卫统一兜底。
const PAGE = PageSrc as unknown as string
const API = ApiSrc as unknown as string
const DTS = ApiDts as unknown as string

describe('Phase 60 — 废标自查核对状态「招标级」汇总前端契约', () => {
  it('api 层提供 GET 汇总封装，打到 abolition-check-overview 且为只读', () => {
    expect(API).toContain('getAbolitionCheckOverview')
    expect(API).toMatch(/tenders\/abolition-check-overview/)
    const fnBlock = API.match(/getAbolitionCheckOverview[\s\S]{0,220}/)?.[0] || ''
    expect(fnBlock).toContain('/api/tenants/${tenantId}/tenders/abolition-check-overview')
    // 只读 GET：封装内不得出现 method/POST/PATCH/DELETE
    expect(fnBlock).not.toMatch(/method:/)
    expect(fnBlock).not.toMatch(/POST|PATCH|DELETE/)
  })

  it('api.d.ts 声明 AbolitionCheckOverview 结构与返回类型', () => {
    expect(DTS).toContain('getAbolitionCheckOverview(tenantId?: number): Promise<AbolitionCheckOverview>')
    expect(DTS).toContain('interface AbolitionCheckOverview')
    expect(DTS).toContain('interface AbolitionCheckTenderSummary')
    expect(DTS).toMatch(/tenders: AbolitionCheckTenderSummary\[\]/)
    // totals 全局聚合四态 + 招标数；行级四态 + last_checked_at
    expect(DTS).toMatch(/totals: \{[\s\S]*?tenders: number[\s\S]*?unchecked: number/)
    expect(DTS).toMatch(/last_checked_at: string \| null/)
  })

  it('汇总独立加载、独立容错，绝不并入招标列表的 Promise.all', () => {
    expect(PAGE).toContain('api.getAbolitionCheckOverview(TENANT)')
    expect(PAGE).toMatch(/\.catch\(\(\) => setAbolishOverview\(null\)\)/)
    // 列表主加载只含 listTenders / listBidProjects 两个请求
    expect(PAGE).toMatch(
      /Promise\.all\(\[api\.listTenders\(TENANT\), api\.listBidProjects\(TENANT\)\]\)/,
    )
    // 汇总失败不得 notify 报错打断列表（catch 内置 null，不弹错误）
    const overviewFetch = PAGE.match(
      /api\.getAbolitionCheckOverview\(TENANT\)[\s\S]{0,160}/,
    )?.[0] || ''
    expect(overviewFetch).not.toContain('notify')
  })

  it('列表新增「废标自查」列（9 列，空态 colSpan 同步）', () => {
    expect(PAGE).toContain('<th>废标自查</th>')
    expect(PAGE).toContain('colSpan={9}')
    // thead 行应含 9 个 th
    const headRow = PAGE.match(/<thead>\s*<tr>(.*?)<\/tr>/s)?.[1] || ''
    expect((headRow.match(/<th>/g) || []).length).toBe(9)
  })

  it('逐招标徽标三态：不满足红 > 未核琥珀 > 全清绿，点击展开该招标', () => {
    expect(PAGE).toContain('abolishBadgeTone')
    expect(PAGE).toMatch(/s\.unsatisfied > 0 \? 'is-risk'/)
    expect(PAGE).toMatch(/s\.unchecked > 0 \? 'is-pending'/)
    expect(PAGE).toContain("'is-clear'")
    expect(PAGE).toContain('tc-abol-badge')
    // 徽标 onClick 走 loadDetail 展开明细（与「查看」按钮同一路径）
    expect(PAGE).toMatch(/onClick=\{\(\) => loadDetail\(t\)\}/)
    // 无自查项的招标不显示徽标（回落 —）
    expect(PAGE).toMatch(/abolishSummaryOf\(t\.id\)/)
  })

  it('汇总提示条三态优先级：不满足 > 未核 > 全清，total=0 不显示', () => {
    expect(PAGE).toContain('abolishBanner')
    expect(PAGE).toContain('tc-abol-summary')
    expect(PAGE).toMatch(/abolishOverview && abolishOverview\.totals\.total > 0/)
    expect(PAGE).toMatch(/tt\.unsatisfied > 0/)
    expect(PAGE).toMatch(/tt\.unchecked > 0/)
    expect(PAGE).toContain("cls: 'is-risk'")
    expect(PAGE).toContain("cls: 'is-pending'")
    expect(PAGE).toContain("cls: 'is-clear'")
  })

  it('汇总与徽标文案重申红线：系统仅提示，不自动判定废标', () => {
    expect(PAGE).toContain('系统仅提示，不自动判定废标')
    // 徽标 title 含四态计数说明
    expect(PAGE).toContain('abolishBadgeTitle')
    expect(PAGE).toMatch(/满足 \$\{s\.satisfied\} · 不满足 \$\{s\.unsatisfied\} · 未核 \$\{s\.unchecked\}/)
  })

  it('人工核对成功后同步刷新列表级汇总（独立容错不阻塞主流程）', () => {
    const handler = PAGE.match(/setAbolishCheck[\s\S]{0,700}/)?.[0] || ''
    expect(handler).toContain('api.setTenderRequirementCheck(detailId, r.id, checkStatus)')
    expect(handler).toContain('api.getAbolitionCheckOverview(TENANT)')
    expect(handler).toMatch(/\.catch\(\(\) => \{/) // 汇总刷新失败静默
  })

  it('汇总徽标/提示条零内联样式（tc-* 定义由 design-system 守卫校验）', () => {
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })
})
