import { useEffect, useState } from 'react'
import { api, defaultTenant, type Id, type MatchEvaluationResult, type UnknownRecord } from '../api'
import { MATCH_STATUS_LABELS, matchTone, summarizeMatches } from '../procurement'
import { writeFailureMessage } from '../writeErrors'
import {
  PageTitle, Panel, Tag, Bar, useProjects, useDashboard, ProjectSelect,
  useReload, FormModal, notify, confirmDelete, toneOf, LoadingBlock, EmptyRow, type FormField,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

const sourcingTag: Record<string, string> = { '已选型': 'green', '寻源中': 'amber', '待寻源': 'gray' }
const SOURCING_FLOW = ['待寻源', '寻源中', '已选型']

const SPEC_FIELDS: FormField[] = [
  { key: 'spec_type', label: '指标类型', type: 'select', options: ['技术', '功能', '性能'], half: true, default: '技术' },
  { key: 'spec_name', label: '指标名称', half: true, required: true, placeholder: '如：交换容量' },
  { key: 'requirement_value', label: '招标要求', half: true },
  { key: 'our_value', label: '我方产品参数', half: true },
  { key: 'match_status', label: '核对结论', type: 'select', options: ['满足', '优于', '需确认', '偏差', '不满足', '暂无'], default: '满足' },
]

// extends UnknownRecord：需作为 FormModal initial / api payload 传入
interface Spec extends UnknownRecord {
  id: Id
  spec_type: string
  spec_name: string
  requirement_value?: string | null
  our_value?: string | null
  match_status: string
}

interface Product extends UnknownRecord {
  id: Id
  name: string
  brand?: string | null
  model?: string | null
  manufacturer?: string | null
  compared_count: number
  sourcing_status: string
  specs?: Spec[]
}

interface Dashboard { products: Product[] }

interface Editing { product: Product; spec?: Spec }

/* Phase 39.3 — 指标自动比对（advisory 只读）
 * 说明：比对在服务端完成（复用 Phase 35 evaluate_match），前端只渲染建议；
 * 不写正式匹配结论，正式结果仍须在选型工作台人工复核。 */
function AutoMatchPanel() {
  const [tenders, setTenders] = useState<Array<{ tender_id: number; code?: string | null; title?: string | null }>>([])
  const [tenderId, setTenderId] = useState<number | null>(null)
  const [result, setResult] = useState<MatchEvaluationResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    api.listCanonicalTenders(defaultTenant())
      .then((data) => {
        if (!alive) return
        // 后端 /api/canonical/tenders 契约为 { tenant_id, count, items }
        // （Phase 64 修复按不存在的 data.tenders 解析导致寻源自动比对招标下拉恒空的缺陷）。
        const list = (Array.isArray(data) ? data : (data?.items || data?.tenders || [])) as Array<{ tender_id: number }>
        setTenders(list)
        const first = list[0]
        if (first) setTenderId(first.tender_id)
      })
      .catch((e: unknown) => { if (alive) setError((e as Error).message || '招标列表加载失败') })
    return () => { alive = false }
  }, [])

  const run = async () => {
    if (tenderId == null) return
    setBusy(true); setError('')
    try {
      const out = await api.matchEvaluate({ tender_id: tenderId })
      setResult(out)
      notify(summarizeMatches(out.items).text, 'ok')
    } catch (e: unknown) {
      setError((e as Error).message || '自动比对失败（该招标可能尚无选型工作区/版本）')
    } finally { setBusy(false) }
  }

  return (
    <Panel title="指标自动比对（服务端确定性 + 建议）" extra={result ? summarizeMatches(result.items).text : ''}>
      <div className="mt-toolbar">
        <label className="mt-label" htmlFor="mt-tender">招标</label>
        <select id="mt-tender" className="mt-select" value={tenderId ?? ''}
                disabled={busy || !tenders.length}
                onChange={(e) => setTenderId(Number(e.target.value))}>
          {tenders.length === 0 && <option value="">（暂无招标）</option>}
          {tenders.map((t) => (
            <option key={t.tender_id} value={t.tender_id}>
              {t.code ? `${t.code} · ` : ''}{t.title ?? `招标 #${t.tender_id}`}
            </option>
          ))}
        </select>
        <button type="button" className="mt-btn" onClick={run} disabled={busy || tenderId == null}>
          {busy ? '比对中…' : '自动比对当前选型版本'}
        </button>
      </div>
      {error && <div className="mt-error">{error}</div>}
      {result && (
        <>
          <div className="mt-note">{result.note}</div>
          {result.items.length === 0 ? (
            <div className="mt-note">该版本暂无「需求 × 候选」比对对（请先在选型工作台建立需求与候选）。</div>
          ) : (
            <table className="mt-table">
              <thead>
                <tr>
                  <th className="mt-th">候选产品</th>
                  <th className="mt-th">招标要求</th>
                  <th className="mt-th">要求值</th>
                  <th className="mt-th">我方参数</th>
                  <th className="mt-th">结论</th>
                  <th className="mt-th">偏差 / 建议</th>
                </tr>
              </thead>
              <tbody>
                {result.items.map((it) => (
                  <tr key={`${it.candidate_id}-${it.requirement_id}`}
                      className={it.linked ? '' : 'mt-row-unlinked'}>
                    <td className="mt-td">{it.candidate_name ?? `#${it.candidate_id}`}</td>
                    <td className="mt-td">{it.requirement ?? '—'}</td>
                    <td className="mt-td mt-mono">{it.required_value ?? '—'}{it.unit ? ` ${it.unit}` : ''}</td>
                    <td className="mt-td mt-mono">{it.actual_value ?? '—'}</td>
                    <td className="mt-td">
                      <Tag tone={matchTone(it.compliance_status)}>
                        {MATCH_STATUS_LABELS[it.compliance_status] ?? it.compliance_status}
                      </Tag>
                    </td>
                    <td className="mt-td mt-sub">
                      {it.deviation || '—'}
                      <div className="mt-suggest">{it.suggestion}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Panel>
  )
}


/** 供应商寻源：为候选产品关联供应商（BS-01，最小增量接入既有页面）。 */
function SupplierSourcingPanel({ products, projectId }: { products: Product[]; projectId: number }) {
  const [suppliers, setSuppliers] = useState<Array<{ id: number; name: string }>>([])
  const [productId, setProductId] = useState<number | ''>('')
  const [supplierId, setSupplierId] = useState<number | ''>('')
  const [links, setLinks] = useState<Array<{ supplier_id: number; name: string; unit_price?: number }>>([])
  const [versionId, setVersionId] = useState<string>('')
  const [bridged, setBridged] = useState<{ candidate_id: number; idempotent: boolean } | null>(null)
  const [dev, setDev] = useState<{ items: Array<{ spec_name: string; requirement_value?: string; our_value?: string; match_status: string }>; match_counts: Record<string, number>; has_blocking: boolean; pending: number } | null>(null)
  const [busy, setBusy] = useState(false)

  const loadSuppliers = async () => {
    try {
      const res = (await api.sourcingSuppliers()) as unknown as { suppliers: Array<{ id: number; name: string }> }
      setSuppliers(res.suppliers || [])
    } catch { setSuppliers([]) }
  }
  const loadLinks = async (id: number) => {
    try {
      const res = (await api.sourcingProductSuppliers(id)) as unknown as { suppliers: typeof links }
      setLinks(res.suppliers || [])
    } catch { setLinks([]) }
  }
  useEffect(() => { void loadSuppliers() }, [])
  useEffect(() => { if (productId) void loadLinks(Number(productId)); else setLinks([]) }, [productId])
  useEffect(() => {
    if (!productId) { setDev(null); return }
    let alive = true
    void (async () => {
      try {
        const out = (await api.sourcingDeviation(Number(productId))) as unknown as typeof dev
        if (alive) setDev(out)
      } catch { if (alive) setDev(null) }
    })()
    return () => { alive = false }
  }, [productId])

  const submitReview = async () => {
    if (!versionId) { notify('请填写选型版本 ID', 'err'); return }
    setBusy(true)
    try {
      await api.selectionSubmit(Number(versionId), { tenant_id: defaultTenant() })
      notify('已提交评审，可执行确认')
    } catch (e) {
      notify(e instanceof Error ? e.message : '提交失败', 'err')
    } finally { setBusy(false) }
  }

  const confirmSelection = async () => {
    if (!versionId || !bridged) { notify('请先加入选型候选', 'err'); return }
    const risks = dev ? (dev.match_counts['偏差'] || 0) + (dev.match_counts['不满足'] || 0) : 0
    const pending = dev?.pending ?? 0
    if (risks + pending > 0) {
      const ok = window.confirm(`当前产品存在 ${risks} 项负偏差、${pending} 项待确认。确认后将形成正式选型，风险由确认人承担。继续？`)
      if (!ok) return
    }
    const rationale = window.prompt('选型依据（将写入审计）', '技术满足且价格可接受')
    if (!rationale) { notify('确认必须填写选型依据', 'err'); return }
    setBusy(true)
    try {
      await api.selectionConfirm(Number(versionId), {
        tenant_id: defaultTenant(),
        candidate_id: bridged.candidate_id, rationale,
      })
      notify('选型已确认')
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      notify(/409/.test(msg) ? '版本状态冲突：请刷新确认当前版本状态' : (msg || '确认失败'), 'err')
    } finally { setBusy(false) }
  }

  const link = async () => {
    if (!productId || !supplierId) { notify('请选择产品与供应商', 'err'); return }
    setBusy(true)
    try {
      await api.sourcingLinkSupplier(Number(productId), { supplier_id: Number(supplierId) })
      notify('已关联供应商')
      await loadLinks(Number(productId))
    } catch (e) {
      notify(e instanceof Error ? e.message : '关联失败', 'err')
    } finally { setBusy(false) }
  }

  const create = async () => {
    const name = window.prompt('新供应商名称')
    if (!name) return
    setBusy(true)
    try {
      await api.sourcingCreateSupplier({ name })
      notify('供应商已创建')
      await loadSuppliers()
    } catch (e) {
      notify(e instanceof Error ? e.message : '创建失败', 'err')
    } finally { setBusy(false) }
  }

  const addToSelection = async () => {
    if (!productId || !versionId) { notify('请选择产品并填写选型版本 ID', 'err'); return }
    setBusy(true); setBridged(null)
    try {
      const out = (await api.sourcingAddToSelection(projectId, {
        product_id: Number(productId),
        selection_version_id: Number(versionId),
        supplier_id: supplierId ? Number(supplierId) : undefined,
      })) as unknown as { candidate_id: number; idempotent: boolean }
      setBridged(out)
      notify(out.idempotent ? '该产品已在选型候选中' : `已加入选型候选 #${out.candidate_id}`)
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      notify(/409/.test(msg) ? '版本或归属冲突：请确认版本为草稿且产品属于本项目' : (msg || '加入失败'), 'err')
    } finally { setBusy(false) }
  }

  return (
    <Panel title="供应商寻源（候选产品 → 供应商 → 选型候选）">
      <div className="sg-toolbar">
        <select data-testid="src-product" className="inp" value={productId} onChange={(e) => setProductId(Number(e.target.value) || '')}>
          <option value="">选择候选产品</option>
          {products.map((p) => <option key={p.id} value={p.id}>{p.name}{p.model ? ` / ${p.model}` : ''}</option>)}
        </select>
        <select data-testid="src-supplier" className="inp" value={supplierId} onChange={(e) => setSupplierId(Number(e.target.value) || '')}>
          <option value="">选择供应商</option>
          {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <button className="btn" disabled={busy} onClick={() => void link()}>关联</button>
        <button className="btn ghost" disabled={busy} onClick={() => void create()}>新建供应商</button>
      </div>
      {productId === '' && <div className="sg-hint sg-mt10">先选择候选产品，再关联供应商</div>}
      {productId !== '' && links.length === 0 && <div className="sg-hint sg-mt10">该产品暂无关联供应商</div>}
      <div className="sg-toolbar sg-mt10">
        <input data-testid="src-version" className="inp" placeholder="选型版本 ID（草稿）" value={versionId}
          onChange={(e) => setVersionId(e.target.value)} />
        <button data-testid="src-bridge" className="btn" disabled={busy || !productId} onClick={() => void addToSelection()}>
          加入选型候选
        </button>
        {bridged && (
          <span className="sg-hint">
            候选 #{bridged.candidate_id}{bridged.idempotent ? '（已存在）' : ''}
          </span>
        )}
      </div>
      {dev && (
        <div className="sg-mt10">
          <div className="sg-hint" data-testid="src-dev-summary">
            技术响应：{Object.entries(dev.match_counts).map(([k, v]) => `${k} ${v}`).join(' · ')}
            {dev.has_blocking ? ' ｜ 存在负偏差，确认前需人工复核' : ''}
            {dev.pending ? ` ｜ ${dev.pending} 项待确认` : ''}
          </div>
          {dev.items.map((it) => (
            <div className="sg-row" key={it.spec_name}>
              <span>{it.spec_name}</span>
              <span className="sg-hint">
                要求 {it.requirement_value || '—'} ／ 响应 {it.our_value || '未提供'} ／ {it.match_status}
              </span>
            </div>
          ))}
        </div>
      )}
      <div className="sg-toolbar sg-mt10">
        <button data-testid="src-submit" className="btn ghost" disabled={busy || !versionId} onClick={() => void submitReview()}>
          提交评审
        </button>
        <button data-testid="src-confirm" className="btn" disabled={busy || !bridged} onClick={() => void confirmSelection()}>
          确认选型
        </button>
      </div>
      {links.map((l) => (
        <div className="sg-row" key={l.supplier_id}>
          <span>{l.name}</span>
          <span className="sg-hint">{l.unit_price != null ? `单价 ${l.unit_price}` : '未报价'}</span>
        </div>
      ))}
    </Panel>
  )
}

export default function SourcingCenter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const id = pid ?? undefined
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [editing, setEditing] = useState<Editing | null>(null)   // { product, spec? }  spec 为空表示新增

  if (!d) return <LoadingBlock />

  const saveSpec = async (form: UnknownRecord) => {
    if (!editing) return
    try {
      if (editing.spec) {
        await api.update('spec', editing.spec.id, form)
        notify('指标核对已更新')
      } else {
        await api.create('spec', { ...form, product_id: editing.product.id })
        notify('指标已新增')
      }
      setEditing(null)
      bump()
    } catch (e: unknown) {
      // V1.0-42：写失败必须可见（canonical 靶 409 指引至「作战项目」页），
      // 且保持弹窗打开以便修正后重试
      notify(writeFailureMessage(editing.spec ? '更新指标' : '新增指标', e), 'err')
    }
  }

  const delSpec = async (s: Spec) => {
    if (!confirmDelete(s.spec_name)) return
    try {
      await api.remove('spec', s.id)
      notify('指标已删除')
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('删除指标', e), 'err')
    }
  }

  const cycleSourcing = async (p: Product) => {
    const next = SOURCING_FLOW[(SOURCING_FLOW.indexOf(p.sourcing_status) + 1) % SOURCING_FLOW.length]
    try {
      await api.update('product', p.id, { sourcing_status: next })
      notify(`「${p.name}」寻源状态 → ${next}`)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage(`切换「${p.name}」寻源状态`, e), 'err')
    }
  }

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="so-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
          <div className="so-need-project-hint">本页不会默认使用第一个项目。</div>
        </div>
      </Panel>
    )
  }

  return (
    <>
      <PageTitle title="🔍 产品寻源中心" sub="每个产品对比多家品牌，逐项核对技术/功能/性能指标，记录问题" />
      <div className="panel so-mb" >
        <div className="panel-b so-toolbar" >
          <span className="so-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="so-meta-right">
            已寻源 {d.products.filter((p) => p.sourcing_status !== '待寻源').length} / {d.products.length}
          </span>
        </div>
      </div>

      {d.products.length === 0 && <div className="panel"><EmptyRow>该项目暂无产品，请先在「成本与报价中心」新增或导入产品</EmptyRow></div>}

      <AutoMatchPanel />

      <div className="grid-2">
        {d.products.map((p) => {
          const specs = p.specs || []
          const done = specs.filter((s) => ['满足', '优于'].includes(s.match_status)).length
          const bad = specs.filter((s) => ['偏差', '不满足'].includes(s.match_status)).length
          return (
            <Panel
              key={p.id}
              title={p.name}
              extra={
                <span
                  className={`tag click ${sourcingTag[p.sourcing_status] || 'gray'}`}
                  title="点击切换寻源状态"
                  onClick={() => void cycleSourcing(p)}
                >{p.sourcing_status} ⇄</span>
              }
            >
              <div className="so-hint-mb">
                {p.brand || '—'} {p.model || ''} · {p.manufacturer || '—'} · 已对比 {p.compared_count} 家品牌
              </div>
              <div className="progress-line so-progress-mb" >
                <Bar value={specs.length ? (done / specs.length) * 100 : 0} tone={bad ? 'amber' : done === specs.length && specs.length ? 'green' : ''} />
                <span className="pct">{specs.length ? Math.round((done / specs.length) * 100) : 0}%</span>
              </div>
              <div className="so-row-between">
                <span className="so-sub">
                  {specs.length ? `${specs.length} 项指标 · 满足/优于 ${done} · 偏差 ${bad}` : '暂无指标核对记录'}
                </span>
                <button className="op" onClick={() => setEditing({ product: p })}>＋ 新增指标</button>
              </div>
              {specs.length > 0 && (
                <table className="so-sm">
                  <thead><tr><th>类型</th><th>指标</th><th>招标要求</th><th>我方参数</th><th>核对</th><th></th></tr></thead>
                  <tbody>
                    {specs.map((s) => (
                      <tr key={s.id}>
                        <td>{s.spec_type}</td>
                        <td className="so-strong">{s.spec_name}</td>
                        <td className="so-muted">{s.requirement_value}</td>
                        <td className="so-muted">{s.our_value}</td>
                        <td><Tag tone={toneOf.match(s.match_status)}>{s.match_status}</Tag></td>
                        <td>
                          <div className="row-ops">
                            <span className="op" onClick={() => setEditing({ product: p, spec: s })}>编辑</span>
                            <span className="op danger" onClick={() => void delSpec(s)}>删</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          )
        })}
      </div>

      <SupplierSourcingPanel products={d.products} projectId={Number(pid) || 0} />

      {editing && (
        <FormModal
          title={editing.spec ? `编辑指标 · ${editing.spec.spec_name}` : `新增指标 · ${editing.product.name}`}
          fields={SPEC_FIELDS}
          initial={editing.spec || {}}
          onSubmit={saveSpec}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
