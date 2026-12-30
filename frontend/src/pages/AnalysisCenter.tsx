import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, EmptyBlock, LoadingBlock, notify } from '../components'
import { api, defaultTenant } from '../api'

/* ------------------------------------------------------------------
 * Phase 33.6 — Business / Technical / Price Workspace
 *
 * 三个路由（/analysis/business|technical|price）共享本组件，渲染的是
 * 同一个 Structured Tender Analysis 域的三个真实视图：
 *   同一 confirmed（或最新）版本 → 仅按 domain 过滤条目
 * 不存在三个复制引擎；评分投影（scoring projection）仍是独立能力。
 * ------------------------------------------------------------------ */

type AnalysisCategory = '技术' | '商务' | '价格'
type AnalysisDomain = 'TECHNICAL' | 'BUSINESS' | 'PRICE'

const DOMAIN_OF: Record<AnalysisCategory, AnalysisDomain> = {
  技术: 'TECHNICAL',
  商务: 'BUSINESS',
  价格: 'PRICE',
}

interface CategoryMeta {
  icon: string
  desc: string
}

const catMeta: Record<AnalysisCategory, CategoryMeta> = {
  技术: { icon: '⚙️', desc: '技术方案、技术指标、自主可控、三化、六性等评审内容解读与响应' },
  商务: { icon: '💼', desc: '资质、业绩、售后服务、进度安排等商务条款解读与响应' },
  价格: { icon: '💰', desc: '报价评分办法解读、价格策略与测算' },
}

interface CanonicalTender {
  tender_id: number
  code?: string | null
  title?: string | null
  status?: string | null
}

interface Evidence {
  id: number
  document_id?: number | null
  section_id?: number | null
  page_ref?: string | null
  location_ref?: string | null
  excerpt?: string | null
  source_digest?: string | null
  source_version?: string | null
  extraction_source?: string | null
}

interface AnalysisItem {
  id: number
  domain: AnalysisDomain
  requirement?: string | null
  mandatory?: boolean | null
  risk?: string | null
  response_strategy?: string | null
  status: string
  extraction_source?: string | null
  score_item_ids?: number[]
  strategy_ids?: number[]
  evidences?: Evidence[]
}

interface AnalysisVersion {
  id: number
  version_no: number
  status: string
  created_by?: string | null
  confirmed_by?: string | null
  confirmed_at?: string | null
  items?: AnalysisItem[]
}

interface AnalysisSummary {
  analysis_id: number | null
  version_count: number
  confirmed_version: AnalysisVersion | null
}

const TENANT = defaultTenant()

/** 状态 → Tag tone（CONFIRMED 绿 / PENDING_REVIEW 琥珀 / DRAFT 蓝 / SUPERSEDED 灰） */
function statusTone(status: string): string {
  if (status === 'CONFIRMED') return 'green'
  if (status === 'PENDING_REVIEW') return 'amber'
  if (status === 'DRAFT') return 'blue'
  return 'gray'
}

function EvidenceRow({ ev }: { ev: Evidence }) {
  // 出处定位：解析器未给出页码/位置时一律展示「未提供」，绝不伪造
  const loc = ev.page_ref
    ? `第 ${ev.page_ref} 页`
    : ev.location_ref
      ? String(ev.location_ref)
      : '位置未提供'
  return (
    <div className="an-ev">
      <span className="an-ev-loc">{loc}</span>
      {ev.excerpt && <span className="an-ev-excerpt">“{ev.excerpt}”</span>}
      {ev.extraction_source && <Tag tone="gray">{ev.extraction_source}</Tag>}
    </div>
  )
}

export interface AnalysisCenterProps {
  cat: AnalysisCategory
}

export default function AnalysisCenter({ cat }: AnalysisCenterProps) {
  const meta = catMeta[cat]
  const domain = DOMAIN_OF[cat]

  const [tenders, setTenders] = useState<CanonicalTender[] | null>(null)
  const [tenderId, setTenderId] = useState<number | null>(null)
  const [version, setVersion] = useState<AnalysisVersion | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const [reviewing, setReviewing] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  // 1) 拉取 canonical 招标列表
  useEffect(() => {
    let alive = true
    api.listCanonicalTenders(TENANT)
      .then((res: unknown) => {
        if (!alive) return
        const rows = (res as { items?: CanonicalTender[] }).items ?? []
        setTenders(rows)
        setTenderId((cur) => cur ?? rows[0]?.tender_id ?? null)
      })
      .catch((e: unknown) => {
        if (!alive) return
        setError(e instanceof Error ? e.message : '加载招标列表失败')
        setTenders([])
      })
    return () => { alive = false }
  }, [])

  // 2) 选中招标后：取 confirmed 版本（无 confirmed 则取最新版本），并加载其 items
  useEffect(() => {
    if (!tenderId) { setLoaded(tenders !== null); return }
    let alive = true
    setLoaded(false)
    setError(null)
    const run = async () => {
      const summary = (await api.getAnalysisSummary(tenderId, TENANT)) as unknown as AnalysisSummary
      let target = summary.confirmed_version
      if (!target && summary.version_count > 0) {
        const hist = (await api.listAnalysisVersions(tenderId, TENANT)) as unknown as { items?: AnalysisVersion[] }
        const rows = hist.items ?? []
        target = rows.length ? (rows[rows.length - 1] as AnalysisVersion) : null
      }
      if (!target) return null
      return (await api.getAnalysisVersion(tenderId, target.id, TENANT)) as unknown as AnalysisVersion
    }
    run()
      .then((v) => { if (alive) { setVersion(v); setLoaded(true) } })
      .catch((e: unknown) => {
        if (alive) {
          setError(e instanceof Error ? e.message : '加载分析数据失败')
          setVersion(null)
          setLoaded(true)
        }
      })
    return () => { alive = false }
  }, [tenderId, tenders, reloadKey])

  if (tenders === null) return <LoadingBlock />

  const items = (version?.items ?? []).filter((it) => it.domain === domain)

  // REPAIR-16：逐条评审。PENDING_REVIEW → CONFIRMED/REJECTED；
  // 版本确认要求所有条目已评审，此前 UI 没有这个入口，导致确认永远 409。
  const review = async (itemId: number, status: 'CONFIRMED' | 'REJECTED') => {
    setReviewing(itemId)
    try {
      await api.editAnalysisItem(itemId, { status }, TENANT)
      notify(status === 'CONFIRMED' ? '条目已通过' : '条目已驳回')
      setReloadKey((k) => k + 1)
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : '评审失败', 'err')
    } finally { setReviewing(null) }
  }

  return (
    <>
      <PageTitle title={`${meta.icon} ${cat}分析中心`} sub={meta.desc} />
      <div className="panel an-mb">
        <div className="panel-b an-row">
          <span className="an-label">当前招标：</span>
          <select
            className="an-select"
            value={tenderId ?? ''}
            onChange={(e) => setTenderId(Number(e.target.value))}
          >
            {tenders.map((t) => (
              <option key={t.tender_id} value={t.tender_id}>
                {t.title || t.code || `招标 #${t.tender_id}`}
              </option>
            ))}
          </select>
          {version && (
            <span className="an-ver">
              版本 v{version.version_no}
              <Tag tone={statusTone(version.status)}>{version.status}</Tag>
            </span>
          )}
        </div>
      </div>

      {error && <EmptyBlock>加载失败:{error}</EmptyBlock>}

      {!error && loaded && !version && (
        <EmptyBlock>
          当前招标尚无结构化分析数据。可先经「招标解析 → AI 草稿 → 人工确认」生成分析版本后在此查看。
        </EmptyBlock>
      )}

      {!error && loaded && version && items.length === 0 && (
        <EmptyBlock>当前版本无{cat}域（{domain}）条目。</EmptyBlock>
      )}

      {!error && (
        <div className="grid-2">
          {items.map((it) => (
            <Panel
              key={it.id}
              title={it.requirement ? String(it.requirement).slice(0, 60) : `条目 #${it.id}`}
              extra={
                <>
                  {it.mandatory ? <Tag tone="red">强制</Tag> : null}
                  <Tag tone={statusTone(it.status)}>{it.status}</Tag>
                  {it.extraction_source && <Tag tone="gray">{it.extraction_source}</Tag>}
                  {it.status === 'PENDING_REVIEW' && (
                    <>
                      <button className="btn ghost" data-testid={`an-pass-${it.id}`}
                              disabled={reviewing === it.id}
                              onClick={() => void review(it.id, 'CONFIRMED')}>通过</button>
                      <button className="btn ghost" data-testid={`an-reject-${it.id}`}
                              disabled={reviewing === it.id}
                              onClick={() => void review(it.id, 'REJECTED')}>驳回</button>
                    </>
                  )}
                </>
              }
            >
              <div className="an-req"><b>评审要求：</b>{it.requirement || '（未填写）'}</div>
              {it.risk && <div className="an-req"><b>风险：</b>{it.risk}</div>}
              <div className="an-subhead"><b>响应策略：</b></div>
              <div className="an-box">{it.response_strategy || '（待制定策略）'}</div>
              {(it.score_item_ids?.length || it.strategy_ids?.length) ? (
                <div className="an-links">
                  {it.score_item_ids?.length ? <span>关联评分项 {it.score_item_ids.length} 个</span> : null}
                  {it.strategy_ids?.length ? <span>关联策略 {it.strategy_ids.length} 个</span> : null}
                </div>
              ) : null}
              {it.evidences && it.evidences.length > 0 && (
                <>
                  <div className="an-subhead"><b>出处证据：</b></div>
                  {it.evidences.map((ev) => <EvidenceRow key={ev.id} ev={ev} />)}
                </>
              )}
            </Panel>
          ))}
        </div>
      )}
    </>
  )
}
