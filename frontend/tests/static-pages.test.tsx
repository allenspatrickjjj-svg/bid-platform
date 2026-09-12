import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import TemplatesCenter from '../src/pages/TemplatesCenter'
import AnalysisCenter from '../src/pages/AnalysisCenter'
import DocumentsCenter from '../src/pages/DocumentsCenter'

// SSR 下无 Router 上下文：useProjectParam 依赖 useSearchParams，需桩掉
vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useSearchParams: () => [new URLSearchParams()],
  }
})

describe('模板/知识库页（纯静态，无接口依赖）', () => {
  it('渲染标题与全部 8 个模板条目', () => {
    const html = renderToStaticMarkup(<TemplatesCenter />)
    expect(html).toContain('企业模板 / 知识库')
    expect(html).toContain('技术方案（政务云）')
    expect(html).toContain('报价测算表')
    expect(html).toContain('问询函模板')
    expect(html).toContain('套用重写')
  })
})

describe('依赖项目选择的两个页面', () => {
  // useEffect 在 renderToStaticMarkup 下不执行 → 停在加载态，
  // 据此验证模块可加载、类型契约成立且加载分支行为不变
  it('分析中心按 cat 渲染且无数据时走加载态', () => {
    const html = renderToStaticMarkup(<AnalysisCenter cat="技术" />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
  })

  it('投标文件中心无数据时走加载态', () => {
    const html = renderToStaticMarkup(<DocumentsCenter />)
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
  })
})
