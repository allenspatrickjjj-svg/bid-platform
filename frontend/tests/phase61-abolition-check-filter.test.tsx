import { describe, expect, it } from 'vitest'
import PageSrc from '../src/pages/TenderCenter.tsx?raw'

// 注意：本文件是 .tsx 测试，会被 `tsc --noEmit` 纳入检查，CI 干净
// npm ci 无 @types/node，因此严禁 import 'node:fs' 等（与 Phase 58/59/60 同）。
// 另：vitest 默认 css:false，styles.css 的 `?raw` 导入会被桩成空串——CSS 定义
// 校验一律交给 design-system.test.js（node:fs 实读，prefix 'tc-' 收敛守卫），
// 本文件只做源码级断言，双保险不越界。
const PAGE = PageSrc as unknown as string

describe('Phase 61 — 列表按核对状态筛选 + 风险优先排序前端契约', () => {
  it('筛选态四档：全部/有不满足项/有待核对/已全清，与徽标三态同口径', () => {
    // 类型四档（'all' 为不透视图层辅助的全量档）
    expect(PAGE).toContain("type AbolitionFilter = 'all' | 'unsatisfied' | 'unchecked' | 'clear'")
    expect(PAGE).toContain('ABOLISH_FILTER_OPTIONS')
    // 标签与 E2E/用户可见口径一致
    expect(PAGE).toMatch(/value: 'all', label: '全部'/)
    expect(PAGE).toMatch(/value: 'unsatisfied', label: '有不满足项'/)
    expect(PAGE).toMatch(/value: 'unchecked', label: '有待核对'/)
    expect(PAGE).toMatch(/value: 'clear', label: '已全清'/)
    // 每档带说明（title 提示），不含歧义口径
    expect(PAGE).toMatch(/hint: '只看有「不满足」自查项的招标'/)
    expect(PAGE).toMatch(/hint: '只看还有「未核」自查项的招标'/)
  })

  it('筛选匹配语义：all 恒真；none（无自查项）只命中 all', () => {
    expect(PAGE).toContain('matchesAbolitionFilter')
    expect(PAGE).toMatch(/filter === 'all' \? true : severity === filter/)
    // 严重度口径：无 summary = none（不属于任何核对态）
    expect(PAGE).toContain('abolishSeverityOf')
    expect(PAGE).toMatch(/!s \? 'none' : \(s\.unsatisfied > 0 \? 'unsatisfied' : \(s\.unchecked > 0 \? 'unchecked' : 'clear'\)\)/)
  })

  it('风险优先排序纯函数：不满足 > 未核 > 全清 > 无自查项（稳定，同级保持原顺序）', () => {
    expect(PAGE).toContain('ABOLISH_SEVERITY_RANK')
    expect(PAGE).toMatch(/unsatisfied: 0, unchecked: 1, clear: 2, none: 3/)
    expect(PAGE).toContain('sortTendersByAbolitionRisk')
    // 稳定排序：同级按原 index 决胜，不得重排同等风险的行
    expect(PAGE).toMatch(/\.sort\(\(a, b\) => \(a\.rank - b\.rank\) \|\| \(a\.index - b\.index\)\)/)
    // 未知 severity 兜底 rank=9（不炸、排最后）
    expect(PAGE).toMatch(/ABOLISH_SEVERITY_RANK\[severityOf\(row\)\] \?\? 9/)
    // 排序是纯函数：不碰 api / 不写状态 / 不发请求
    const fnBlock = PAGE.match(/function sortTendersByAbolitionRisk[\s\S]{0,420}/)?.[0] || ''
    expect(fnBlock).not.toMatch(/api\.|setAbolish|fetch/)
  })

  it('筛选 + 排序共同作用于列表渲染（visibleTenders），表格空态随筛选切换', () => {
    expect(PAGE).toContain('visibleTenders')
    // 先按核对态筛选，再风险优先排序
    expect(PAGE).toMatch(
      /sortTendersByAbolitionRisk\(\s*tenders\.filter\(\(t\) => matchesAbolitionFilter\(abolishSeverity\(t\), abolishFilter\)\),\s*abolishSeverity,\s*\)/,
    )
    // 表格体渲染的是 visibleTenders 而非全量 tenders
    expect(PAGE).toMatch(/\{visibleTenders\.map\(\(t\) => \{/)
    // 空态二分支：列表本身为空 → 原空态文案；筛选为空 → 筛选专属空态
    expect(PAGE).toMatch(/\{visibleTenders\.length === 0 && \(/)
    expect(PAGE).toMatch(
      /tenders\.length === 0 \? ABOLISH_FILTER_EMPTY\.all : ABOLISH_FILTER_EMPTY\[abolishFilter\]/,
    )
    // colSpan 仍为 9 列（Phase 60 起）
    expect(PAGE).toContain('colSpan={9}')
  })

  it('无自查项招标只出现在「全部」：none 不满足任一核对态筛选', () => {
    // 徽标列回落「—」的语义在 Phase 60 已定；这里钉死筛选层同口径：
    // severity='none' 与 'unsatisfied'/'unchecked'/'clear' 均不相等。
    // （abolishSeverityOf 的 !s ? 'none' 分支 + matchesAbolitionFilter 相等比较
    //   共同保证：没有汇总条目的招标在任何核对态筛选下都不可见。）
    expect(PAGE).toMatch(/abolishSeverity = \(t: TenderRow\) => abolishSeverityOf\(abolishSummaryOf\(t\.id\)\)/)
    // 「全部」档不隐藏任何东西：视图辅助不隐藏风险
    expect(PAGE).toContain('视图辅助')
  })

  it('筛选为空时给出明确空态文案（与列表空态区分，可引导切回全部）', () => {
    expect(PAGE).toContain('ABOLISH_FILTER_EMPTY')
    // all 档保持 Phase 14.2 以来的原空态文案（E2E 依赖）
    expect(PAGE).toMatch(/all: '暂无招标项目，点击右上角「新建招标」开始'/)
    // 三个核对态档各有明确空态
    expect(PAGE).toMatch(/unsatisfied: '当前没有核对为「不满足」的废标\/否决自查项/)
    expect(PAGE).toMatch(/unchecked: '当前没有待核对的招标：所有废标\/否决自查项均已人工核对/)
    expect(PAGE).toMatch(/clear: '当前没有「已全清」的招标：有自查项的招标均还有未核或不满足项'/)
  })

  it('筛选条仅汇总可用时渲染；激活态 aria-pressed；分段控件可定位', () => {
    // 403 降级（abolishOverview=null）时不渲染筛选条：无数据可筛
    expect(PAGE).toMatch(/\{abolishOverview && \(\s*<div className="tc-abol-filters"/)
    expect(PAGE).toContain('role="group"')
    expect(PAGE).toContain('aria-label="按废标自查核对状态筛选"')
    expect(PAGE).toContain('aria-pressed={active}')
    // 计数实时反映当前列表（全量口径，不随筛选收窄）
    expect(PAGE).toContain('abolishCountOf')
    expect(PAGE).toMatch(/\{opt\.label\}（\{abolishCountOf\(opt\.value\)\}）/)
    // 点击即筛：纯前端态切换，不发请求
    expect(PAGE).toContain('onClick={() => setAbolishFilter(opt.value)}')
    // 默认档为「全部」（不默认隐藏任何招标）
    expect(PAGE).toContain("useState<AbolitionFilter>('all')")
  })

  it('文案红线保持：空态重申「系统仅提示，不自动判定废标」', () => {
    expect(PAGE).toContain('系统仅提示，不自动判定废标')
    // 不满足/未核两个空态都带红线声明（clear 档陈述事实即可，不作判定）。
    // 注意句末为全角括号再接引号，正则勿要求引号紧贴文案。
    expect(PAGE).toMatch(/unsatisfied: '[^']*系统仅提示，不自动判定废标/)
    expect(PAGE).toMatch(/unchecked: '[^']*系统仅提示，不自动判定废标/)
  })

  it('Phase 61 新增语义类零内联（CSS 定义由 design-system 守卫实读校验）', () => {
    // 三个新类均走 tc- 前缀（design-system 对 TenderCenter 的收敛守卫
    // 会实读 styles.css 校验「引用必先有定义」，此处只钉源码引用面）。
    expect(PAGE).toContain('className="tc-abol-filters"')
    expect(PAGE).toContain('className="tc-abol-filters-label"')
    expect(PAGE).toMatch(/`tc-abol-filter\$\{active \? ' is-active' : ''\}`/)
    // 页面整体零内联（含 Phase 61 新增部分）
    expect(PAGE.match(/style=\{\{/g) || []).toHaveLength(0)
  })

  it('类名收集安全：筛选按钮 className 走辅助函数（勿把含引号的模板字符串直接塞 className）', () => {
    // design-system 守卫按 className=["'`] 收集类名；模板字符串内的引号会截断
    // 收集（误报「类未定义」）。Phase 61 起用辅助函数生成，规避该陷阱。
    expect(PAGE).toContain('abolishFilterBtnCls')
    expect(PAGE).toMatch(/const abolishFilterBtnCls = \(active: boolean\) => `tc-abol-filter\$\{active \? ' is-active' : ''\}`/)
    expect(PAGE).toMatch(/className=\{abolishFilterBtnCls\(active\)\}/)
  })

  it('.tsx 不 import node:*（npm ci 无 @types/node，tsc 必须干净）', () => {
    expect(PAGE).not.toMatch(/from 'node:/)
    expect(PAGE).not.toMatch(/require\('node:/)
  })
})
