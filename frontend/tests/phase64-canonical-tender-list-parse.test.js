// Phase 64 — canonical 招标列表解析契约测试（防形状错配回归）。
//
// 背景（缺陷族）：后端 GET /api/canonical/tenders 契约为
//   { tenant_id, count, items }（backend/routers/canonical.py），
// 但前端曾按不存在的 data.tenders 解析 → undefined || [] →
// 招标下拉恒空。Phase 63 修复 TimelineWorkspace（E2E 实测复现），
// Phase 64 全仓盘点发现 Commercial / Inquiry / Sourcing 三页同形态
// （Phase 63 文档仅记录 InquiryCenter，Sourcing 为文档遗漏项）。
//
// 本测试为 .js（与 phase62/phase63 同）：node:fs 实读后端契约 +
// api.js + 全量 pages/*.tsx 源码，焊死「后端契约 ↔ api 透传 ↔
// 页面按 {items} 解析」三层口径，任一环节漂移即红。
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = join(HERE, '..', 'src')
const PAGES_DIR = join(SRC, 'pages')

// 已知调用 listCanonicalTenders 的全部页面（Phase 64 全仓盘点实证；
// REPAIR-02 新 PricingCenter.tsx 入册）。
// 动态扫描命中本集合之外的页面 → 集合断言失败（新页面必须先入账）。
const EXPECTED_PAGES = [
  'AnalysisCenter.tsx',
  'BidAssemblyWorkspace.tsx',
  'CommercialCenter.tsx',
  'InquiryCenter.tsx',
  'PricingCenter.tsx',
  'PricingWorkspace.tsx',
  'ProjectWorkspace.tsx',
  'SelectionWorkspace.tsx',
  'SourcingCenter.tsx',
  'TimelineWorkspace.tsx',
]

const readPages = () =>
  readdirSync(PAGES_DIR)
    .filter((f) => f.endsWith('.tsx'))
    .filter((f) => readFileSync(join(PAGES_DIR, f), 'utf8').includes('listCanonicalTenders'))
    .sort()

describe('Phase 64 — canonical 招标列表解析契约', () => {
  it('后端契约真相：/api/canonical/tenders 返回 { tenant_id, count, items }', () => {
    const CANONICAL = readFileSync(
      join(HERE, '..', '..', 'backend', 'routers', 'canonical.py'), 'utf8')
    // 契约为本测试断言的前端解析提供唯一真相来源
    expect(CANONICAL).toMatch(
      /return \{"tenant_id": session_tenant, "count": len\(rows\), "items": rows\}/,
    )
    // 后端不产出 tenders 键（前端任何按 data.tenders 的解析必恒空）
    expect(CANONICAL).not.toMatch(/"tenders"\s*:/)
  })

  it('api 层零解包：listCanonicalTenders 原样透传响应体', () => {
    const API = readFileSync(join(SRC, 'api.js'), 'utf8')
    // 页面层必须自行按 {items} 收窄（api.js 不拆包）
    expect(API).toMatch(
      /listCanonicalTenders: \(tenantId = defaultTenant\(\)\) =>\s*request\('\/api\/canonical\/tenders', \{ headers: \{ 'X-Tenant-ID': String\(tenantId\) \} \}\)/,
    )
    // api.d.ts 返回 UnknownRecord：页面侧显式 as 收窄（禁 any 裸用）
    const DTS = readFileSync(join(SRC, 'api.d.ts'), 'utf8')
    expect(DTS).toMatch(/listCanonicalTenders\(tenantId\?: Id\): Promise<UnknownRecord>/)
  })

  it('调用页面集合锁定：10 页全量在账，新调用页面须先显式入册', () => {
    expect(readPages()).toEqual(EXPECTED_PAGES)
  })

  it('10 页全部按 {items} 解析（items 优先，禁裸 data.tenders 主解析）', () => {
    for (const page of EXPECTED_PAGES) {
      const src = readFileSync(join(PAGES_DIR, page), 'utf8')
      expect(src, `${page} 必须调用 listCanonicalTenders`).toContain('listCanonicalTenders')
      // 每页必须出现 items 解析（数组/单值两种历史写法均合法）
      expect(src, `${page} 必须按 {items} 解析（契约口径）`).toMatch(/\.items\b/)
      // 禁不存在的 data.tenders 主解析（items 必须优先；注释中的历史说明除外）
      expect(src, `${page} 禁止裸 data.tenders 主解析`).not.toMatch(/\(data\.tenders \|\| \[\]\)/)
      expect(src, `${page} 禁止裸 data?.tenders 主解析`).not.toMatch(/\(data\?\.tenders \|\| \[\]\)/)
      // 已修三页带契约注释（修复证据，防后人"简化"回缺陷形态）
      if (['CommercialCenter.tsx', 'InquiryCenter.tsx', 'SourcingCenter.tsx'].includes(page)) {
        expect(src, `${page} 须带 Phase 64 契约注释`).toMatch(/Phase 64/)
      }
    }
  })

  it('本轮三页修复锚点：items 优先 + tenders 兼容回退', () => {
    const CC = readFileSync(join(PAGES_DIR, 'CommercialCenter.tsx'), 'utf8')
    const IC = readFileSync(join(PAGES_DIR, 'InquiryCenter.tsx'), 'utf8')
    const SC = readFileSync(join(PAGES_DIR, 'SourcingCenter.tsx'), 'utf8')
    expect(CC).toMatch(/Array\.isArray\(data\) \? data : \(data\.items \|\| data\.tenders \|\| \[\]\)/)
    expect(IC).toMatch(/Array\.isArray\(data\) \? data : \(data\.items \|\| data\.tenders \|\| \[\]\)/)
    expect(SC).toMatch(/Array\.isArray\(data\) \? data : \(data\?\.items \|\| data\?\.tenders \|\| \[\]\)/)
  })

  it('解析口径行为冒烟：契约 {tenant_id,count,items} → 下拉可用', () => {
    // 与三页源码同口径的解析逻辑（items 优先）
    const parse = (data) =>
      Array.isArray(data)
        ? data
        : ((data?.items) || (data?.tenders) || [])
    const contract = { tenant_id: 3, count: 2, items: [{ tender_id: 1 }, { tender_id: 2 }] }
    expect(parse(contract)).toEqual([{ tender_id: 1 }, { tender_id: 2 }])
    // 旧缺陷形态（曾误信的 data.tenders 键）在契约下恒空
    expect(parse({ tenant_id: 3, count: 0, items: [] })).toEqual([])
    // 兼容回退：仅当响应体确为 tenders 键时才采信（items 永远优先）
    expect(parse({ tenders: [{ tender_id: 9 }] })).toEqual([{ tender_id: 9 }])
    expect(parse(undefined)).toEqual([])
  })
})
