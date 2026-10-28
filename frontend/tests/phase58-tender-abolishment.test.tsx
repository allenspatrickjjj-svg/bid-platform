import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join, resolve } from 'node:path'
import PageSrc from '../src/pages/TenderCenter.tsx?raw'

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = resolve(HERE, '..', 'src')
const PAGE = PageSrc as unknown as string
const CSS = readFileSync(join(SRC, 'styles.css'), 'utf8')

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

  it('自查区块所用 tc-* 语义类均在 styles.css 定义，且页面零内联 style', () => {
    for (const cls of ['tc-abol-panel', 'tc-abol-note', 'tc-abol-item', 'tc-abol-meta', 'tc-abol-name', 'tc-abol-src', 'tc-abol-content']) {
      expect(CSS, `缺少样式定义 .${cls}`).toContain(`.${cls}`)
    }
    // TenderCenter 是已收敛零内联页：新增区块不得引入任何 style={{}}
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })
})
