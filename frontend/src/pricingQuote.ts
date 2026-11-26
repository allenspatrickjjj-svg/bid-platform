/**
 * 报价工作区的纯逻辑：空串归一、供应商匹配、比价摘要。
 *
 * 这些函数被页面和契约测试共用 —— 页面不重算正式金额，只做展示格式化；
 * 小计一律用后端返回的字符串，避免浮点误差进入"正式报价"。
 */

export type Supplier = { id: number; name: string }

/** 表单空串/空白 → null；非法数值 → NaN（由调用方提示），保持显式。 */
export function toOptionalNumber(value: unknown): number | null {
  if (value === null || value === undefined) return null
  const raw = String(value).trim()
  if (raw === '') return null
  const n = Number(raw)
  return Number.isFinite(n) ? n : NaN
}

/** 按名称精确匹配租户内供应商；找不到返回 null（绝不按相似度猜）。 */
export function matchSupplier(suppliers: Supplier[], name: unknown): Supplier | null {
  const target = String(name ?? '').trim()
  if (!target) return null
  return suppliers.find((s) => s.name === target) ?? null
}

export type ComparisonOffer = {
  item_id: number; supplier_id?: number | null; supplier_name: string
  quantity: string; unit_cost: string
  subtotal: string; lead_time_days?: number | null
  quote_valid_until?: string | null; deviations: string[]; pending: string[]
  risks: string[]; lowest: boolean
}

/** 比价摘要：最低价只作提示；有风险的行单列，不改变任何选择。 */
export function summarizeComparison(offers: ComparisonOffer[]) {
  const least = offers.filter((o) => o.lowest)
  return {
    supplierCount: new Set(offers.map((o) => o.supplier_id ?? o.supplier_name)).size,
    lowestSupplier: least.length === 1 ? (least[0]?.supplier_name ?? null) : null,
    riskCount: offers.filter((o) => o.risks.length > 0).length,
    pendingCount: offers.filter((o) => o.pending.length > 0).length,
  }
}

/** 展示用小计：直接用后端字符串，千分位仅做视觉分隔，不转浮点。 */
export function formatSubtotal(subtotal: string | number): string {
  const s = String(subtotal ?? '')
  const [int = '', dec] = s.split('.')
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return dec ? `${grouped}.${dec}` : grouped
}
