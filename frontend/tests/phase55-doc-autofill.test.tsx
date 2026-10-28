import { describe, expect, it } from 'vitest'
import ApiJs from '../src/api.js?raw'
import ApiDts from '../src/api.d.ts?raw'
import PageSrc from '../src/pages/BidDocAnalysis.tsx?raw'

const API = ApiJs as unknown as string
const DTS = ApiDts as unknown as string
const PAGE = PageSrc as unknown as string

describe('Phase 55 — 招标文件解析「一键分发自动填充」前端契约', () => {
  it('api 封装指向 POST /api/v11/doc-autofill 且注入 tenant_id', () => {
    expect(API).toContain('distributeDocAutofill')
    expect(API).toContain('/api/v11/doc-autofill')
    expect(API).toMatch(/distributeDocAutofill[\s\S]{0,200}tenant_id:\s*defaultTenant\(\)/)
  })

  it('类型契约：七区段枚举 + 分发请求/结果结构齐备', () => {
    expect(DTS).toContain("type DocAutofillSectionKey = 'basic' | 'score' | 'abolishments' | 'tasks' | 'inquiries' | 'letters' | 'milestones'")
    expect(DTS).toContain('interface DocAutofillRequest')
    expect(DTS).toContain('allow_simulated?: boolean')
    expect(DTS).toContain('interface DocAutofillResult')
    expect(DTS).toContain('sections: Record<DocAutofillSectionKey, DocAutofillSectionResult>')
    expect(DTS).toContain('distributeDocAutofill(payload: DocAutofillRequest)')
  })

  it('页面声明全部七个可分发区段，且默认勾选与 openFillModal 勾选一致含 abolishments/letters', () => {
    for (const key of ['basic', 'score', 'abolishments', 'tasks', 'inquiries', 'letters', 'milestones']) {
      expect(PAGE).toContain(`key: '${key}'`)
    }
    // 初始 state 与 openFillModal 两处勾选数组都必须是七区段（防止弹窗打开时被硬编码旧数组覆盖）
    const selectedArrays = PAGE.match(/\['basic'[^]*?'milestones'\]/g) || []
    expect(selectedArrays.length).toBeGreaterThanOrEqual(2)
    for (const arr of selectedArrays) {
      expect(arr).toContain("'abolishments'")
      expect(arr).toContain("'letters'")
    }
    // 旧的「评分落库已收敛」直写提示与 legacy apply 应已移除
    expect(PAGE).not.toContain('评分落库已收敛至')
    expect(PAGE).not.toContain('createProjectFromDoc')
  })

  it('页面以人工确认弹窗驱动（Modal + 勾选 + 确认按钮），非静默落库', () => {
    expect(PAGE).toContain('一键分发自动填充')
    expect(PAGE).toContain('openFillModal')
    expect(PAGE).toContain('submitAutofill')
    expect(PAGE).toContain('确认填充所选区段')
    expect(PAGE).toContain('api.distributeDocAutofill(')
    // 必须传勾选的 sections
    expect(PAGE).toContain('sections: fillSections')
  })

  it('simulated（示例）结果有显著二次确认，未勾选不落库', () => {
    expect(PAGE).toContain("engine === 'simulated'")
    expect(PAGE).toContain('SIMULATED_PARSE_REQUIRES_CONFIRM')
    // 前端在未勾选时即拦截
    expect(PAGE).toContain('isSimulated && !allowSimulated')
    expect(PAGE).toContain('规则化模拟')
  })

  it('结果明细展示各区段 created/skipped/note，且写入被表述为草稿/待办', () => {
    expect(PAGE).toContain('bda-fill-result-item')
    expect(PAGE).toContain('sec.note')
    expect(PAGE).toContain('草稿')
    expect(PAGE).toContain('不自动批准')
  })

  it('废标/否决条款区段消费 abolishments，且明示仅自查、不自动判定废标', () => {
    expect(PAGE).toContain("key: 'abolishments'")
    expect(PAGE).toContain('r.abolishments.length')
    expect(PAGE).toMatch(/废标[\s\S]{0,40}自查[\s\S]{0,40}不自动判定废标/)
  })

  it('letters 区段由疑问点在澄清函工作台建空正文 DRAFT，明示不自动起草/发函', () => {
    expect(PAGE).toContain("key: 'letters'")
    // 与 inquiries 同源于疑问点 risks
    expect(PAGE).toContain("title: '正式澄清函草稿'")
    expect(PAGE).toMatch(/澄清函工作台[\s\S]{0,30}空正文 DRAFT[\s\S]{0,20}不自动起草\/发函/)
  })

  it('零内联：新增 UI 统一走 bda-fill* 语义类（CSS 定义存在性由 design-system 门禁校验）', () => {
    for (const cls of [
      'bda-fill-intro', 'bda-fill-chip', 'bda-fill-primary', 'bda-fill-modal',
      'bda-fill-warn', 'bda-fill-section', 'bda-fill-sim-confirm', 'bda-fill-result-item',
    ]) {
      expect(PAGE).toContain(cls)
    }
    // 新增 JSX 不引入内联样式（BidDocAnalysis 在 CONVERGED 零内联清单，门禁亦强制）
    expect(PAGE).not.toMatch(/style=\{\{/)
  })
})
