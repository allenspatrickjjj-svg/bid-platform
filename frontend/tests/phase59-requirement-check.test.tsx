import { describe, expect, it } from 'vitest'
import PageSrc from '../src/pages/TenderCenter.tsx?raw'
import ApiSrc from '../src/api.js?raw'

// 注意：本文件是 .tsx/.ts 测试，会被 `tsc --noEmit` 纳入检查，CI 干净
// npm ci 无 @types/node，因此严禁 import 'node:fs' 等。tc-* 类是否在
// styles.css 定义、页面是否零内联，由 design-system.test.js 对 TenderCenter
// （prefix 'tc-', allowInline 0）的收敛守卫统一兜底。
const PAGE = PageSrc as unknown as string
const API = ApiSrc as unknown as string

describe('Phase 59 — 废标自查项「人工核对闭环」前端契约', () => {
  it('api 层提供 PATCH 核对封装，打到 /check 且只传 check_status（不伪造核对人/时间）', () => {
    expect(API).toContain('setTenderRequirementCheck')
    expect(API).toMatch(/requirements\/\$\{requirementId\}\/check/)
    expect(API).toMatch(/method:\s*'PATCH'/)
    expect(API).toContain('check_status: checkStatus')
    // 前端不发送 checked_by / checked_at（一律服务端派生）
    const fnBlock = API.match(/setTenderRequirementCheck[\s\S]{0,360}/)?.[0] || ''
    expect(fnBlock).not.toContain('checked_by')
    expect(fnBlock).not.toContain('checked_at')
  })

  it('TenderRequirement 接口含核对三字段', () => {
    expect(PAGE).toMatch(/check_status\?:\s*string\s*\|\s*null/)
    expect(PAGE).toContain('checked_by?: string | null')
    expect(PAGE).toContain('checked_at?: string | null')
  })

  it('行内人工核对 handler 调 PATCH 封装并刷新，状态同值不重复提交', () => {
    expect(PAGE).toContain('setAbolishCheck')
    expect(PAGE).toContain('api.setTenderRequirementCheck(detailId, r.id, checkStatus)')
    expect(PAGE).toMatch(/\(r\.check_status \|\| 'unchecked'\) === checkStatus/)
  })

  it('提供满足/不满足/未核三态人工按钮，仅自查项区块出现', () => {
    expect(PAGE).toContain("['satisfied', 'unsatisfied', 'unchecked'] as const")
    expect(PAGE).toContain('aria-pressed={st === opt}')
    expect(PAGE).toContain('tc-check-btn')
    expect(PAGE).toContain('人工核对')
  })

  it('展示核对进度与未决/不满足红色提醒，并声明仅提示不自动判定废标', () => {
    expect(PAGE).toContain('abolishPending')
    expect(PAGE).toContain('abolishUnsatisfied')
    expect(PAGE).toContain('条废标/否决条款尚未核对')
    expect(PAGE).toContain('核对为「不满足」')
    expect(PAGE).toContain('系统仅提示，不自动判定废标')
  })

  it('展示状态中文标签 + 服务端返回的核对人/时间血缘', () => {
    expect(PAGE).toContain("unchecked: '未核'")
    expect(PAGE).toContain("satisfied: '满足'")
    expect(PAGE).toContain("unsatisfied: '不满足'")
    expect(PAGE).toMatch(/核对：\{checkedMeta\}/)
  })

  it('核对状态归一化：null/缺省/未知值回落 unchecked', () => {
    expect(PAGE).toContain("s === 'satisfied' || s === 'unsatisfied'")
  })

  it('自查区块仍零内联样式（tc-* 定义由 design-system 守卫校验）', () => {
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })
})
