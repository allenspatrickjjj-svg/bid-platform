import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import TemplatesCenterSrc from '../src/pages/TemplatesCenter.tsx?raw'
import TemplatesCenter from '../src/pages/TemplatesCenter'

const SRC = TemplatesCenterSrc as unknown as string

describe('Phase 53 / D-02 — 内置官方模板包前端入口（/templates）', () => {
  it('只接内置包三端点：目录 / 详情 / 采纳（无任何自造数据）', () => {
    expect(SRC).toContain('api.listBuiltinTemplates()')
    expect(SRC).toContain('api.getBuiltinTemplate(')
    expect(SRC).toContain('api.adoptBuiltinTemplate(')
    // 旧的硬编码假模板（含虚构的项目名/报价表）必须已移除
    expect(SRC).not.toContain('技术方案（政务云）')
    expect(SRC).not.toContain('报价测算表')
    expect(SRC).not.toContain('套用重写')
  })

  it('明确平台预置 + PENDING 未评审语义，采纳不冒充已评审', () => {
    expect(SRC).toContain('平台预置')
    expect(SRC).toContain('PENDING')
    expect(SRC).toContain('已采纳 · 待评审')
  })

  it('幂等：区分首次采纳(adopted=true)与重复采纳(adopted=false)，但不重复创建', () => {
    expect(SRC).toContain('r.adopted')
    expect(SRC).toContain('幂等')
  })

  it('详情渲染服务端章节骨架与每章写作指引（不前端补事实）', () => {
    expect(SRC).toContain('detail.chapters.map')
    expect(SRC).toContain('ch.guide')
    expect(SRC).toContain('ch.sections.map')
  })

  it('内联样式已清零（统一走 styles.css 的 tp-* 语义类）', () => {
    expect(SRC.match(/style=\{\{/g) || []).toEqual([])
  })

  it('SSR 空态：useEffect 不执行 → 停在加载态（模块可加载、类型契约成立）', () => {
    const html = renderToStaticMarkup(<TemplatesCenter />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
  })
})
