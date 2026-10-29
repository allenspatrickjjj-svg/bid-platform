// Phase 63 — 递交前人工把关（递交留痕面板投影 × prompt 前置提示）前端契约测试。
//
// 本文件为 .js（与 design-system.test.js / phase62 同）：需用 node:fs 实读
// TimelineWorkspace.tsx 源码与 styles.css，校验接线与「引用必先有定义」。
// .tsx 测试严禁 import node:*（npm ci 无 @types/node，tsc 必须干净）。
//
// 口径（与 src/abolition.ts 模块注释一致）：
// - 零新端点、零写、零迁移：只消费 Phase 60 既有只读端点
//   abolition_check_overview（api.d.ts 不新增任何 gate 契约）；
// - 仅提示、不阻断：登记封装/上传回执/最终递交的操作照常可用；
// - 严重度：不满足(risk) > 未核(pending) > 全清(clear)；无自查项不投影；
// - 无 summary / 403 降级 → 不渲染把关条、不加 prompt 提示。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { abolitionGatePromptNotice, abolitionGateView } from '../src/abolition'

const HERE = dirname(fileURLToPath(import.meta.url))
const PAGE = readFileSync(
  join(HERE, '..', 'src', 'pages', 'TimelineWorkspace.tsx'), 'utf8')
const CSS = readFileSync(join(HERE, '..', 'src', 'styles.css'), 'utf8')
const DTS = readFileSync(join(HERE, '..', 'src', 'api.d.ts'), 'utf8')

describe('Phase 63 — 递交前人工把关前端契约', () => {
  it('复用共享模块 ../abolition（与 TenderCenter 同口径，零重复实现）', () => {
    expect(PAGE).toMatch(
      /import \{\s*abolitionGatePromptNotice, abolitionGateView, type AbolitionGateView,\s*\} from '\.\.\/abolition'/,
    )
    // 页面不自行重写把关判定（口径漂移是治理红线）
    expect(PAGE).not.toContain('const abolitionGateView')
    expect(PAGE).not.toContain('function abolitionGateView')
  })

  it('概览独立加载 + 独立容错（403/失败置 null，不波及列表与里程碑链路）', () => {
    expect(PAGE).toMatch(
      /api\.getAbolitionCheckOverview\(defaultTenant\(\)\)\s*\.then\(setAbolishOverview\)\s*\.catch\(\(\) => setAbolishOverview\(null\)\)/,
    )
    // 概览加载是独立 effect（不并入 loadTenders / loadChain 的 Promise.all）
    expect(PAGE).toMatch(
      /useEffect\(\(\) => \{\s*api\.getAbolitionCheckOverview\(defaultTenant\(\)\)/,
    )
    // 无租户越权：随页面统一 defaultTenant()，不硬编码租户 id
    expect(PAGE).not.toMatch(/getAbolitionCheckOverview\(\d/)
  })

  it('按当前 tenderId 派生 summary → gate / gateNotice（纯派生，无额外请求）', () => {
    expect(PAGE).toMatch(/const abolishSummary = useMemo\(/)
    expect(PAGE).toMatch(
      /abolishOverview\?\.tenders\.find\(\(x\) => x\.tender_id === tenderId\)/,
    )
    expect(PAGE).toMatch(
      /const abolishGate = useMemo\(\(\) => abolitionGateView\(abolishSummary\), \[abolishSummary\]\)/,
    )
    expect(PAGE).toMatch(
      /const abolishGateNotice = useMemo\(\s*\(\) => abolitionGatePromptNotice\(abolishSummary\), \[abolishSummary\]\)/,
    )
  })

  it('把关条渲染在递交留痕面板 toolbar 之上；无 gate 不渲染（零打扰）', () => {
    // gate 为 null（无 summary / 无自查项 / 403 降级）→ 整条不出现
    expect(PAGE).toMatch(/\{gate && \(/)
    expect(PAGE).toMatch(
      /\{gate && \(\s*<div className=\{lgGateCls\(gate\.cls\)\} role="note">/,
    )
    // 主文案 + 截止后缀（仅临期时 deadline 非 null）
    expect(PAGE).toMatch(/<span>\{gate\.text\}<\/span>/)
    expect(PAGE).toMatch(
      /\{gate\.deadline && <span className="lg-abol-gate-dl">（\{gate\.deadline\}）<\/span>\}/,
    )
  })

  it('props 下传 LogisticsSection（tenderId / gate / gateNotice）', () => {
    expect(PAGE).toMatch(
      /<LogisticsSection\s+tenderId=\{tenderId\}\s+gate=\{abolishGate\}\s+gateNotice=\{abolishGateNotice\}\s+onChanged=/,
    )
    // LogisticsSection 形参含 gate / gateNotice（可选，缺省不渲染）
    expect(PAGE).toMatch(/tenderId, onChanged, gate, gateNotice,/)
    expect(PAGE).toMatch(/gate\?: AbolitionGateView \| null/)
    expect(PAGE).toMatch(/gateNotice\?: string \| null/)
  })

  it('prompt 前置提示仅三类递交窗口动作；opening（开标）不加', () => {
    expect(PAGE).toMatch(/const notice = recordType === 'opening' \? null : gateNotice/)
    expect(PAGE).toMatch(
      /const asked = window\.prompt\(notice \? `\$\{notice\}\\n\$\{basePrompt\}` : basePrompt, ''\)/,
    )
    // 原有四类 prompt 基文案原样保留（行为零变化，E2E 依赖）
    expect(PAGE).toContain('封装：填写承运方或经办人（留痕证据）')
    expect(PAGE).toContain('电子上传：填写回执编号')
    expect(PAGE).toContain('最终递交：填写回执编号（现场递交可填“现场”）')
    expect(PAGE).toContain('开标：填写开标地点')
  })

  it('类名收集安全：动态修饰类走辅助函数，静态 dl 类直接字面量', () => {
    expect(PAGE).toMatch(/const lgGateCls = \(cls: string\) => `lg-abol-gate \$\{cls\}`/)
    // JSX 不得内联模板字符串 className（design-system 收集正则会被 ${} 截断）
    expect(PAGE).not.toMatch(/className=\{`lg-abol-gate /)
    // 静态后缀类已定义（下方 CSS 断言闭环）
    expect(PAGE).toContain('className="lg-abol-gate-dl"')
  })

  it('新增语义类在 styles.css 中均有定义（含三态组合类）', () => {
    expect(CSS).toMatch(/\.lg-abol-gate\s*\{/)
    expect(CSS).toMatch(/\.lg-abol-gate\.is-risk\s*\{/)
    expect(CSS).toMatch(/\.lg-abol-gate\.is-pending\s*\{/)
    expect(CSS).toMatch(/\.lg-abol-gate\.is-clear\s*\{/)
    expect(CSS).toMatch(/\.lg-abol-gate-dl\s*\{/)
  })

  it('零新端点 / 零新契约：abolition 域只读 Phase 60 既有方法，api.d.ts 无 gate 字段', () => {
    const abolCalls = [...PAGE.matchAll(/api\.([A-Za-z]+)/g)]
      .map((m) => m[1])
      .filter((n) => /abolition/i.test(n))
    expect(new Set(abolCalls)).toEqual(new Set(['getAbolitionCheckOverview']))
    // 页面不得臆造 gate 专属新端点
    expect(PAGE).not.toMatch(/api\.\w*[Gg]ate/)
    // Phase 63 不扩展任何 HTTP 契约（复用 Phase 60/62 既有字段）
    expect(DTS).not.toMatch(/AbolitionGate/)
  })

  it('模块行为冒烟（全量分支见 src/abolition.test.ts）：三态 + 红线 + 零打扰', () => {
    const base = {
      tender_id: 1, tender_title: 't', total: 3, satisfied: 0, unsatisfied: 0,
      unchecked: 3, last_checked_at: null, bid_deadline: '2026-11-30 09:30',
      days_left: 10, pressure: 'normal',
    }
    const riskSummary = { ...base, unsatisfied: 1, unchecked: 2 }
    const risk = abolitionGateView(riskSummary)
    expect(risk?.cls).toBe('is-risk')
    expect(risk?.text).toContain('不阻断递交')
    const pending = abolitionGateView({ ...base, unsatisfied: 0, unchecked: 2, satisfied: 1 })
    expect(pending?.cls).toBe('is-pending')
    const clearSummary = { ...base, satisfied: 3, unchecked: 0, unsatisfied: 0 }
    const clear = abolitionGateView(clearSummary)
    expect(clear?.cls).toBe('is-clear')
    // 无 summary / 无自查项 → null（零打扰，不制造虚假安全感）
    expect(abolitionGateView(undefined)).toBeNull()
    expect(abolitionGateView({ ...base, total: 0, unchecked: 0, satisfied: 0 })).toBeNull()
    // 已全清 → 无 prompt 提示；risk → prompt 提示含红线
    expect(abolitionGatePromptNotice(clearSummary)).toBeNull()
    expect(abolitionGatePromptNotice(riskSummary)).toContain('⛔ 递交前人工把关')
  })

  it('TimelineWorkspace 零内联 style（design-system CONVERGED 双前缀注册的双保险）', () => {
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })

  it('招标下拉按后端 { tenant_id, count, items } 契约解析（防 Phase 38 形状错配回归）', () => {
    // /api/canonical/tenders 契约为 { tenant_id, count, items }（与
    // AnalysisCenter / SelectionWorkspace 同口径）；曾误按不存在的
    // data.tenders 解析导致招标下拉恒空、本页把关投影无从验证（E2E 实测复现）。
    expect(PAGE).toMatch(/data\.items \|\| data\.tenders \|\| \[\]/)
    expect(PAGE).not.toMatch(/Array\.isArray\(data\) \? data : \(data\.tenders \|\| \[\]\)/)
  })
})
