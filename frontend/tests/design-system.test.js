// Phase 13.4 — 设计系统一致性守卫。
// 目的：把「JS 侧令牌」与「styles.css 里的真实定义」钉在一起，
// 防止再次出现「页面引用了 CSS 中根本未定义的变量」（如 var(--ic-purple)）这类静默失效。
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  EMPTY_PADDING,
  EMPTY_PADDING_COMPACT,
  EMPTY_ROW_PADDING,
  EMPTY_ROW_PADDING_COMPACT,
  ICON_BG,
  KPI_DEFAULT_COLS,
  LOADING_TEXT,
  STAT_TONE,
} from '../src/theme'

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = resolve(HERE, '..', 'src')
const CSS = readFileSync(join(SRC, 'styles.css'), 'utf8')

function walk(dir) {
  const out = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...walk(full))
    else if (/\.(js|jsx|ts|tsx)$/.test(entry)) out.push(full)
  }
  return out
}

const FILES = walk(SRC)

describe('设计令牌取值', () => {
  it('KPI_DEFAULT_COLS 与 CSS .kpi-grid 的默认列数一致', () => {
    const m = CSS.match(/\.kpi-grid\s*\{[^}]*grid-template-columns:\s*repeat\((\d+),\s*1fr\)/)
    expect(m, '未能在 styles.css 中解析 .kpi-grid 默认列数').toBeTruthy()
    expect(KPI_DEFAULT_COLS).toBe(Number(m[1]))
  })

  it('EMPTY_PADDING 与 CSS .empty 的 padding 一致', () => {
    const m = CSS.match(/\.empty\s*\{[^}]*padding:\s*(\d+)px/)
    expect(m, '未能在 styles.css 中解析 .empty padding').toBeTruthy()
    expect(EMPTY_PADDING).toBe(Number(m[1]))
  })

  it('EMPTY_ROW_PADDING 与 CSS .empty-row 的 padding 一致', () => {
    const m = CSS.match(/\.empty-row\s*\{[^}]*padding:\s*(\d+)px/)
    expect(m, '未能在 styles.css 中解析 .empty-row padding').toBeTruthy()
    expect(EMPTY_ROW_PADDING).toBe(Number(m[1]))
    expect(EMPTY_ROW_PADDING_COMPACT).toBeLessThan(EMPTY_ROW_PADDING)
  })

  it('加载文案统一为「加载中…」', () => {
    expect(LOADING_TEXT).toBe('加载中…')
  })

  it('STAT_TONE 覆盖既有的 StatCard 语义色调', () => {
    expect(Object.keys(STAT_TONE).sort()).toEqual(['down', 'none', 'primary', 'up', 'warn'])
  })
})

describe('图标底色令牌 ICON_BG', () => {
  const defined = [...CSS.matchAll(/--ic-([a-z]+):/g)].map((m) => m[1]).sort()

  it('与 styles.css 中已定义的 --ic-* 一一对应（不多不少）', () => {
    expect(Object.keys(ICON_BG).sort()).toEqual(defined)
  })

  it('每一项都是合法的 var(--ic-*) 引用', () => {
    Object.values(ICON_BG).forEach((v) => {
      expect(v).toMatch(/^var\(--ic-[a-z]+\)$/)
    })
  })

  it('源码引用的每个 --ic-* 都在 styles.css 中有定义（防止静默失效）', () => {
    const definedSet = new Set(defined)
    const used = new Set()
    FILES.forEach((file) => {
      const text = readFileSync(file, 'utf8')
      ;[...text.matchAll(/var\(--ic-([a-z]+)\)/g)].forEach((m) => used.add(m[1]))
    })
    const missing = [...used].filter((u) => !definedSet.has(u))
    expect(missing, `引用了未定义的 --ic-* 变量: ${missing.join(', ')}`).toEqual([])
  })
})

describe('组件库采用度（防止新增组件无人使用）', () => {
  const srcText = () => FILES.map((f) => readFileSync(f, 'utf8')).join('\n')

  it('页面已无散写的 className="kpi-grid"（统一走 StatGrid）', () => {
    // 排除 components.jsx —— 那里是 StatGrid 自身的实现，含该 class 属正常
    const hits = FILES
      .filter((f) => !f.endsWith('components.jsx'))
      .filter((f) => /className="kpi-grid"/.test(readFileSync(f, 'utf8')))
      .map((f) => relative(SRC, f))
    expect(hits, `仍散写 kpi-grid 的文件: ${hits.join(', ')}`).toEqual([])
  })

  it('页面已无散写的 className="empty"（统一走 EmptyBlock）', () => {
    const hits = FILES
      .filter((f) => !f.endsWith('components.jsx'))
      .filter((f) => /className="empty"/.test(readFileSync(f, 'utf8')))
      .map((f) => relative(SRC, f))
    expect(hits, `仍散写 empty 的文件: ${hits.join(', ')}`).toEqual([])
  })

  it('components.jsx 内部除 EmptyBlock 实现外不再散写空态', () => {
    // components.jsx 是组件定义处，只允许 EmptyBlock 自身的 className="empty"（恰好 1 处）
    const text = readFileSync(join(SRC, 'components.jsx'), 'utf8')
    const hits = [...text.matchAll(/className="empty"/g)].length
    expect(hits, `components.jsx 中 className="empty" 出现 ${hits} 次，应只有 EmptyBlock 实现那 1 处`).toBe(1)
  })

  it('页面已无散写的 className="empty-row"（统一走 EmptyRow）', () => {
    const hits = FILES
      .filter((f) => !f.endsWith('components.jsx'))
      .filter((f) => /className="empty-row"/.test(readFileSync(f, 'utf8')))
      .map((f) => relative(SRC, f))
    expect(hits, `仍散写 empty-row 的文件: ${hits.join(', ')}`).toEqual([])
  })

  it('StatGrid / EmptyBlock / LoadingBlock 均被真实使用', () => {
    const text = srcText()
    ;['StatGrid', 'EmptyBlock', 'LoadingBlock', 'EmptyRow'].forEach((name) => {
      // 排除 components.jsx 自身（导出处）后仍需有使用点
      const uses = FILES.filter((f) =>
        f.endsWith('components.jsx') ? false : new RegExp(`<${name}[\\s/>]`).test(readFileSync(f, 'utf8')))
      expect(uses.length, `${name} 没有任何页面使用`).toBeGreaterThan(0)
    })
    expect(text).toBeTruthy()
  })
})

describe('内联样式收敛（V1.0-86 起，按页推进）', () => {
  // 已收敛页面清单：每完成一页就把 { 文件名, 语义类前缀 } 加进来，
  // 守卫自动校验「内联清零」+「引用的语义类均已定义」两件套。
  const CONVERGED = [
    { file: 'Assistant.tsx', prefix: 'as-' },
    { file: 'RetrospectiveCenter.tsx', prefix: 'rc-' },
    { file: 'EnterpriseCenter.tsx', prefix: 'ec-' },
    { file: 'LoginPage.tsx', prefix: 'lp-' },
    { file: 'ForceChangePassword.tsx', prefix: 'fcp-' },
    { file: 'AnalyticsCenter.tsx', prefix: 'ac-' },
    { file: 'DocumentsCenter.tsx', prefix: 'dc-' },
    { file: 'ResultsCenter.tsx', prefix: 're-' },
    { file: 'TemplatesCenter.tsx', prefix: 'tp-' },
    { file: 'AnalysisCenter.tsx', prefix: 'an-' },
    { file: 'PricingWorkspace.tsx', prefix: 'pr-' },
    { file: 'BidProjectCenter.tsx', prefix: 'bp-' },
    { file: 'ProjectCenter.tsx', prefix: 'pj-' },
    { file: 'KnowledgeBase.tsx', prefix: 'kb-' },
    { file: 'SelectionCenter.tsx', prefix: 'sel-' },
    { file: 'ScoringWorkspace.tsx', prefix: 'sw-' },
    { file: 'TenderCenter.tsx', prefix: 'tc-' },
    { file: 'Users.tsx', prefix: 'us-' },
    { file: 'SourcingCenter.tsx', prefix: 'so-' },
    { file: 'AITaskCenter.tsx', prefix: 'ait-' },
    { file: 'StrategyCenter.tsx', prefix: 'sg-' },
    { file: 'CostCenter.tsx', prefix: 'co-' },
    { file: 'SchemeCenter.tsx', prefix: 'sch-' },
    { file: 'SolutionWorkspace.tsx', prefix: 'sl-' },
    { file: 'PlatformConsole.tsx', prefix: 'pc-' },
    { file: 'StrategyWorkspace.tsx', prefix: 'swk-' },
    { file: 'BidDocAnalysis.tsx', prefix: 'bda-' },
    { file: 'Observability.tsx', prefix: 'obv-' },
    { file: 'ExternalDispatchCenter.tsx', prefix: 'ed-' },
    { file: 'Governance.tsx', prefix: 'gov-' },
    { file: 'CommanderWorkspace.tsx', prefix: 'cw-' },
    { file: 'CommercialCenter.tsx', prefix: 'cc-' },
    { file: 'BidAssemblyWorkspace.tsx', prefix: 'baw-' },
    // Phase 39.1 起 TimelineWorkspace 双前缀：tl-（时间控制台）/ lg-（递交留痕，
    // 含 Phase 63 递交前人工把关条 lg-abol-gate*）
    { file: 'TimelineWorkspace.tsx', prefix: 'tl-' },
    { file: 'TimelineWorkspace.tsx', prefix: 'lg-' },
    // 收尾批：含「合法的动态内联块」（运行时计算值，须保留）的页面，
    // allowInline = 保留的动态块数量；断言「内联数 ≤ allowInline」而非「清零」。
    { file: 'Home.tsx', prefix: 'hm-', allowInline: 2 },
    { file: 'InquiryCenter.tsx', prefix: 'iq-' },
    { file: 'ProjectDashboard.tsx', prefix: 'pd-', allowInline: 3 },
    { file: 'ScoreCenter.tsx', prefix: 'sc-', allowInline: 1 },
    { file: 'WorkflowDesigner.tsx', prefix: 'wfd-', allowInline: 2 },
  ]

  CONVERGED.forEach(({ file, prefix, allowInline = 0 }) => {
    const source = readFileSync(join(SRC, 'pages', file), 'utf8')

    const inlineDesc = allowInline > 0 ? `静态部分已收敛（保留 ${allowInline} 处动态内联）` : '内联 style 已清零'
    it(`${file} ${inlineDesc}（统一走 styles.css 的 ${prefix}* 语义类）`, () => {
      const hits = source.match(/style=\{\{/g) || []
      expect(
        hits.length,
        `${file} 内联 style 数 ${hits.length} 超出允许的动态块数 ${allowInline}`,
      ).toBeLessThanOrEqual(allowInline)
    })

    it(`${file} 引用的每个 ${prefix}* 类都在 styles.css 中有定义`, () => {
      const used = new Set()
      for (const m of source.matchAll(/className=["'`]([^"'`]+)["'`]/g)) {
        for (const name of m[1].split(/\s+/)) {
          if (name.startsWith(prefix)) used.add(name)
        }
      }
      expect(used.size, `未收集到任何 ${prefix}* 类引用`).toBeGreaterThan(0)
      const missing = [...used].filter(
        (name) => !new RegExp(`\\.${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}[\\s,{.:]`).test(CSS))
      expect(missing, `styles.css 缺少定义的类: ${missing.join(', ')}`).toEqual([])
    })
  })
})

describe('公共组件 TypeScript 契约', () => {
  it('components.jsx 的全部公共导出均有声明且无多余声明', () => {
    const runtime = readFileSync(join(SRC, 'components.jsx'), 'utf8')
    const declarations = readFileSync(join(SRC, 'components.d.ts'), 'utf8')
    const names = (text) => [...text.matchAll(/^export (?:function|const)\s+([A-Za-z][A-Za-z0-9]*)/gm)]
      .map((match) => match[1]).sort()
    expect(names(declarations)).toEqual(names(runtime))
  })
})
