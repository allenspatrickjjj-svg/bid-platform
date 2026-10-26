import { describe, expect, it } from 'vitest'
import ApiJs from '../src/api.js?raw'
import ApiDts from '../src/api.d.ts?raw'
import ObsSrc from '../src/pages/Observability.tsx?raw'

const API = ApiJs as unknown as string
const DTS = ApiDts as unknown as string
const OBS = ObsSrc as unknown as string

describe('Phase 54 / D-03 — AI 决策分歧率报表（只读审计聚合）', () => {
  it('api 封装指向只读 GET 报表端点（带 tenant_id 与可选 project_id）', () => {
    expect(API).toContain('getDecisionVetoReport')
    expect(API).toContain('/api/v11/decision-veto-report')
    // 只读：不得出现对该路径的 POST
    expect(API).not.toMatch(/decision-veto-report['"`][\s\S]{0,80}method:\s*['"`]POST/)
  })

  it('类型契约：veto_rate 可为 null（分母 0 不伪造 0%）', () => {
    expect(DTS).toContain('interface DecisionVetoReport')
    expect(DTS).toMatch(/veto_rate:\s*number\s*\|\s*null/)
    expect(DTS).toContain('getDecisionVetoReport(')
  })

  it('Observability 审计 tab 懒加载报表并展示四指标 + 分歧事件 + 口径说明', () => {
    expect(OBS).toContain('api.getDecisionVetoReport(')
    expect(OBS).toContain('vetoReport.suggestions')
    expect(OBS).toContain('vetoReport.referenced_decisions')
    expect(OBS).toContain('vetoReport.vetoes')
    expect(OBS).toContain('vetoReport.veto_rate')
    expect(OBS).toContain('vetoReport.veto_events.map')
    // 口径：分母只含引用了 AI 建议的决策；最终以人工决策为准
    expect(OBS).toContain('引用了 AI 建议的人工决策数')
    expect(OBS).toContain('最终投标与否以人工决策为准')
  })

  it('报表区零内联，统一 obv-veto* 语义类（定义存在性由 design-system obv- 前缀门禁校验）', () => {
    // 该 JSX 片段不引入任何 style={{}}（整页在 design-system CONVERGED 清单，零内联）
    for (const cls of ['obv-veto', 'obv-veto-h', 'obv-veto-stats', 'obv-veto-chip',
      'obv-veto-table', 'obv-veto-note']) {
      expect(OBS).toContain(cls)
    }
  })
})
