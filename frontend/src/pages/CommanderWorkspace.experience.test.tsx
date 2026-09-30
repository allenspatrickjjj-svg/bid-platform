/**
 * 006E-R — CommanderWorkspace 三体验模式（HOME / INTAKE / ANALYSIS）渲染测试。
 * renderToStaticMarkup（node 环境，effect 不触发）：校验视图默认 HOME、项目级作用域、
 * 动态 projectId、INTAKE/ANALYSIS 仅导航到既有权威工作台（不建第二权威）、无伪造
 * 完整度 / 评分 / 自动确认、advisory 仍仅经 advisory-runs、unknown view 安全回退 home。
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

describe('006E HOME 默认体验', () => {
  const html = renderAt('/projects/7/commander')

  it('HOME 为默认视图：四板块骨架齐全', () => {
    expect(html).toContain('作战态势（SITUATION）')
    expect(html).toContain('关注事项（ATTENTION）')
    expect(html).toContain('下一步行动（NEXT ACTIONS）')
    expect(html).toContain('分析建议（ADVISORY）')
  })

  it('HOME 项目头呈现 投标截止 / 里程碑 字段', () => {
    expect(html).toContain('投标截止')
    expect(html).toContain('里程碑')
    expect(html).toContain('项目指挥入口（HOME）')
  })

  it('模式切换器存在（作战主页 / 资料入口 / 分析中心）', () => {
    expect(html).toContain('作战主页')
    expect(html).toContain('资料入口')
    expect(html).toContain('分析中心')
  })

  it('C: projectId 从 canonical 路由参数动态读取（非硬编码）', () => {
    expect(html).toContain('项目 #7')
  })
})

describe('006E INTAKE 资料入口（仅导航，不建第二权威）', () => {
  const html = renderAt('/projects/7/commander?view=intake')

  it('INTAKE 视图呈现', () => {
    expect(html).toContain('资料入口（INTAKE）')
  })

  it('导航到既有权威工作台（招标中心 / 资料中心 / 标书解析）', () => {
    expect(html).toContain('招标中心')
    expect(html).toContain('资料中心')
    expect(html).toContain('标书解析')
    expect(html).toContain('href="/tenders"')
    expect(html).toContain('href="/documents"')
    expect(html).toContain('href="/biddoc"')
  })

  it('不建第二资料权威：不展示伪造完整度 / 解析状态', () => {
    const forbidden = ['已完成', '已解析', '已准备就绪', '完整度', '完成度']
    for (const f of forbidden) {
      expect(html, `不应出现伪造标记：${f}`).not.toContain(f)
    }
  })

  it('D/E: 无 /project/1 与 legacy singular Commander 路由', () => {
    expect(html).not.toContain('/project/1')
    expect(html).not.toContain('/project/:id/commander')
  })

  it('项目级作用域：动态 projectId 保留', () => {
    expect(html).toContain('项目 #7')
  })
})

describe('006E ANALYSIS 分析中心（连接既有权威，不持有分析权威）', () => {
  const html = renderAt('/projects/7/commander?view=analysis')

  it('ANALYSIS 视图呈现', () => {
    expect(html).toContain('分析中心（ANALYSIS）')
  })

  it('导航到既有 Tender Analysis 权威（商务 / 技术 / 价格）', () => {
    expect(html).toContain('商务分析')
    expect(html).toContain('技术分析')
    expect(html).toContain('价格分析')
    expect(html).toContain('href="/analysis/business"')
    expect(html).toContain('href="/analysis/technical"')
    expect(html).toContain('href="/analysis/price"')
  })

  it('无伪造评分 / 自动确认 / 通用执行', () => {
    const forbidden = ['最终分', '自动确认', '立即执行', '执行命令', '分数', '评分结果']
    for (const f of forbidden) {
      expect(html, `不应出现伪造标记：${f}`).not.toContain(f)
    }
  })

  it('advisory 仍仅经 advisory-runs：映射 analysis.suggest，不暴露 task_type', () => {
    expect(html).toContain('analysis.suggest')
    expect(html).toContain('请求分析建议')
    expect(html).not.toContain('/commands/')
  })

  it('D/E: 无 /project/1 与 legacy singular Commander 路由', () => {
    expect(html).not.toContain('/project/1')
    expect(html).not.toContain('/project/:id/commander')
  })

  it('项目级作用域：动态 projectId 保留', () => {
    expect(html).toContain('项目 #7')
  })
})

describe('006E 视图切换安全回退', () => {
  it('未知 view 值安全回退 HOME（不崩溃、不暴露全局 Commander）', () => {
    const html = renderAt('/projects/7/commander?view=garbage')
    expect(html).toContain('作战态势（SITUATION）')
    expect(html).not.toContain('资料入口（INTAKE）')
    expect(html).not.toContain('分析中心（ANALYSIS）')
  })

  it('HOME 默认（无 query）即显示四板块', () => {
    const html = renderAt('/projects/7/commander')
    expect(html).toContain('作战态势（SITUATION）')
    expect(html).toContain('分析建议（ADVISORY）')
  })
})

describe('006E readOnly 变体（ANALYSIS 亦禁用 advisory）', () => {
  const html = renderAt('/projects/7/commander?view=analysis', { readOnly: true })
  it('ANALYSIS 下 advisory 不开放提交', () => {
    expect(html).toContain('只读 / 归档项目，不开放分析建议提交')
    expect(html).not.toContain('请求分析建议')
  })
})
