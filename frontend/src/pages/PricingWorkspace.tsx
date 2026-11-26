import { useCallback, useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, StatGrid, AddButton, FormModal, notify,
  EmptyBlock, LoadingBlock, type FormField,
} from '../components'
import { matchSupplier, toOptionalNumber } from '../pricingQuote'
import { api, defaultTenant, type Id, type UnknownRecord } from '../api'

/* ------------------------------------------------------------------
 * Phase 34.6 — 定价/报价工作区（/pricing）
 *
 * 单一 canonical 报价域：Quote → QuoteVersion[]（append-only）→ QuoteItem[]
 * → 服务端确定性计算 → 评审 → 锁定 → 提交价格快照。
 *
 * 红线：
 * - 金额一律读服务端 calculation_result，**前端不做任何汇总/算术**；
 * - LOCKED 版本只读；改价走「生成新版本」并重新锁定；
 * - PRICE 分析 provenance 只接受 CONFIRMED；草稿/评审中仅可预览，
 *   预览结果明示「非正式定价输入」。
 * ------------------------------------------------------------------ */

const TENANT = defaultTenant()

interface CanonicalTender {
  tender_id: number
  code?: string | null
  title?: string | null
}

interface QuoteItem {
  id: number
  line_no?: number | null
  name: string
  unit?: string | null
  quantity?: string | null
  unit_cost?: string | null
  unit_bid_price?: string | null
  tax_rate?: string | null
  discount_rate?: string | null
  discount_amount?: string | null
  pricing_mode?: string | null
  line_net_excl_tax?: string | null
  line_tax_amount?: string | null
  line_net_incl_tax?: string | null
  cost_basis_source?: string | null
  product_id?: number | null
}

interface Warning {
  code: string
  severity: string
  message: string
}

interface Totals {
  currency?: string
  total_cost_excl_tax?: string
  total_excl_tax?: string
  total_tax_amount?: string
  total_incl_tax?: string
  gross_profit?: string
  margin_pct?: string
  markup_pct?: string
}

interface CalculationResult {
  totals?: Totals
  lines?: Array<Record<string, string>>
  warnings?: Warning[]
  digest?: string
  rule_version?: string
}

interface QuoteVersion {
  id: number
  version_no: number
  status: string
  currency?: string
  tax_mode?: string
  ceiling_source?: string
  ceiling_amount?: string | null
  min_margin_pct?: string | null
  source_analysis_version_id?: number | null
  source_analysis_status_snapshot?: string | null
  analysis_superseded?: boolean
  calculation_digest?: string | null
  calculation_rule_version?: string | null
  calculation_result?: CalculationResult | null
  locked_by?: string | null
  locked_at?: string | null
  reviewed_by?: string | null
  items?: QuoteItem[]
}

const STATUS_TONE: Record<string, string> = {
  DRAFT: 'blue',
  PENDING_REVIEW: 'amber',
  LOCKED: 'green',
  REJECTED: 'red',
  SUPERSEDED: 'gray',
}

const TAX_MODE_LABEL: Record<string, string> = {
  UNSET: '未设定',
  EXCLUSIVE: '不含税单价 + 税另计',
  INCLUSIVE: '含税单价',
  EXEMPT: '免税',
}

function itemFields(suppliers: Array<{ id: number; name: string }>): FormField[] {
  return [
    ...ITEM_FIELDS,
    { key: 'supplier_name', label: '供应商', type: 'select', half: true,
      options: ['（不指定）', ...suppliers.map((x) => x.name)],
      hint: '仅列出租户内有效供应商；后端校验与产品的寻源关联' },
    { key: 'supplier_quote_ref', label: '供应商报价单号', half: true },
    { key: 'lead_time_days', label: '交期（天）', type: 'number', half: true },
    { key: 'quote_valid_until', label: '报价有效期', half: true, placeholder: '2026-12-31' },
  ]
}

const ITEM_FIELDS: FormField[] = [
  { key: 'name', label: '分项名称', required: true, half: true, placeholder: '如：核心交换机' },
  { key: 'unit', label: '单位', half: true, default: '项', placeholder: '台/套/项' },
  { key: 'quantity', label: '数量', type: 'number', half: true, default: 1 },
  { key: 'unit_cost', label: '成本单价', type: 'number', half: true, default: 0,
    hint: '创建时刻捕获并冻结，后续产品涨价不改历史' },
  { key: 'pricing_mode', label: '定价模式', type: 'select', half: true, default: 'MANUAL',
    options: ['MANUAL（手工单价）', 'TARGET_MARGIN（目标毛利率）', 'MARKUP（成本加成）'] },
  { key: 'unit_bid_price', label: '投标单价（MANUAL 必填）', type: 'number', half: true },
  { key: 'target_margin_pct', label: '目标毛利率 %（on price）', type: 'number', half: true },
  { key: 'markup_pct', label: '加成率 %（on cost）', type: 'number', half: true },
  { key: 'tax_rate', label: '税率 %（留空继承版本）', type: 'number', half: true },
  { key: 'discount_rate', label: '折扣率 %', type: 'number', half: true, default: 0 },
  { key: 'discount_amount', label: '折扣额', type: 'number', half: true, default: 0 },
]

/** 定价模式下拉把「CODE（说明）」还原成纯 CODE。 */
function modeCode(value: unknown): string {
  const head = (String(value ?? 'MANUAL').split('（')[0] ?? '').trim().toUpperCase()
  return head || 'MANUAL'
}

function num(value: unknown, digits = 2): string {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  return Number.isFinite(n) ? n.toFixed(digits) : String(value)
}


/** 多供应商比价：金额直接用后端 Decimal 结果，前端不重算。 */
function QuoteComparison({ versionId, chosenItemId }: { versionId: Id; chosenItemId?: Id | null }) {
  const [data, setData] = useState<{ groups: Array<{ name: string; offers: Array<{ item_id: number; supplier_name: string; quantity: string; unit_cost: string; subtotal: string; lead_time_days?: number | null; quote_valid_until?: string | null; deviations: string[]; pending: string[]; risks: string[]; lowest: boolean }> }> } | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setData((await api.quoteComparison(versionId, TENANT)) as unknown as typeof data)
    } catch { setData(null) }
  }, [versionId])

  useEffect(() => { void load() }, [load])

  const choose = async (itemId: number, supplier: string) => {
    const reason = window.prompt(`选择「${supplier}」的理由（将写入审计）`, '交期可满足且价格可接受')
    if (!reason) { notify('必须填写选择理由', 'err'); return }
    setBusy(true)
    try {
      await api.chooseQuoteOffer(versionId, { item_id: itemId, reason, tenant_id: TENANT }, TENANT)
      notify('已选定该供应商报价')
      await load()
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      notify(/409/.test(msg) ? '版本已锁定或冲突，改选需派生新版本' : (msg || '选定失败'), 'err')
    } finally { setBusy(false) }
  }

  if (!data) return null
  return (
    <Panel title="供应商比价（最低价仅供参考，不自动选定）">
      {data.groups.length === 0 && <div className="sg-hint">暂无报价分项</div>}
      {data.groups.map((g) => (
        <div key={g.name} className="sg-mt10">
          <div className="sg-hint">{g.name}</div>
          {g.offers.map((o) => (
            <div className="sg-row" key={o.item_id}
                 data-testid={`cmp-item-${o.item_id}`}>
              <span>
                {o.supplier_name}
                {o.lowest ? ' · 最低价' : ''}
                {chosenItemId === o.item_id ? ' · 已选定' : ''}
              </span>
              <span className="sg-hint">
                {o.quantity} × {o.unit_cost} = {o.subtotal}
                {o.lead_time_days != null ? ` ｜ 交期 ${o.lead_time_days} 天` : ' ｜ 无交期'}
                {o.quote_valid_until ? ` ｜ 有效至 ${o.quote_valid_until}` : ' ｜ 无有效期'}
              </span>
              {o.risks.length > 0 && (
                <span className="sg-hint" data-testid={`cmp-risk-${o.item_id}`}>
                  ⚠ {o.risks.join('；')}
                </span>
              )}
              <button className="btn ghost" disabled={busy || chosenItemId === o.item_id}
                      data-testid={`cmp-choose-${o.item_id}`}
                      onClick={() => void choose(o.item_id, o.supplier_name)}>
                选定
              </button>
            </div>
          ))}
        </div>
      ))}
    </Panel>
  )
}

export default function PricingWorkspace() {
  const [tenders, setTenders] = useState<CanonicalTender[] | null>(null)
  const [tenderId, setTenderId] = useState<Id | null>(null)
  const [versions, setVersions] = useState<QuoteVersion[]>([])
  const [current, setCurrent] = useState<QuoteVersion | null>(null)
  const [loading, setLoading] = useState(false)
  const [editing, setEditing] = useState<QuoteItem | 'new' | null>(null)
  const [suppliers, setSuppliers] = useState<Array<{ id: number; name: string }>>([])

  const reload = useCallback(async () => {
    if (!tenderId) return
    setLoading(true)
    try {
      const [hist, detail] = await Promise.all([
        api.listQuoteVersions(tenderId, TENANT) as unknown as Promise<{ items?: QuoteVersion[] }>,
        api.getQuote(tenderId, TENANT) as unknown as Promise<{ locked_version?: QuoteVersion | null }>,
      ])
      const rows = hist.items ?? []
      setVersions(rows)
      const locked = detail.locked_version
      // 工作版本优先取「最新可编辑草稿/评审中版本」（派生修订后 v1 仍 LOCKED 为权威，
      // 但用户应编辑新生成的 v2 DRAFT）；无工作草稿时才回退到权威 LOCKED 版本。
      const working = [...rows]
        .reverse()
        .find((r) => r.status === 'DRAFT' || r.status === 'PENDING_REVIEW')
      const target = working ?? locked ?? (rows.length ? rows[rows.length - 1] : null)
      if (target) {
        const full = (await api.getQuoteVersion(target.id, TENANT)) as unknown as QuoteVersion
        setCurrent(full)
      } else {
        setCurrent(null)
      }
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : '加载报价数据失败', 'err')
    } finally {
      setLoading(false)
    }
  }, [tenderId])

  useEffect(() => {
    void (async () => {
      try {
        const res = (await api.sourcingSuppliers()) as unknown as
          { suppliers: Array<{ id: number; name: string }> }
        setSuppliers(res.suppliers || [])
      } catch { setSuppliers([]) }
    })()
  }, [])

  useEffect(() => {
    let alive = true
    api.listCanonicalTenders(TENANT)
      .then((res: unknown) => {
        if (!alive) return
        const rows = (res as { items?: CanonicalTender[] }).items ?? []
        setTenders(rows)
        setTenderId((cur) => cur ?? rows[0]?.tender_id ?? null)
      })
      .catch(() => { if (alive) setTenders([]) })
    return () => { alive = false }
  }, [])

  useEffect(() => { void reload() }, [reload])

  if (tenders === null) return <LoadingBlock />

  const v = current
  const editable = !!v && (v.status === 'DRAFT' || v.status === 'PENDING_REVIEW')
  const totals = v?.calculation_result?.totals
  const warnings = v?.calculation_result?.warnings ?? []
  const blockers = warnings.filter((w) => w.severity === 'blocker')

  const guard = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn()
      notify(ok)
      await reload()
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : '操作失败', 'err')
    }
  }

  const saveItem = async (form: UnknownRecord) => {
    if (!v) return
    const payload: UnknownRecord = {
      name: form.name,
      unit: form.unit || '项',
      quantity: form.quantity,
      unit_cost: form.unit_cost,
      pricing_mode: modeCode(form.pricing_mode),
      tax_rate: form.tax_rate === '' ? null : form.tax_rate,
      discount_rate: form.discount_rate,
      discount_amount: form.discount_amount,
    }
    const mode = modeCode(form.pricing_mode)
    const supName = String(form.supplier_name || '').trim()
    const sup = matchSupplier(suppliers, supName)
    payload.supplier_id = sup ? sup.id : null
    payload.supplier_quote_ref = form.supplier_quote_ref || null
    const lead = toOptionalNumber(form.lead_time_days)
    if (typeof lead === 'number' && Number.isNaN(lead)) {
      notify('交期必须是数字', 'err')
      return
    }
    payload.lead_time_days = lead
    payload.quote_valid_until = form.quote_valid_until || null
    if (mode === 'MANUAL') payload.unit_bid_price = form.unit_bid_price
    if (mode === 'TARGET_MARGIN') payload.target_margin_pct = form.target_margin_pct
    if (mode === 'MARKUP') payload.markup_pct = form.markup_pct
    if (editing === 'new') {
      await api.addQuoteItem(v.id, payload, TENANT)
    } else if (editing) {
      await api.editQuoteItem(editing.id, payload, TENANT)
    }
    setEditing(null)
    await reload()
  }

  return (
    <>
      <PageTitle
        title="💰 定价与报价工作区"
        sub="报价版本 / BOQ 分项 / 服务端确定性测算 / 评审 / 锁定 / 提交价格快照"
      />

      <div className="panel pr-mb">
        <div className="panel-b pr-toolbar">
          <span className="pr-label">当前招标：</span>
          <select
            className="pr-select"
            value={tenderId ?? ''}
            onChange={(e) => setTenderId(Number(e.target.value))}
          >
            {tenders.map((t) => (
              <option key={t.tender_id} value={t.tender_id}>
                {t.title || t.code || `招标 #${t.tender_id}`}
              </option>
            ))}
          </select>
          {v && (
            <span className="pr-ver">
              版本 v{v.version_no}
              <Tag tone={STATUS_TONE[v.status] ?? 'gray'}>{v.status}</Tag>
            </span>
          )}
          {v && (
            <span className="pr-actions">
              {editable && (
                <button className="btn ghost" onClick={() => void guard(() => api.calculateQuoteVersion(v.id, TENANT), '已按服务端引擎重算')}>
                  测算
                </button>
              )}
              {v.status === 'DRAFT' && (
                <button className="btn ghost" onClick={() => void guard(() => api.submitQuoteVersion(v.id, TENANT), '已提交评审')}>
                  提交评审
                </button>
              )}
              {v.status === 'PENDING_REVIEW' && (
                <>
                  <button className="btn ghost" onClick={() => void guard(() => api.reviewQuoteVersion(v.id, true, TENANT), '评审通过')}>
                    评审通过
                  </button>
                  <button className="btn ghost" onClick={() => void guard(() => api.reviewQuoteVersion(v.id, false, TENANT), '已驳回')}>
                    驳回
                  </button>
                  <button className="btn" onClick={() => void guard(() => api.lockQuoteVersion(v.id, TENANT), '报价版本已锁定（不可再改）')}>
                    锁定
                  </button>
                </>
              )}
              {v.status === 'LOCKED' && (
                <>
                  <button className="btn ghost" onClick={() => void guard(() => api.createQuoteSnapshot(v.id, TENANT), '提交价格快照已生成（不可变）')}>
                    生成快照
                  </button>
                  <button className="btn ghost" onClick={() => void guard(() => api.createQuoteRevision(v.id, TENANT), '已生成新版本（原锁定版本仍保持权威，须重新锁定）')}>
                    改价（新版本）
                  </button>
                </>
              )}
            </span>
          )}
        </div>
      </div>

      {loading && <LoadingBlock />}

      {!loading && !v && (
        <EmptyBlock>
          当前招标尚无报价版本。可点击「新建版本」开始（版本为 append-only，锁定后不可改）。
        </EmptyBlock>
      )}

      {!loading && v && (
        <>
          <StatGrid cols={4}>
            <div className="kpi">
              <span className="k-label">不含税报价合计</span>
              <div className="k-value">¥{num(totals?.total_excl_tax)}</div>
            </div>
            <div className="kpi primary">
              <span className="k-label">含税报价合计</span>
              <div className="k-value">¥{num(totals?.total_incl_tax)}</div>
            </div>
            <div className="kpi">
              <span className="k-label">税额（{v.tax_mode ? TAX_MODE_LABEL[v.tax_mode] ?? v.tax_mode : '—'}）</span>
              <div className="k-value">¥{num(totals?.total_tax_amount)}</div>
            </div>
            <div className="kpi up">
              <span className="k-label">毛利 · 毛利率</span>
              <div className="k-value">¥{num(totals?.gross_profit)} · {num(totals?.margin_pct)}%</div>
            </div>
          </StatGrid>

          <div className="pr-mb" />

          <div className="panel pr-mb">
            <div className="panel-h"><span className="t">PRICE 分析溯源</span></div>
            <div className="panel-b pr-provenance">
              {v.source_analysis_version_id ? (
                <>
                  <span className="pr-prov-item">
                    分析版本 #{v.source_analysis_version_id}
                    <Tag tone={v.source_analysis_status_snapshot === 'CONFIRMED' ? 'green' : 'amber'}>
                      {v.source_analysis_status_snapshot ?? '—'}
                    </Tag>
                  </span>
                  {v.analysis_superseded && (
                    <span className="pr-prov-warn">该分析版本已被取代，报价仍指向历史版本（不自动重绑）</span>
                  )}
                </>
              ) : (
                <span className="pr-prov-empty">
                  未绑定 PRICE 分析。只有 CONFIRMED 的价格分析可成为正式定价输入；
                  草稿/评审中的分析仅可预览，不得作为锁定权威。
                </span>
              )}
            </div>
          </div>

          {warnings.length > 0 && (
            <div className="panel pr-mb">
              <div className="panel-h"><span className="t">测算告警</span></div>
              <div className="panel-b">
                {warnings.map((w) => (
                  <div key={`${w.code}-${w.severity}`} className="pr-warn">
                    <Tag tone={w.severity === 'blocker' ? 'red' : 'amber'}>
                      {w.severity === 'blocker' ? '阻断' : '提示'}
                    </Tag>
                    <span className="pr-warn-msg">{w.message}</span>
                  </div>
                ))}
                {blockers.length > 0 && (
                  <div className="pr-warn-note">
                    存在阻断级告警（招标强制限价）：不得锁定，须先调整报价。
                  </div>
                )}
              </div>
            </div>
          )}

          {current && (
            <QuoteComparison versionId={current.id}
              chosenItemId={(current as unknown as { chosen_item_id?: number }).chosen_item_id} />
          )}

          <Panel
            title="报价分项（BOQ）"
            extra={editable ? <AddButton onClick={() => setEditing('new')}>＋ 新增分项</AddButton> : <Tag tone="green">锁定只读</Tag>}
          >
            <div className="pr-scroll">
              <table>
                <thead>
                  <tr>
                    <th>行号</th><th>分项</th><th>单位</th><th>数量</th><th>成本单价</th>
                    <th>投标单价</th><th>不含税金额</th><th>税额</th><th>含税金额</th>
                    {editable && <th className="pr-right">操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {(v.items ?? []).map((it) => (
                    <tr key={it.id}>
                      <td>{it.line_no ?? '—'}</td>
                      <td className="pr-strong">{it.name}</td>
                      <td>{it.unit || '—'}</td>
                      <td>{num(it.quantity, 0)}</td>
                      <td>{num(it.unit_cost)}</td>
                      <td>{num(it.unit_bid_price)}</td>
                      <td>{num(it.line_net_excl_tax)}</td>
                      <td>{num(it.line_tax_amount)}</td>
                      <td>{num(it.line_net_incl_tax)}</td>
                      {editable && (
                        <td>
                          <div className="row-ops">
                            <span className="op" onClick={() => setEditing(it)}>编辑</span>
                            <span className="op danger" onClick={() => void guard(() => api.deleteQuoteItem(it.id, TENANT), '分项已删除')}>删除</span>
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                  {(v.items ?? []).length === 0 && (
                    <tr><td colSpan={editable ? 10 : 9}>
                      <EmptyBlock compact>暂无分项，可点击「＋ 新增分项」</EmptyBlock>
                    </td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </Panel>

          <div className="pr-meta">
            计算规则 {v.calculation_rule_version ?? '—'} · digest {v.calculation_digest ? String(v.calculation_digest).slice(0, 16) : '—'}
            {v.locked_by ? ` · 锁定人 ${v.locked_by}${v.locked_at ? ` @ ${v.locked_at}` : ''}` : ''}
            {v.reviewed_by ? ` · 评审 ${v.reviewed_by}` : ''}
          </div>

          {versions.length > 0 && (
            <Panel title="版本历史（append-only）">
              <div className="pr-scroll">
                <table>
                  <thead><tr><th>版本</th><th>状态</th><th>税口径</th><th>锁定人</th><th>digest</th></tr></thead>
                  <tbody>
                    {versions.map((hv) => (
                      <tr key={hv.id}>
                        <td className="pr-strong">v{hv.version_no}</td>
                        <td><Tag tone={STATUS_TONE[hv.status] ?? 'gray'}>{hv.status}</Tag></td>
                        <td>{hv.tax_mode ? (TAX_MODE_LABEL[hv.tax_mode] ?? hv.tax_mode) : '—'}</td>
                        <td>{hv.locked_by || '—'}</td>
                        <td className="pr-mono">{hv.calculation_digest ? String(hv.calculation_digest).slice(0, 12) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}
        </>
      )}

      {editing && v && (
        <FormModal
          title={editing === 'new' ? '新增报价分项' : `编辑分项 · ${editing.name}`}
          fields={itemFields(suppliers)}
          initial={editing === 'new' ? {} : (editing as unknown as UnknownRecord)}
          onSubmit={saveItem}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
