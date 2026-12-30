import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import RetrospectiveCenterSrc from '../src/pages/RetrospectiveCenter.tsx?raw'
import RetrospectiveCenter from '../src/pages/RetrospectiveCenter'

const SRC = RetrospectiveCenterSrc as unknown as string

// 截出案例中心面板源码，用于单独断言其只读面（不得出现任何写接口）
const CASE_SRC = SRC.slice(SRC.indexOf('function CaseCenterPanel'), SRC.indexOf('function RetroPanel'))
const RETRO_SRC = SRC.slice(SRC.indexOf('function RetroPanel'))

describe('REPAIR-24 — 结构化复盘面板（REPAIR-24 + 47A-08 案例中心接入）', () => {
  it('两个面板已挂载到页面，且数据来自真实复盘/案例接口', () => {
    expect(SRC).toContain('<RetroPanel tenders={tenders} />')
    expect(SRC).toContain('<CaseCenterPanel />')
    expect(RETRO_SRC).toContain("api.listRetrospectives('?limit=50')")
    expect(RETRO_SRC).toContain('api.getRetrospective(')
    expect(RETRO_SRC).toContain("api.createRetrospective({ tender_id: Number(tenderId), outcome: 'unknown' })")
    expect(RETRO_SRC).toContain('api.patchRetrospective(')
    expect(RETRO_SRC).toContain('api.addRetroFinding(')
    expect(RETRO_SRC).toContain('api.submitRetrospective(')
    expect(RETRO_SRC).toContain('api.confirmRetrospective(')
    expect(RETRO_SRC).toContain('api.rejectRetrospective(')
    expect(RETRO_SRC).toContain('api.depositRetrospective(')
  })

  it('状态机门控：只有 DRAFT/REJECTED 可编辑与提交，不进 CONFIRMED 不沉淀', () => {
    expect(RETRO_SRC).toContain("const editable = cur && (cur.status === 'DRAFT' || cur.status === 'REJECTED')")
    // 新增条目/结果修改区与「提交审核」都包在 editable 内
    expect(RETRO_SRC).toContain('{editable && (')
    expect(RETRO_SRC.indexOf('{editable && (')).toBeLessThan(RETRO_SRC.indexOf('data-testid="retro-outcome"'))
    expect(RETRO_SRC.indexOf('{editable && (')).toBeLessThan(RETRO_SRC.indexOf('data-testid="retro-add"'))
    const submitBlock = RETRO_SRC.slice(RETRO_SRC.indexOf('data-testid="retro-submit"') - 120)
    expect(submitBlock).toContain('{editable && (')
    // 人工确认/驳回仅在 PENDING_REVIEW 暴露；沉淀仅在 CONFIRMED 且未 DEPOSITED 暴露
    expect(RETRO_SRC).toContain("{cur.status === 'PENDING_REVIEW' && (")
    expect(RETRO_SRC).toContain("{cur.status === 'CONFIRMED' && cur.knowledge_status !== 'DEPOSITED' && (")
    expect(RETRO_SRC).toContain('data-testid="retro-confirm"')
    expect(RETRO_SRC).toContain('data-testid="retro-reject"')
    expect(RETRO_SRC).toContain("window.prompt('驳回原因（必填）')")
    expect(RETRO_SRC).toContain('api.rejectRetrospective(cur.id, reason)')
    expect(RETRO_SRC).toContain('data-testid="retro-deposit"')
    expect(RETRO_SRC).toContain("cur.knowledge_status === 'DEPOSITED' && <Tag tone=\"green\">已沉淀到经验库</Tag>")
    // 从未直接写 CONFIRMED / 直接调 confirm 之外的状态跃迁
    expect(RETRO_SRC).not.toContain("status: 'CONFIRMED'")
    expect(RETRO_SRC).not.toContain('status: "CONFIRMED"')
  })

  it('沉淀回写案例标签：deposit 返回 case_kind/case_id 才渲染，成功/失败分流', () => {
    expect(RETRO_SRC).toContain('const r = (await api.depositRetrospective(cur.id)) as unknown as')
    expect(RETRO_SRC).toContain('if (r?.case_id) setCaseInfo({ kind: String(r.case_kind), id: Number(r.case_id) })')
    expect(RETRO_SRC).toContain("{caseInfo.kind === 'success' ? '成功案例' : '失败案例'} #{caseInfo.id}")
    expect(RETRO_SRC).toContain("tone={caseInfo.kind === 'success' ? 'green' : 'red'}")
  })

  it('案例中心为只读读取面：仅 listCases/getCase，空态说明未确认/未确定不生成案例', () => {
    expect(CASE_SRC).toContain('api.listCases(q)')
    expect(CASE_SRC).toContain('api.getCase(row.kind, row.case_id)')
    for (const writeApi of ['createRetrospective', 'patchRetrospective', 'addRetroFinding',
      'submitRetrospective', 'confirmRetrospective', 'rejectRetrospective', 'depositRetrospective']) {
      expect(CASE_SRC, `案例中心不应调用写接口 ${writeApi}`).not.toContain(writeApi)
    }
    expect(CASE_SRC).toContain("const q = `?limit=50${k ? `&kind=${k}` : ''}`")
    expect(CASE_SRC).toContain('data-testid={`case-filter-${v || \'all\'}`}')
    expect(CASE_SRC).toContain("['', '全部'], ['success', '成功案例'], ['failure', '失败案例']")
    expect(CASE_SRC).toContain('data-testid="case-table"')
    expect(CASE_SRC).toContain('data-testid="case-detail"')
    expect(CASE_SRC).toContain('暂无案例。已确认复盘沉淀后，中标生成成功案例、未中标/废标/弃标生成失败案例；结果未确定的复盘不生成案例。')
    expect(CASE_SRC).toContain('从左侧选择一条案例查看详情')
  })

  it('语义标签完整（结果/条目类型），不凭空造值：缺失显示 —', () => {
    for (const label of ["won: '中标'", "lost: '未中标'", "invalid: '废标'", "abandoned: '弃标'", "unknown: '未确定'"]) {
      expect(SRC, `缺少结果标签 ${label}`).toContain(label)
    }
    for (const label of ["success: '成功经验'", "failure: '失败原因'", "risk: '问题与风险'", "improvement: '改进措施'"]) {
      expect(SRC, `缺少条目标签 ${label}`).toContain(label)
    }
    expect(CASE_SRC).toContain("c.kind === 'success' ? '成功' : '失败'")
    expect(CASE_SRC).toContain("cur.kind === 'success' ? '成功案例' : '失败案例'")
    expect(RETRO_SRC).toContain("r.knowledge_status === 'DEPOSITED' ? '已沉淀' : '—'")
    expect(SRC).toContain('DRAFT → 待审 → 已确认 → 已沉淀')
  })

  it('样式：rc-* 语义类，内联 style 清零（设计系统守卫要求 allowInline=0）', () => {
    for (const cls of ['rc-mt8', 'rc-finding', 'rc-err', 'rc-tools-tight', 'rc-input', 'rc-tools-top']) {
      expect(SRC, `未使用语义类 ${cls}`).toContain(cls)
    }
    expect((SRC.match(/style=\{\{/g) || []).length).toBe(0)
  })

  it('SSR：模块可加载，标题与两个面板占位可渲染（不触发副作用）', () => {
    const html = renderToStaticMarkup(<RetrospectiveCenter />)
    expect(html).toContain('飞轮复盘与知识回流')
    expect(html).toContain('结构化复盘')
    expect(html).toContain('案例中心')
    expect(html).toContain('尚无复盘记录')
    expect(html).toContain('从左侧选择一条复盘查看详情')
  })
})
