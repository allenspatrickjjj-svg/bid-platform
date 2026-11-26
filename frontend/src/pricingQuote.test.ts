import { describe, it, expect } from 'vitest'
import { toOptionalNumber, matchSupplier, summarizeComparison, formatSubtotal }
  from './pricingQuote'

const SUPPLIERS = [{ id: 1, name: 'A代理' }, { id: 2, name: 'B代理' }]

describe('toOptionalNumber（空串归一）', () => {
  it('空串与空白归一为 null', () => {
    expect(toOptionalNumber('')).toBeNull()
    expect(toOptionalNumber('   ')).toBeNull()
    expect(toOptionalNumber(null)).toBeNull()
  })
  it('合法数值保留', () => {
    expect(toOptionalNumber('7')).toBe(7)
    expect(toOptionalNumber(0)).toBe(0)
  })
  it('非法金额返回 NaN（由页面提示，不静默当 0）', () => {
    expect(Number.isNaN(toOptionalNumber('abc') as number)).toBe(true)
  })
})

describe('matchSupplier（只认精确名称）', () => {
  it('精确匹配', () => {
    expect(matchSupplier(SUPPLIERS, 'B代理')?.id).toBe(2)
  })
  it('未关联供应商不可选', () => {
    expect(matchSupplier(SUPPLIERS, 'C代理')).toBeNull()
  })
  it('不做模糊/前缀匹配', () => {
    expect(matchSupplier(SUPPLIERS, 'A')).toBeNull()
  })
  it('空值返回 null', () => {
    expect(matchSupplier(SUPPLIERS, '  ')).toBeNull()
  })
})

const offers = [
  { item_id: 1, supplier_name: 'A代理', quantity: '3', unit_cost: '100', subtotal: '300.00',
    lead_time_days: 7, quote_valid_until: '2026-12-31', deviations: ['交换容量'],
    pending: [], risks: ['技术负偏差：交换容量'], lowest: false },
  { item_id: 2, supplier_name: 'B代理', quantity: '3', unit_cost: '95', subtotal: '285.00',
    lead_time_days: null, quote_valid_until: null, deviations: [], pending: ['电源'],
    risks: ['缺少交期'], lowest: true },
]

describe('summarizeComparison（最低价仅提示）', () => {
  it('两家报价并列统计', () => {
    const s = summarizeComparison(offers)
    expect(s.supplierCount).toBe(2)
    expect(s.riskCount).toBe(2)
    expect(s.pendingCount).toBe(1)
  })
  it('最低价只标出一个供应商，且不产生"已选定"语义', () => {
    const s = summarizeComparison(offers)
    expect(s.lowestSupplier).toBe('B代理')
    expect(Object.keys(s)).not.toContain('chosen')
  })
  it('并列最低时不给唯一结论', () => {
    const tie = offers.map((o) => ({ ...o, lowest: true }))
    expect(summarizeComparison(tie).lowestSupplier).toBeNull()
  })
})

describe('formatSubtotal（后端 Decimal 字符串）', () => {
  it('保留后端两位小数', () => {
    expect(formatSubtotal('285.00')).toBe('285.00')
  })
  it('千分位不改变数值', () => {
    expect(formatSubtotal('1234567.50')).toBe('1,234,567.50')
  })
  it('整数不带小数点', () => {
    expect(formatSubtotal('300')).toBe('300')
  })
})
