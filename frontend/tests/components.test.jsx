// Phase 13.5 — 展示组件渲染测试（react-dom/server，无 jsdom 依赖）。
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import { Bar, EmptyBlock, EmptyRow, LoadingBlock, PageTitle, Panel, StatCard, StatGrid, Tag } from '../src/components.jsx'
import { EMPTY_ROW_PADDING, EMPTY_ROW_PADDING_COMPACT, KPI_DEFAULT_COLS } from '../src/theme.js'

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

/* ------------------------------------------------ Phase 13.4 设计系统统一组件 */

describe('StatGrid', () => {
  it('按 cols 渲染 grid-template-columns', () => {
    const html = renderToStaticMarkup(
      <StatGrid cols={4}><StatCard label="a" value={1} /></StatGrid>)
    expect(html).toContain('class="kpi-grid"')
    expect(html).toContain('grid-template-columns:repeat(4, 1fr)')
    expect(html).toContain('class="kpi')
  })

  it('缺省 cols 取设计令牌 KPI_DEFAULT_COLS', () => {
    const html = renderToStaticMarkup(<StatGrid><span>x</span></StatGrid>)
    expect(html).toContain(`grid-template-columns:repeat(${KPI_DEFAULT_COLS}, 1fr)`)
  })

  it('透传额外样式（如 marginBottom）', () => {
    const html = renderToStaticMarkup(
      <StatGrid cols={3} style={{ marginBottom: 10 }}><span>x</span></StatGrid>)
    expect(html).toContain('grid-template-columns:repeat(3, 1fr)')
    expect(html).toContain('margin-bottom:10px')
  })
})

describe('EmptyBlock', () => {
  it('默认渲染「暂无数据」与常规内边距', () => {
    const html = renderToStaticMarkup(<EmptyBlock />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('暂无数据')
    expect(html).toContain('padding:40px')
  })

  it('compact 使用紧凑内边距', () => {
    expect(renderToStaticMarkup(<EmptyBlock compact />)).toContain('padding:12px')
  })

  it('支持自定义文案', () => {
    expect(renderToStaticMarkup(<EmptyBlock compact>窗口内指标正常</EmptyBlock>))
      .toContain('窗口内指标正常')
  })
})

describe('LoadingBlock', () => {
  it('渲染统一加载文案（常规内边距）', () => {
    const html = renderToStaticMarkup(<LoadingBlock />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
    expect(html).toContain('padding:40px')
  })

  it('compact 使用紧凑内边距', () => {
    expect(renderToStaticMarkup(<LoadingBlock compact />)).toContain('padding:12px')
  })
})

describe('EmptyRow', () => {
  it('不传 cols 时渲染裸空态块', () => {
    const html = renderToStaticMarkup(<EmptyRow>暂无产品</EmptyRow>)
    expect(html).toContain('class="empty-row"')
    expect(html).toContain('暂无产品')
    expect(html).toContain(`padding:${EMPTY_ROW_PADDING}px`)
    expect(html).not.toContain('<tr')
  })

  it('传 cols 时自动渲染 tr/td 与 colSpan', () => {
    const html = renderToStaticMarkup(<EmptyRow cols={9}>没有符合条件的项目</EmptyRow>)
    expect(html).toContain('<tr>')
    expect(html).toMatch(/col[Ss]pan="9"/)
    expect(html).toContain('没有符合条件的项目')
  })

  it('compact 使用紧凑内边距', () => {
    expect(renderToStaticMarkup(<EmptyRow compact>x</EmptyRow>))
      .toContain(`padding:${EMPTY_ROW_PADDING_COMPACT}px`)
  })
})
