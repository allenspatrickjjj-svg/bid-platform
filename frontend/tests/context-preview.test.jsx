// Phase 37.2.1 — Context Preview 展示组件渲染测试（react-dom/server，无 jsdom）。
// 验证：READY/BLOCKED 真实渲染、required/missing/warnings 展示、且不泄露
// raw prompt / secret / api_key / token（指令十三/十六）。
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import ContextPreviewPanel from '../src/components/ContextPreviewPanel.jsx'

const READY_PREVIEW = {
  task_type: 'scoring.coverage_check',
  business_domain: 'Scoring',
  execution_mode: 'PLATFORM_AI',
  business_target: { score_card_id: 'RESOLVED' },
  context_readiness: 'READY',
  included_categories: ['scoring_criteria'],
  required_inputs_status: { score_card_id: 'RESOLVED' },
  authoritative_sources: [
    {
      category: 'scoring_criteria', included: true, required: true,
      authority_status: 'AUTHORITATIVE', source_provenance: 'scoring.list_score_items',
      source_version: '3', source_count: 9, note: '评分卡：主卡（9 个 BizScoreItem）',
    },
  ],
  missing_required: [],
  warnings: ['以下类别本任务不需要，未纳入上下文（最小必要原则）：locked_pricing'],
  formal_target: null,
  preview_note: '本预览仅说明本次 AI 将获得的信息类别与范围（不含 prompt / 密钥 / 内部任务包），且为只读，不产生任何执行任务。',
}

const BLOCKED_PREVIEW = {
  ...READY_PREVIEW,
  context_readiness: 'BLOCKED',
  included_categories: [],
  authoritative_sources: [
    {
      category: 'confirmed_analysis', included: false, required: true,
      authority_status: 'MISSING', source_provenance: 'analysis_service.current_confirmed',
      source_version: null, source_count: 0,
      note: '无 current CONFIRMED AnalysisVersion（DRAFT/REVIEWING 不冒充正式分析）',
    },
  ],
  missing_required: [
    { input: 'tender_id', category: 'confirmed_analysis', reason: '缺少 current CONFIRMED AnalysisVersion（正式分析输入）' },
  ],
  warnings: ['存在缺失的必要正式输入，Context Readiness=BLOCKED；AI 不会收到替代性的非正式数据（fail closed）。'],
}

describe('ContextPreviewPanel（Phase 37.2.1）', () => {
  it('READY：渲染 readiness / 类别 / 来源 authority / 版本', () => {
    const html = renderToStaticMarkup(<ContextPreviewPanel preview={READY_PREVIEW} />)
    expect(html).toContain('READY')
    expect(html).toContain('scoring.coverage_check')
    expect(html).toContain('PLATFORM_AI')
    expect(html).toContain('scoring_criteria')
    expect(html).toContain('AUTHORITATIVE')
    expect(html).toContain('版本 3')
  })

  it('BLOCKED：真实渲染 BLOCKED + missing required（指令十四，不 fake READY）', () => {
    const html = renderToStaticMarkup(<ContextPreviewPanel preview={BLOCKED_PREVIEW} />)
    expect(html).toContain('BLOCKED')
    expect(html).toContain('缺失的必要正式输入')
    expect(html).toContain('confirmed_analysis')
    expect(html).toContain('current CONFIRMED AnalysisVersion')
  })

  it('warnings 真实渲染', () => {
    const html = renderToStaticMarkup(<ContextPreviewPanel preview={BLOCKED_PREVIEW} />)
    expect(html).toContain('BLOCKED')
    expect(html).toContain('fail closed')
  })

  it('不渲染 raw prompt / secret / api_key / token（指令十三/十六）', () => {
    const html = renderToStaticMarkup(<ContextPreviewPanel preview={READY_PREVIEW} />).toLowerCase()
    for (const bad of ['system_prompt', 'api_key', 'provider_secret', 'raw_sql', 'password', 'select * from']) {
      expect(html).not.toContain(bad)
    }
  })

  it('空 preview → 空态', () => {
    expect(renderToStaticMarkup(<ContextPreviewPanel preview={null} />)).toContain('尚未生成上下文预览')
  })
})
