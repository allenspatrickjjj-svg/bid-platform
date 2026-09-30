/**
 * 006D-R — CommanderWorkspace 渲染测试（renderToStaticMarkup，node 环境，effect 不触发）。
 * 校验：四个板块骨架齐全、loading 态渲染、无伪造 AI 进度/在线/成本/ready、无通用命令执行按钮、
 * readOnly 变体不开放提交。
 */
import { describe, it, expect } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { createElement as h } from 'react'
import CommanderWorkspace from './CommanderWorkspace'

function renderAt(path: string, props: { readOnly?: boolean } = {}) {
  return renderToStaticMarkup(
    h(
      MemoryRouter,
      { initialEntries: [path] },
      h(
        Routes,
        null,
        h(Route, { path: '/projects/:projectId/commander', element: h(CommanderWorkspace, props) }),
      ),
    ),
  )
}

describe('CommanderWorkspace 渲染结构', () => {
  const html = renderAt('/projects/7/commander')

  it('四个板块骨架齐全', () => {
    expect(html).toContain('作战态势（SITUATION）')
    expect(html).toContain('关注事项（ATTENTION）')
    expect(html).toContain('下一步行动（NEXT ACTIONS）')
    expect(html).toContain('分析建议（ADVISORY）')
  })

  it('loading 态渲染（未触发 effect，展示加载态）', () => {
    expect(html).toContain('加载中')
  })

  it('C: projectId 从 canonical 路由参数动态读取（非硬编码）', () => {
    // renderAt 挂载于 /projects/7/commander，页面应呈现动态 projectId「7」。
    expect(html).toContain('项目 #7')
  })

  it('D/E: 页面不残留 legacy singular Commander 路由（/project/1/commander 或 /project/:id/commander）', () => {
    expect(html).not.toContain('/project/1/commander')
    expect(html).not.toContain('/project/:id/commander')
  })

  it('不含任何伪造语义：AI 进度 / 伪造在线指示 / 伪造 Token 成本 / ready', () => {
    // 注意：诚实披露文案会明确「不伪造 AI 进度、在线状态、Token 成本」——此处断言的是
    // **真正的伪造指示**（如进度条、已就绪、最终分），而非对上述概念的提及。
    const forbidden = [
      'AI 生成中', '执行进度', '进度条', '已就绪', '最终分', '成功率',
      '在线 ●', '状态：在线', 'Token 已消耗', '实时生成',
    ]
    for (const f of forbidden) {
      expect(html, `不应出现伪造标记：${f}`).not.toContain(f)
    }
  })

  it('无通用命令执行按钮（仅 advisory 提交控制）', () => {
    expect(html).toContain('请求分析建议')
    expect(html).not.toContain('立即执行')
    expect(html).not.toContain('执行命令')
    expect(html).not.toContain('/commands/')
  })

  it('明确声明只读投影 + 不建第二 AI 权威（诚实披露）', () => {
    expect(html).toContain('只读作战投影')
    expect(html).toContain('不建第二 AI 权威')
    expect(html).toContain('不伪造成 ready')
  })
})

describe('CommanderWorkspace readOnly 变体', () => {
  const html = renderAt('/projects/7/commander', { readOnly: true })
  it('不开放提交（无「请求分析建议」按钮）', () => {
    expect(html).toContain('只读 / 归档项目，不开放分析建议提交')
    expect(html).not.toContain('请求分析建议')
  })
})
