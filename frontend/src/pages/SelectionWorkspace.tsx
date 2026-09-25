import { useState, useEffect, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, EmptyBlock, notify, AddButton,
} from '../components'
import { api } from '../api'
import { defaultTenant } from '../api'
import type { Id } from '../api'

interface Tender { id: Id; title: string }
interface Product { id: Id; name: string; brand: string; model: string; manufacturer: string }
interface Req { id: Id; normalized_requirement: string; required_value: string | null; operator: string | null; enforcement: string; category: string | null; source_analysis_item_id: number | null }
interface Cand { id: Id; canonical_product_id: Id; product_name: string; brand: string; model: string; manufacturer: string }
interface Match {
  id: Id; requirement_id: Id; candidate_id: Id; actual_value: string | null
  comparison_operator: string | null; compliance_status: string | null
  ai_suggestion: string | null; human_decision: string | null; evidence_ref: string | null
  reviewed_by: string | null
}
interface Version {
  id: Id; version_no: number; status: string; source_analysis_version_id: number | null
  confirmed_by: string | null; requirements?: Req[]; candidates?: Cand[]; matches?: Match[]
}
interface AnalysisVer { id: Id; version_no: number; status: string; domain?: string }

const COMPLIANCE_TONE: Record<string, string> = {
  UNKNOWN: 'gray', COMPLIANT: 'green', PARTIAL: 'amber', DEVIATION: 'amber', NOT_COMPLIANT: 'red',
}
const ENFORCE_TONE: Record<string, string> = { HARD: 'red', WARNING: 'amber' }

export default function SelectionWorkspace() {
  const tenantId = defaultTenant()
  const [tenders, setTenders] = useState<Tender[]>([])
  const [tenderId, setTenderId] = useState<number | null>(null)
  const [products, setProducts] = useState<Product[]>([])
  const [analysisVers, setAnalysisVers] = useState<AnalysisVer[]>([])
  const [selection, setSelection] = useState<any>(null)
  const [versions, setVersions] = useState<Version[]>([])
  const [version, setVersion] = useState<Version | null>(null)
  const [busy, setBusy] = useState(false)
  const [matchInput, setMatchInput] = useState<Record<string, string>>({})
  const [reviewInput, setReviewInput] = useState<Record<string, { status: string; evidence: string }>>({})

  const loadTenders = useCallback(async () => {
    try {
      const r = await api.listCanonicalTenders(tenantId)
      const items: Tender[] = ((r?.items as any[]) || []).map((t: any) => ({
        id: t.tender_id ?? t.id, title: t.title,
      }))
      setTenders(items)
      if (!tenderId && items[0]) setTenderId(Number(items[0].id))
    } catch (e: any) { notify(`加载招标失败：${e?.message || e}`, 'err') }
  }, [tenantId, tenderId])

  const loadProducts = useCallback(async () => {
    try {
      const r = await api.listCanonicalProducts(tenantId)
      setProducts((r?.items || []).map((p: any) => ({
        id: p.id, name: p.name, brand: p.brand || '', model: p.model || '', manufacturer: p.manufacturer || '',
      })))
    } catch (e: any) { notify(`加载产品主数据失败：${e?.message || e}`, 'err') }
  }, [tenantId])

  const loadAnalysis = useCallback(async (tid: Id) => {
    try {
      const r = await api.listAnalysisVersions(tid, tenantId)
      setAnalysisVers(((r?.items as any[]) || []).map((a: any) => ({
        id: a.id, version_no: a.version_no, status: a.status, domain: a.domain,
      })))
    } catch (e: any) { notify(`加载分析版本失败：${e?.message || e}`, 'err') }
  }, [tenantId])

  const loadVersions = useCallback(async (selId: Id) => {
    const r = await api.getSelectionVersions(selId, tenantId)
    setVersions((r?.items || []).map((v: any) => ({
      id: v.id, version_no: v.version_no, status: v.status,
      source_analysis_version_id: v.source_analysis_version_id, confirmed_by: v.confirmed_by,
    })))
  }, [tenantId])

  const loadVersion = useCallback(async (vid: Id) => {
    const v = await api.getSelectionVersion(vid, tenantId)
    setVersion(v)
  }, [tenantId])

  useEffect(() => { loadTenders(); loadProducts() }, [loadTenders, loadProducts])

  const ensureSelection = async () => {
    if (!tenderId) return
    setBusy(true)
    try {
      const sel = await api.ensureSelection(tenderId, tenantId)
      setSelection(sel)
      await loadVersions(sel.id)
      await loadAnalysis(tenderId)
      notify('选型工作区已就绪')
    } catch (e: any) { notify(`确保选型失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const createVersion = async (analysisVersionId: Id | null) => {
    if (!selection) return
    setBusy(true)
    try {
      const v = await api.createSelectionVersion(selection.id, { source_analysis_version_id: analysisVersionId }, tenantId)
      await loadVersions(selection.id)
      await loadVersion(v.id)
      notify('已创建选型版本（DRAFT）')
    } catch (e: any) { notify(`创建版本失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const buildRequirements = async () => {
    if (!version) return
    setBusy(true)
    try {
      const r = await api.buildSelectionRequirements(version.id, version.source_analysis_version_id!, tenantId)
      notify(`已从已确认技术分析构建 ${r?.count || 0} 条需求`)
      await loadVersion(version.id)
    } catch (e: any) { notify(`构建需求失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const addCandidate = async (productId: Id) => {
    if (!version) return
    setBusy(true)
    try {
      await api.addSelectionCandidate(version.id, productId, tenantId)
      await loadVersion(version.id)
      notify('已添加候选产品')
    } catch (e: any) { notify(`添加候选失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const evaluateMatch = async (reqId: Id, candId: Id, actual: string, op: string) => {
    if (!version) return
    setBusy(true)
    try {
      await api.upsertSelectionMatch(version.id, {
        requirement_id: reqId, candidate_id: candId, actual_value: actual, comparison_operator: op,
      }, tenantId)
      await loadVersion(version.id)
    } catch (e: any) { notify(`评估匹配失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const reviewMatch = async (matchId: Id, status: string, evidence: string) => {
    if (!version) return
    setBusy(true)
    try {
      await api.reviewSelectionMatch(matchId, { status, evidence_ref: evidence }, tenantId)
      await loadVersion(version.id)
      notify('人工复核已记录（正式合规状态）')
    } catch (e: any) { notify(`复核失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const submitVersion = async () => {
    if (!version) return
    setBusy(true)
    try {
      await api.submitSelectionVersion(version.id, tenantId)
      await loadVersion(version.id)
      notify('版本已提交评审（REVIEWING）')
    } catch (e: any) { notify(`提交失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const confirmVersion = async (candidateId: Id) => {
    if (!version) return
    setBusy(true)
    try {
      await api.confirmSelectionVersion(version.id, candidateId, 'Phase 35 工作台确认', tenantId)
      await loadVersion(version.id)
      if (selection) await loadVersions(selection.id)
      notify('选型已确认（生成不可变快照）')
    } catch (e: any) { notify(`确认失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const createRevision = async () => {
    if (!version) return
    setBusy(true)
    try {
      const v = await api.createSelectionRevision(version.id, tenantId)
      if (selection) await loadVersions(selection.id)
      await loadVersion(v.id)
      notify('已派生修订版本（DRAFT）')
    } catch (e: any) { notify(`改选失败：${e?.message || e}`, 'err') }
    finally { setBusy(false) }
  }

  const reqs = version?.requirements || []
  const cands = version?.candidates || []
  const matches = version?.matches || []

  return (
    <>
      <PageTitle title="🎯 产品选型工作台" sub="Phase 35 canonical：CONFIRMED+TECHNICAL 需求 → 候选 → 确定性匹配 → 两级人工确认 → 不可变快照" />
      <div className="panel sel-mb">
        <div className="panel-b sel-toolbar" data-testid="sel-tender-bar">
          <span className="sel-label">招标：</span>
          <select
            className="sel-input"
            data-testid="sel-tender-select"
            value={tenderId ?? ''}
            onChange={(e) => setTenderId(Number(e.target.value))}
          >
            {tenders.map((t) => <option key={t.id} value={Number(t.id)}>{t.title}</option>)}
          </select>
          <button className="sel-btn" data-testid="sel-ensure" onClick={ensureSelection} disabled={busy || !tenderId}>
            确保/刷新选型
          </button>
          <span className="sel-meta-right" data-testid="sel-version-count">
            {versions.length ? `版本 ${versions.length} 个` : '尚无版本'}
          </span>
        </div>
      </div>

      {!selection && (
        <EmptyBlock>选择一个招标并点击「确保/刷新选型」开始 Phase 35 选型工作流。</EmptyBlock>
      )}

      {selection && (
        <>
          {/* 版本管理 */}
          <Panel title="选型版本" extra={
            <span data-testid="sel-status">{version ? version.status : '—'}</span>
          }>
            <div className="sel-vlist" data-testid="sel-version-list">
              {versions.map((v) => (
                <button
                  key={v.id}
                  className={`sel-vchip ${version?.id === v.id ? 'active' : ''}`}
                  data-testid={`sel-version-${v.id}`}
                  onClick={() => loadVersion(v.id)}
                >
                  v{v.version_no} <Tag tone={v.status === 'CONFIRMED' ? 'green' : v.status === 'SUPERSEDED' ? 'gray' : 'amber'}>{v.status}</Tag>
                </button>
              ))}
              <AddButton onClick={() => {
                const av = analysisVers.find((a) => a.status === 'CONFIRMED')
                createVersion(av ? av.id : null)
              }}>+ 新建版本</AddButton>
            </div>
            {version && version.source_analysis_version_id == null && (
              <div className="sel-note" data-testid="sel-no-analysis">
                当前版本未绑定已确认技术分析；请先绑定或通过「构建需求」拉取 CONFIRMED+TECHNICAL 条目。
              </div>
            )}
          </Panel>

          {version && (
            <>
              {/* 需求 + 候选 + 匹配 */}
              <div className="grid-2-1">
                <Panel title="选型需求（仅引用上游 CONFIRMED+TECHNICAL）" extra={
                  <button className="sel-btn" data-testid="sel-build-req" onClick={buildRequirements}
                    disabled={busy || !version.source_analysis_version_id}>
                    从确认技术分析构建
                  </button>
                }>
                  {reqs.length === 0 && <EmptyBlock>暂无需求，点击右上「从确认技术分析构建」。</EmptyBlock>}
                  <table className="sel-table" data-testid="sel-req-table">
                    <thead><tr><th>需求</th><th>要求值</th><th>运算符</th><th>强制</th></tr></thead>
                    <tbody>
                      {reqs.map((r) => (
                        <tr key={r.id} data-testid={`sel-req-${r.id}`}>
                          <td className="sel-strong">{r.normalized_requirement}</td>
                          <td>{r.required_value ?? '—'}</td>
                          <td>{r.operator ?? 'eq'}</td>
                          <td><Tag tone={ENFORCE_TONE[r.enforcement] || 'gray'}>{r.enforcement}</Tag></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Panel>

                <Panel title="候选产品（冻结品牌/型号/厂家）">
                  <div className="sel-toolbar" data-testid="sel-cand-bar">
                    <select className="sel-input" data-testid="sel-product-select"
                      defaultValue="">
                      <option value="" disabled>选择 canonical 产品…</option>
                      {products.map((p) => (
                        <option key={p.id} value={Number(p.id)}>{p.name}（{p.brand} {p.model}）</option>
                      ))}
                    </select>
                    <button className="sel-btn" data-testid="sel-add-cand" onClick={() => {
                      const sel = (document.querySelector('[data-testid=sel-product-select]') as HTMLSelectElement)
                      if (sel && sel.value) addCandidate(Number(sel.value))
                    }} disabled={busy}>添加候选</button>
                  </div>
                  <table className="sel-table" data-testid="sel-cand-table">
                    <thead><tr><th>产品</th><th>品牌/型号</th><th>厂家</th></tr></thead>
                    <tbody>
                      {cands.map((c) => (
                        <tr key={c.id} data-testid={`sel-cand-${c.id}`}>
                          <td className="sel-strong">{c.product_name}</td>
                          <td>{c.brand} {c.model}</td>
                          <td>{c.manufacturer}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Panel>
              </div>

              {/* 指标匹配 + 人工复核 */}
              <Panel title="指标匹配与人工复核（LEVEL1）">
                {reqs.length === 0 || cands.length === 0 ? (
                  <EmptyBlock>先构建需求并添加候选，方可进行匹配评估与复核。</EmptyBlock>
                ) : (
                  <table className="sel-table" data-testid="sel-match-table">
                    <thead><tr><th>需求</th><th>候选</th><th>实测值</th><th>运算符</th><th>合规状态</th><th>AI 建议</th><th>人工复核</th></tr></thead>
                    <tbody>
                      {reqs.flatMap((r) => cands.map((c) => {
                        const m = matches.find((x) => x.requirement_id === r.id && x.candidate_id === c.id)
                        const key = `${r.id}-${c.id}`
                        const rv = reviewInput[key] || { status: 'COMPLIANT', evidence: '' }
                        return (
                          <tr key={key} data-testid={`sel-match-${m?.id ?? key}`}>
                            <td className="sel-strong">{r.normalized_requirement}</td>
                            <td>{c.product_name}</td>
                            <td>
                              <input className="sel-input sel-input-sm" data-testid={`sel-actual-${key}`}
                                placeholder="实测值" value={matchInput[key] ?? (m?.actual_value ?? '')}
                                onChange={(e) => setMatchInput({ ...matchInput, [key]: e.target.value })} />
                            </td>
                            <td>
                              <select className="sel-input sel-input-sm" data-testid={`sel-op-${key}`}
                                defaultValue={m?.comparison_operator ?? '>='}
                                onChange={(e) => setMatchInput({ ...matchInput, [`${key}__op`]: e.target.value })}>
                                <option value="eq">等同</option>
                                <option value=">=">≥</option>
                                <option value="<=">≤</option>
                                <option value="range">区间</option>
                                <option value="bool">布尔/存在</option>
                              </select>
                            </td>
                            <td>
                              <Tag tone={COMPLIANCE_TONE[m?.compliance_status ?? 'UNKNOWN'] || 'gray'}>
                                {m?.compliance_status ?? 'UNKNOWN'}
                              </Tag>
                              {m?.human_decision && (
                                <span className="sel-muted-sm">
                                  {' · '}{typeof m.human_decision === 'string'
                                    ? m.human_decision
                                    : `${(m.human_decision as Record<string, unknown>).status ?? ''}（by ${(m.human_decision as Record<string, unknown>).reviewed_by ?? '—'}）`}
                                </span>
                              )}
                            </td>
                            <td className="sel-muted-sm">{m?.ai_suggestion ? '有' : '—'}</td>
                            <td>
                              <div className="sel-review-row" data-testid={`sel-review-${key}`}>
                                <select className="sel-input sel-input-sm"
                                  value={rv.status}
                                  onChange={(e) => setReviewInput({ ...reviewInput, [key]: { ...rv, status: e.target.value } })}>
                                  <option value="COMPLIANT">COMPLIANT</option>
                                  <option value="PARTIAL">PARTIAL</option>
                                  <option value="DEVIATION">DEVIATION</option>
                                  <option value="NOT_COMPLIANT">NOT_COMPLIANT</option>
                                </select>
                                <input className="sel-input sel-input-sm" placeholder="证据溯源"
                                  data-testid={`sel-evidence-${key}`}
                                  value={rv.evidence}
                                  onChange={(e) => setReviewInput({ ...reviewInput, [key]: { ...rv, evidence: e.target.value } })} />
                                <button className="sel-btn sel-btn-sm" data-testid={`sel-eval-${key}`}
                                  onClick={() => evaluateMatch(r.id, c.id, matchInput[key] ?? m?.actual_value ?? '', matchInput[`${key}__op`] ?? m?.comparison_operator ?? '>=')}
                                  disabled={busy}>评估</button>
                                <button className="sel-btn sel-btn-sm" data-testid={`sel-review-btn-${key}`}
                                  onClick={() => reviewMatch(m!.id, rv.status, rv.evidence)} disabled={busy || !m}>复核</button>
                              </div>
                            </td>
                          </tr>
                        )
                      }))}
                    </tbody>
                  </table>
                )}
              </Panel>

              {/* 生命周期操作 */}
              <Panel title="生命周期与确认（LEVEL2）">
                <div className="sel-toolbar" data-testid="sel-lifecycle-bar">
                  <button className="sel-btn" data-testid="sel-submit" onClick={submitVersion}
                    disabled={busy || version.status !== 'DRAFT'}>提交评审</button>
                  <button className="sel-btn" data-testid="sel-revision" onClick={createRevision}
                    disabled={busy || version.status !== 'CONFIRMED'}>改选（派生新版本）</button>
                  <span className="sel-muted-sm">
                    {cands.length === 0 ? '需先添加候选' : '确认将基于所选候选生成不可变快照'}
                  </span>
                </div>
                {cands.length > 0 && version.status === 'REVIEWING' && (
                  <div className="sel-toolbar" data-testid="sel-confirm-bar">
                    <span className="sel-label">确认候选：</span>
                    <select className="sel-input" data-testid="sel-confirm-cand" defaultValue="">
                      <option value="" disabled>选择候选…</option>
                      {cands.map((c) => <option key={c.id} value={Number(c.id)}>{c.product_name}</option>)}
                    </select>
                    <button className="sel-btn sel-btn-primary" data-testid="sel-confirm"
                      onClick={() => {
                        const sel = (document.querySelector('[data-testid=sel-confirm-cand]') as HTMLSelectElement)
                        if (sel && sel.value) confirmVersion(Number(sel.value))
                      }} disabled={busy}>+ 确认选型（生成快照）</button>
                  </div>
                )}
                {version.status === 'CONFIRMED' && (
                  <div className="sel-note sel-ok" data-testid="sel-confirmed-note">
                    本版本已确认（CONFIRMED），权威选型 = 当前 CONFIRMED 版本。selected_by={version.confirmed_by ?? '—'}（服务端派生）。
                  </div>
                )}
              </Panel>
            </>
          )}
        </>
      )}
    </>
  )
}
