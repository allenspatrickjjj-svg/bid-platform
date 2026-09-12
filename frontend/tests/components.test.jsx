// Phase 13.5 — 展示组件渲染测试（react-dom/server，无 jsdom 依赖）。
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import { Bar, PageTitle, Panel, StatCard, Tag } from '../src/components.jsx'

describe('Tag', () => {
  it('按 tone 渲染对应 class', () => {
    expect(renderToStaticMarkup(<Tag tone="red">严重</Tag>))
      .toBe('<span class="tag red">严重</span>')
  })

  it('缺省 tone 为 gray', () => {
    expect(renderToStaticMarkup(<Tag>普通</Tag>))
      .toContain('class="tag gray"')
  })
})

describe('StatCard', () => {
  it('渲染标签、数值与图标', () => {
    const html = renderToStaticMarkup(
      <StatCard label="错误率" value="2.5%" icon="⚠️" bg="var(--ic-red)" tone="up" />)
    expect(html).toContain('class="kpi up"')
    expect(html).toContain('错误率')
    expect(html).toContain('2.5%')
    expect(html).toContain('⚠️')
    expect(html).toContain('var(--ic-red)')
  })

  it('无 icon 时不渲染图标层', () => {
    const html = renderToStaticMarkup(<StatCard label="调用量" value={0} />)
    expect(html).not.toContain('k-ic')
    expect(html).toContain('>0<')
  })
})

describe('Panel', () => {
  it('渲染标题、extra 与内容', () => {
    const html = renderToStaticMarkup(
      <Panel title="告警" extra={<span>健康</span>}><div>内容体</div></Panel>)
    expect(html).toContain('class="panel"')
    expect(html).toContain('告警')
    expect(html).toContain('健康')
    expect(html).toContain('内容体')
  })

  it('无 extra 时不渲染 more 容器', () => {
    const html = renderToStaticMarkup(<Panel title="空">x</Panel>)
    expect(html).not.toContain('class="more"')
  })
})

describe('PageTitle', () => {
  it('无 sub 与 extra 时只渲染标题', () => {
    const html = renderToStaticMarkup(<PageTitle title="可观测性" />)
    expect(html).toContain('可观测性')
    expect(html).not.toContain('margin-left:auto')
  })
})

describe('Bar', () => {
  it('把百分比钳制在 0~100', () => {
    expect(renderToStaticMarkup(<Bar value={150} />)).toContain('width:100%')
    expect(renderToStaticMarkup(<Bar value={-20} />)).toContain('width:0%')
    expect(renderToStaticMarkup(<Bar value={42.5} />)).toContain('width:42.5%')
  })

  it('透传 tone class', () => {
    expect(renderToStaticMarkup(<Bar value={10} tone="warn" />))
      .toContain('class="bar warn"')
  })
})
