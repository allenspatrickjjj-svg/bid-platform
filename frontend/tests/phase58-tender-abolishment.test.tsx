import { describe, expect, it } from 'vitest'
import PageSrc from '../src/pages/TenderCenter.tsx?raw'

// 注意：本文件是 .tsx，会被 `tsc --noEmit` 纳入检查，CI 的 tsconfig 不解析
// node 类型，因此这里不要 import 'node:fs' 等。tc-* 类是否已在 styles.css
// 定义、页面是否零内联，已由 design-system.test.js 对 TenderCenter 的
// 「tc- 收敛守卫」（readFileSync styles.css + allowInline=0）统一兜底。
const PAGE = PageSrc as unknown as string

describe('Phase 58 — 废标/否决条款「只读自查清单」消费区块（零迁移）', () => {
  it('把 disqualification 从通用要求中拆分为独立子集，普通表只渲染非废标项', () => {
    // 存在废标子集与普通子集两个过滤集合
    expect(PAGE).toContain("r.category === 'disqualification'")
    expect(PAGE).toContain("r.category !== 'disqualification'")
    // 通用要求表遍历普通集合，而非全部 requirements
    expect(PAGE).toMatch(/招标要求（\$\{normalRequirements\.length\}）/)
    expect(PAGE).toMatch(/normalRequirements\.map\(\(r\)/)
    // 通用表不得再遍历含废标项的全量集合
    expect(PAGE).not.toMatch(/detail\.requirements\.map\(/)
  })

  it('渲染独立红色自查区块：中文标题 + 计数 + 仅自查不自动判定废标声明', () => {
    expect(PAGE).toMatch(/⚠️ 废标\/否决条款自查（\$\{abolishItems\.length\}）/)
    expect(PAGE).toContain('tc-abol-panel')
    expect(PAGE).toMatch(/仅用于自查提醒[\s\S]{0,40}不会自动判定废标或否决投标/)
  })

  it('区块展示条款名/强制标记/解析血缘 source_ref', () => {
    expect(PAGE).toMatch(/abolishItems\.map\(\(r\)/)
    expect(PAGE).toContain('强制条款')
    expect(PAGE).toMatch(/来源：\{r\.source_ref\}/)
  })

  it('通用要求表类别/类型中文化，不再裸渲染英文 category 与 must/bonus 裸值', () => {
    expect(PAGE).not.toContain('<Tag tone="blue">{r.category}</Tag>')
    expect(PAGE).toContain('CATEGORY_LABEL')
    expect(PAGE).toContain('REQ_TYPE_LABEL')
  })

  it('新增要求表单仍不含 disqualification（废标项仅由解析落库，不开放手工新建）', () => {
    const formMatch = PAGE.match(/新增招标要求[\s\S]{0,400}/)
    expect(formMatch).not.toBeNull()
    const formBlock = formMatch![0]
    expect(formBlock).not.toContain('disqualification')
    expect(formBlock).toContain("'technical'")
  })

  it('自查区块零内联样式（tc-* 类定义由 design-system 守卫统一校验）', () => {
    // 每个 tc-* 类都在 styles.css 有定义 + 内联清零，由 design-system.test.js
    // 对 TenderCenter（prefix 'tc-', allowInline 0）的守卫保证；这里只防本区块引入内联。
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })
})
