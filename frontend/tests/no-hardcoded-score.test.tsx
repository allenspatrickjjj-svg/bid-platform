/// <reference types="vite/client" />
import { describe, expect, it } from 'vitest'

// Phase 29 RC — 不得向用户展示伪造业务评分/AI 建议。
// 守卫：选型/驾驶舱源码中禁止出现「固定数字评分公式」与「写死的 AI 评分/建议文案」；
// 无正式数据源时必须展示「待评估」占位。
// 说明：使用 Vite 的 import.meta.glob 读取源码，避免 node:fs/node:path/__dirname，
// 以通过 CI 的 tsc --noEmit（frontend tsconfig 未启用 @types/node）。
const sources = import.meta.glob('../src/pages/*.tsx', {
  as: 'raw',
  eager: true,
}) as Record<string, string>

const page = (name: string): string => {
  const key = `../src/pages/${name}`
  const src = sources[key]
  if (typeof src !== 'string') throw new Error(`missing page source: ${key}`)
  return src
}

const selection = page('SelectionCenter.tsx')
const dashboard = page('ProjectDashboard.tsx')

// 伪造评分的典型模式：数字字面量参与评分计算、写死的百分比/分数文案。
const FORGED_PATTERNS: [RegExp, string][] = [
  [/75\s*\+\s*\(.*compared_count/, '固定公式 75 + compared_count*4'],
  [/compared_count\s*\*\s*4/, 'compared_count*4 伪造评分'],
  [/评分预计\s*\d/, '写死「评分预计 N 分」'],
  [/预计可提升至\s*\d/, '写死「提升至 N 分」'],
  [/响应仅\s*\d+%/, '写死「响应仅 N%」'],
  [/毛利降至\s*\d/, '写死「毛利降至 N%」'],
  [/指标满足、供货稳定/, '写死选型理由文案'],
]

describe('V1.1 RC — 无伪造业务评分 / AI 建议（数据源缺失即「待评估」）', () => {
  it('SelectionCenter 不含任何固定评分公式或写死评分文案', () => {
    for (const [re, label] of FORGED_PATTERNS) {
      expect(re.test(selection), `SelectionCenter 命中伪造评分: ${label}`).toBe(false)
    }
  })

  it('SelectionCenter 评分缺失时展示「待评估」而非固定数字', () => {
    expect(selection).toContain('待评估')
    // 评分列不再输出 compared_count 派生数字
    expect(selection).not.toMatch(/75\s*\+/)
  })

  it('SelectionCenter 权重面板不再展示写死的百分比权重模型', () => {
    expect(selection).not.toContain('WEIGHTS')
    expect(selection).not.toMatch(/技术 30% \+ 功能 20%/)
  })

  it('ProjectDashboard AI 作战建议不含写死评分/建议，缺失即「待评估」', () => {
    for (const [re, label] of FORGED_PATTERNS) {
      expect(re.test(dashboard), `ProjectDashboard 命中伪造内容: ${label}`).toBe(false)
    }
    expect(dashboard).toContain('待评估')
    expect(dashboard).not.toContain('套用模板 →')
    expect(dashboard).not.toContain('模拟测算 →')
  })

  it('两页均显式标注评分/建议数据源未接入（可追溯到 V1.2）', () => {
    expect(selection).toContain('数据源')
    expect(dashboard).toContain('数据源')
  })
})
