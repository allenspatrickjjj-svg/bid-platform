import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import TemplatesCenter from '../src/pages/TemplatesCenter'
import AnalysisCenter from '../src/pages/AnalysisCenter'
import DocumentsCenter from '../src/pages/DocumentsCenter'
import Assistant, { ConfirmationPanel } from '../src/pages/Assistant'

// SSR 下无 Router 上下文：useProjectParam 依赖 useSearchParams，需桩掉
vi.mock('react-router-dom', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...original,
    useNavigate: () => () => {},
    useSearchParams: () => [new URLSearchParams()],
  }
})

describe('模板/知识库页（内置官方模板包，Phase 53 / D-02）', () => {
  it('标题恒在；数据来自后端，SSR 下 useEffect 不执行走加载态', () => {
    const html = renderToStaticMarkup(<TemplatesCenter />)
    expect(html).toContain('企业模板 / 知识库')
    expect(html).toContain('class="empty"')
    expect(html).toContain('加载中')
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

  it('投标文件中心未选项目时提示选择项目（不再默认使用第一个项目）', () => {
    const html = renderToStaticMarkup(<DocumentsCenter />)
    expect(html).toContain('请选择项目')
    expect(html).toContain('未选择当前项目')
    expect(html).toContain('本页不会默认使用第一个项目')
  })
})

describe('投标智能助手', () => {
  it('明确展示 Recommendation 非 Final，且不提供客户端身份或确认字段输入', () => {
    const html = renderToStaticMarkup(<Assistant />)
    expect(html).toContain('投标智能助手')
    expect(html).toContain('AI Recommendation ≠ Final')
    expect(html).not.toContain('name="principal_id"')
    expect(html).not.toContain('name="confirmation_ref"')
    expect(html).not.toContain('name="tenant_id"')
    expect(html).not.toContain('name="user_id"')
  })

  it('写工具人工确认面板：无写工具时展示空态', () => {
    const html = renderToStaticMarkup(<ConfirmationPanel tools={[]} taskId="T-1" />)
    expect(html).toContain('写工具人工确认')
    expect(html).toContain('当前无可用写工具')
  })

  it('写工具人工确认面板：两步流程（签发 → 单次执行），无身份/确认字段输入', () => {
    const tool = {
      name: 'bid.task.create', description: '创建任务', permission: 'task.write',
      risk: 'write' as const, requires_task_scope: true, input_schema: {},
    }
    const html = renderToStaticMarkup(<ConfirmationPanel tools={[tool]} taskId="T-1" />)
    expect(html).toContain('bid.task.create')
    expect(html).toContain('① 签发确认凭据')
    expect(html).toContain('② 确认执行（单次）')
    expect(html).toContain('不可改写')
    expect(html).not.toContain('name="principal_id"')
    expect(html).not.toContain('name="confirmation_ref"')
    expect(html).not.toContain('name="tenant_id"')
  })
})
