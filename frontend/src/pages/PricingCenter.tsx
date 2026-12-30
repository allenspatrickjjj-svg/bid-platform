import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import { useProjectScope } from '../hooks/useProjectScope'
import { PageTitle, Panel, EmptyBlock, LoadingBlock, notify } from '../components'

/**
 * 成本报价中心（REPAIR-02）
 *
 * 真数据：招标（canonical）→ 报价版本 → 分项明细 → 服务端确定性算价。
 * 金额全部读服务端返回字段，前端不做汇总/算术。
 * 没有后端支撑的板块（成本模型 / 竞争分析 / 风险检查）显式标注未接入，不放假数据。
 */

type Tender = { tender_id: number; biz_project_id: number; title: string; code: string; status: string }
type Item = {
  id: number; line_no: number; name: string; unit: string; quantity: string
  unit_cost?: string; unit_bid_price?: string
  line_net_excl_tax?: string; line_net_incl_tax?: string
  line_cost_excl_tax?: string; markup_pct?: string
}
type Version = {
  id: number; version_no: number; status: string; currency: string
  created_by?: string; created_at?: string; calculation_digest?: string
  source_analysis_version_id?: number | null
  source_analysis_status_snapshot?: string | null
  items?: Item[]; calculation_result?: Record<string, unknown> | null
}
type AnalysisVersion = { id: number; version_no: number; status: string }

const STATUS_LABEL: Record<string, string> = {
  DRAFT: '草稿', SUBMITTED: '已提交', REVIEWED: '已评审', LOCKED: '已锁定', SUPERSEDED: '已作废',
}

const money = (v?: string | number | null) => {
  if (v == null || v === '') return '—'
  const n = Number(v)
  return Number.isFinite(n)
    ? n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : String(v)
}

export default function PricingCenter() {
  const route = useParams()
  const routeId = Number(route.projectId)
  const { projectId } = useProjectScope(Number.isFinite(routeId) && routeId > 0 ? routeId : undefined)

  const [tenders, setTenders] = useState<Tender[]>([])
  const [tenderId, setTenderId] = useState<number | null>(null)
  const [versions, setVersions] = useState<Version[]>([])
  const [activeId, setActiveId] = useState<number | null>(null)
  const [detail, setDetail] = useState<Version | null>(null)
  const [phase, setPhase] = useState<'loading' | 'ready' | 'empty' | 'error' | 'no-project'>('loading')
  const [errText, setErrText] = useState('')
  const [busy, setBusy] = useState('')
  const [form, setForm] = useState({ name: '', unit: '台', quantity: '1', unit_cost: '', unit_bid_price: '' })
  // REPAIR-17：报价绑定 CONFIRMED 分析版本（同招标校验由服务端强制）
  const [confirmedAvs, setConfirmedAvs] = useState<AnalysisVersion[]>([])
  const [bindTarget, setBindTarget] = useState('')

  const loadTenders = useCallback(async () => {
    if (!projectId) { setPhase('no-project'); return }
    setPhase('loading'); setErrText('')
    try {
      const r = await api.listCanonicalTenders() as unknown as { items?: Tender[] } | Tender[]
      const all = Array.isArray(r) ? r : (r.items || [])
      const mine = all.filter((t) => Number(t.biz_project_id) === Number(projectId))
      setTenders(mine)
      if (mine.length === 0) {
        setPhase('empty'); setTenderId(null); setVersions([]); setDetail(null); return
      }
      setTenderId((prev) => mine.find((t) => t.tender_id === prev)?.tender_id ?? mine[0]!.tender_id)
    } catch (e: any) {
      setPhase('error'); setErrText(e?.message || '招标加载失败')
    }
  }, [projectId])

  const loadVersions = useCallback(async (tid: number) => {
    try {
      const r = await api.listQuoteVersions(tid) as unknown as { items?: Version[] }
      const vs = r.items || []
      setVersions(vs)
      if (vs.length === 0) { setActiveId(null); setDetail(null); setPhase('empty'); return }
      setActiveId((prev) => (prev && vs.some((v) => v.id === prev) ? prev : vs[vs.length - 1]!.id))
      setPhase('ready')
    } catch (e: any) {
      setPhase('error'); setErrText(e?.message || '报价版本加载失败')
    }
  }, [])

  const loadDetail = useCallback(async (vid: number) => {
    try { setDetail(await api.getQuoteVersion(vid) as unknown as Version) }
    catch (e: any) { notify(e?.message || '明细加载失败', 'err') }
  }, [])

  useEffect(() => { void loadTenders() }, [loadTenders])
  useEffect(() => { if (tenderId) void loadVersions(tenderId) }, [tenderId, loadVersions])
  useEffect(() => {
    if (!tenderId) { setConfirmedAvs([]); return }
    let alive = true
    api.listAnalysisVersions(tenderId)
      .then((r: any) => {
        if (!alive) return
        const rows = (r?.items || []) as AnalysisVersion[]
        const conf = rows.filter((x) => x.status === 'CONFIRMED')
        setConfirmedAvs(conf)
        setBindTarget(conf.length ? String(conf[conf.length - 1]!.id) : '')
      })
      .catch(() => { if (alive) setConfirmedAvs([]) })
    return () => { alive = false }
  }, [tenderId])
  useEffect(() => { if (activeId) void loadDetail(activeId) }, [activeId, loadDetail])

  const createVersion = async () => {
    if (!tenderId) return
    const qty = Number(form.quantity)
    if (!form.name.trim() || !Number.isFinite(qty) || qty <= 0) {
      notify('请填写分项名称与有效数量', 'err'); return
    }
    setBusy('创建中…')
    try {
      const items = [{
        line_no: 1, name: form.name.trim(), unit: form.unit || '项', quantity: qty,
        unit_cost: form.unit_cost === '' ? 0 : Number(form.unit_cost),
        ...(form.unit_bid_price === '' ? {} : { unit_bid_price: Number(form.unit_bid_price) }),
      }]
      const v = await api.createQuoteVersion(tenderId, { items }) as unknown as Version
      notify(`已创建报价版本 v${v.version_no ?? ''}`)
      setForm({ name: '', unit: '台', quantity: '1', unit_cost: '', unit_bid_price: '' })
      await loadVersions(tenderId)
      setActiveId(v.id)
      await loadDetail(v.id)
    } catch (e: any) { notify(e?.message || '创建失败', 'err') }
    finally { setBusy('') }
  }

  const bindAnalysis = async () => {
    if (!detail || !bindTarget) return
    setBusy('绑定中…')
    try {
      await api.bindQuoteAnalysis(detail.id, Number(bindTarget))
      notify('已绑定分析版本')
      await loadDetail(detail.id)
    } catch (e: any) {
      notify(`绑定失败：${e?.message || ''}`, 'err')
    } finally { setBusy('') }
  }

  const act = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label)
    try {
      await fn()
      notify(`${label}成功`)
      if (activeId) await loadDetail(activeId)
      if (tenderId) await loadVersions(tenderId)
    } catch (e: any) { notify(`${label}失败：${e?.message || ''}`, 'err') }
    finally { setBusy('') }
  }

  const totals = useMemo(() => {
    const it = detail?.items || []
    const sum = (k: keyof Item) => it.reduce((n, x) => n + (Number(x[k]) || 0), 0)
    return { count: it.length, net: sum('line_net_excl_tax'), cost: sum('line_cost_excl_tax') }
  }, [detail])

  return (
    <>
      <PageTitle title="成本报价中心"
                 sub={projectId ? `项目 #${projectId} · 真实报价版本与服务端算价` : '未选择项目'} />

      <Panel title="招标与版本">
        {phase === 'no-project' && <EmptyBlock>请先在项目上下文里选择一个项目</EmptyBlock>}
        {phase === 'loading' && <LoadingBlock />}
        {phase === 'error' && (
          <div data-testid="pc-error" className="sw-note" style={{ borderColor: 'var(--danger,#d9534f)' }}>
            加载失败：{errText}
            <button className="btn" style={{ marginLeft: 8 }} onClick={() => void loadTenders()}>重试</button>
          </div>
        )}
        {phase === 'empty' && tenders.length === 0 && (
          <div data-testid="pc-empty"><EmptyBlock>该项目下没有招标，无法建立报价版本</EmptyBlock></div>
        )}

        {tenders.length > 0 && (
          <div className="form-grid" style={{ marginBottom: 10 }}>
            <label className="field">
              <span>招标</span>
              <select data-testid="pc-tender" value={tenderId ?? ''}
                      onChange={(e) => setTenderId(Number(e.target.value))}>
                {tenders.map((t) => (
                  <option key={t.tender_id} value={t.tender_id}>{t.code} · {t.title}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>报价版本</span>
              <select data-testid="pc-version" value={activeId ?? ''}
                      onChange={(e) => setActiveId(Number(e.target.value))}
                      disabled={versions.length === 0}>
                {versions.length === 0 && <option value="">（暂无版本）</option>}
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>v{v.version_no} · {STATUS_LABEL[v.status] || v.status}</option>
                ))}
              </select>
            </label>
            <div className="field">
              <span>&nbsp;</span>
              <button className="btn ghost" data-testid="pc-reload"
                      onClick={() => { if (tenderId) void loadVersions(tenderId) }}>刷新版本</button>
            </div>
          </div>
        )}
      </Panel>

      {tenderId && (
        <Panel title="新建报价版本（真实写入）">
          <div className="form-grid">
            <label className="field"><span>分项名称</span>
              <input data-testid="pc-new-name" value={form.name}
                     onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="如：网络交换机" /></label>
            <label className="field"><span>单位</span>
              <input data-testid="pc-new-unit" value={form.unit}
                     onChange={(e) => setForm({ ...form, unit: e.target.value })} /></label>
            <label className="field"><span>数量</span>
              <input data-testid="pc-new-qty" type="number" min="1" value={form.quantity}
                     onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></label>
            <label className="field"><span>单位成本</span>
              <input data-testid="pc-new-cost" type="number" min="0" value={form.unit_cost}
                     onChange={(e) => setForm({ ...form, unit_cost: e.target.value })} /></label>
            <label className="field"><span>投标单价</span>
              <input data-testid="pc-new-price" type="number" min="0" value={form.unit_bid_price}
                     onChange={(e) => setForm({ ...form, unit_bid_price: e.target.value })} /></label>
          </div>
          <div className="sw-tools">
            <button className="btn" data-testid="pc-create" onClick={createVersion} disabled={!!busy}>
              {busy || '创建草稿版本'}
            </button>
            <span className="sw-note">金额由服务端计算；创建后点「重新计算」生成确定性结果</span>
          </div>
        </Panel>
      )}

      {detail && (
        <Panel title={`版本 v${detail.version_no} 明细（${STATUS_LABEL[detail.status] || detail.status}）`}>
          <div className="sw-tools" style={{ marginBottom: 8 }}>
            <button className="btn ghost" data-testid="pc-calc"
                    onClick={() => void act('重新计算', () => api.calculateQuoteVersion(detail.id))}
                    disabled={!!busy}>重新计算</button>
            <button className="btn ghost" data-testid="pc-submit"
                    onClick={() => void act('提交评审', () => api.submitQuoteVersion(detail.id))}
                    disabled={!!busy || detail.status !== 'DRAFT'}>提交评审</button>
            <span className="sw-note" data-testid="pc-totals">
              分项 {totals.count} 条 · 不含税净额 {money(totals.net)} {detail.currency}
              {detail.calculation_digest ? ` · 算价摘要 ${String(detail.calculation_digest).slice(0, 10)}` : ' · 尚未算价'}
            </span>
          </div>
          <div className="form-grid" style={{ marginBottom: 8 }}>
            <div className="field" style={{ gridColumn: 'span 2' }}>
              <span>定价输入（分析版本）</span>
              {detail.source_analysis_version_id ? (
                <div data-testid="pc-bound" className="sw-note">
                  已绑定分析版本 #{detail.source_analysis_version_id}
                  （{detail.source_analysis_status_snapshot || 'CONFIRMED'}）· 同一招标校验由服务端强制
                </div>
              ) : confirmedAvs.length === 0 ? (
                <div data-testid="pc-no-analysis" className="sw-note">
                  该招标暂无 CONFIRMED 分析版本，无法绑定（草稿不得作为正式定价输入）
                </div>
              ) : (
                <div className="sw-tools">
                  <select data-testid="pc-bind-select" value={bindTarget}
                          onChange={(e) => setBindTarget(e.target.value)}>
                    {confirmedAvs.map((a) => (
                      <option key={a.id} value={a.id}>v{a.version_no} · {a.status}</option>
                    ))}
                  </select>
                  <button className="btn" data-testid="pc-bind" disabled={!!busy}
                          onClick={() => void bindAnalysis()}>绑定分析版本</button>
                </div>
              )}
            </div>
          </div>
          {(detail.items || []).length === 0
            ? <EmptyBlock>该版本没有分项</EmptyBlock>
            : (
              <div className="sw-scroll">
                <table data-testid="pc-items">
                  <thead>
                    <tr><th>#</th><th>名称</th><th>单位</th><th>数量</th><th>单位成本</th>
                      <th>不含税净额</th><th>含税净额</th><th>加成率</th></tr>
                  </thead>
                  <tbody>
                    {(detail.items || []).map((it) => (
                      <tr key={it.id}>
                        <td>{it.line_no}</td><td>{it.name}</td><td>{it.unit}</td><td>{it.quantity}</td>
                        <td>{money(it.unit_cost)}</td>
                        <td>{money(it.line_net_excl_tax)}</td>
                        <td>{money(it.line_net_incl_tax)}</td>
                        <td>{it.markup_pct == null ? '—' : `${it.markup_pct}%`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </Panel>
      )}

      <Panel title="成本模型 / 竞争分析 / 风险检查">
        <div data-testid="pc-not-wired" className="sw-note">
          这三个板块暂无后端服务，本次不展示任何模拟数据。
          报价版本与分项明细已接入真实接口（/api/pricing/*）。
        </div>
      </Panel>
    </>
  )
}
