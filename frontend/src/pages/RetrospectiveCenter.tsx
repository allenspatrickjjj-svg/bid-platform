import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, EmptyBlock, LoadingBlock } from '../components'
import { api, defaultTenant, type Id } from '../api'

const TENANT = defaultTenant()

interface Tender {
  id: Id
  title: string
  tenderer?: string | null
  status: string
}

interface KnowledgeBase {
  id: Id
  code?: string | null
  document_count?: number
  retrospective_count?: number
}

interface KbDocument {
  id: Id
  title: string
  source?: string | null
  created_at?: string | null
}

interface FlywheelResult {
  review_id?: Id | null
  simulation_id?: Id | null
}

interface DepositResult {
  deposited?: boolean
  knowledge_document_ids?: Id[]
}

/**
 * V1.0-23/24 飞轮复盘 → 知识回流页（闭环末段）。
 *
 * 链路：飞轮编排（Ops→Review→Simulation）→ 人工 Accept → 复盘沉淀到投标经验库。
 * 【Knowledge Gate】「沉淀到经验库」按钮是显式人工确认动作（confirmed=true）；
 * 飞轮 run() 本身绝不沉淀。
 */
export default function RetrospectiveCenter() {
  const [tenders, setTenders] = useState<Tender[]>([])
  const [bases, setBases] = useState<KnowledgeBase[]>([])
  const [docs, setDocs] = useState<KbDocument[]>([])
  const [, setSelectedKb] = useState<Id | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      const [ts, bs] = await Promise.all([
        api.listTenders(TENANT) as unknown as Promise<Tender[]>,
        api.listKnowledgeBases(TENANT) as unknown as Promise<KnowledgeBase[]>,
      ])
      setTenders(ts)
      setBases(bs)
      const exp = bs.find((b) => b.code === 'bid-experience')
      if (exp) {
        setSelectedKb(exp.id)
        setDocs((await api.listKbDocuments(exp.id, TENANT)) as unknown as KbDocument[])
      }
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { void load() }, [])

  const runFlywheel = async (t: Tender) => {
    setBusy(`run-${t.id}`)
    try {
      const r = (await api.runFlywheel(TENANT, t.id)) as unknown as FlywheelResult
      notify(`飞轮编排完成：评审${r.review_id ? '#' + r.review_id : '（无方案）'} · 模拟${r.simulation_id ? '#' + r.simulation_id : '（无方案）'} · 未沉淀知识（待人工确认）`, 'ok')
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '飞轮编排失败', 'err')
    } finally { setBusy(null) }
  }

  const deposit = async (t: Tender) => {
    if (!window.confirm(`确认对「${t.title}」执行人工 Accept 后复盘沉淀？\n\n该动作表示结果已通过人工审核，复盘经验将写入企业投标经验库。`)) return
    setBusy(`dep-${t.id}`)
    try {
      const r = (await api.depositKnowledge(TENANT, t.id)) as unknown as DepositResult
      if (r.deposited) notify(`复盘已沉淀到投标经验库（文档 #${(r.knowledge_document_ids || []).join(',')}）`, 'ok')
      else notify('未产生沉淀文档', 'err')
      await load()
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '沉淀失败', 'err')
    } finally { setBusy(null) }
  }

  const expKb = bases.find((b) => b.code === 'bid-experience')
  const totalRetro = bases.reduce((s, b) => s + (b.retrospective_count || 0), 0)

  return (
    <>
      <PageTitle title="🔄 飞轮复盘与知识回流"
        sub="投标结果复盘 → 经验沉淀到企业投标经验库，形成「更多项目 → 更多知识 → 更强方案」飞轮" />

      <div className="grid-4 rc-gap-b">
        <StatCard label="在库招标" value={tenders.length} tone="blue" />
        <StatCard label="投标经验库" value={expKb ? expKb.document_count : 0} tone="teal" />
        <StatCard label="复盘沉淀文档" value={totalRetro} tone="green" />
        <StatCard label="知识库总数" value={bases.length} tone="purple" />
      </div>

      <RetroPanel tenders={tenders} />

      <CaseCenterPanel />

      <div className="grid-2">
        <Panel title="投标项目（飞轮编排 + 复盘沉淀）">
          {loading ? <LoadingBlock /> : tenders.length === 0 ? (
            <EmptyBlock>暂无招标项目</EmptyBlock>
          ) : (
            <table>
              <thead><tr><th>招标</th><th>状态</th><th className="rc-col-ops">操作</th></tr></thead>
              <tbody>
                {tenders.map((t) => (
                  <tr key={t.id}>
                    <td>
                      <div className="rc-strong">{t.title}</div>
                      <div className="rc-meta">{t.tenderer || '—'}</div>
                    </td>
                    <td><Tag tone={t.status === 'active' ? 'green' : 'gray'}>{t.status}</Tag></td>
                    <td>
                      <span className="btn sm rc-mr"
                        onClick={() => void runFlywheel(t)}>
                        {busy === `run-${t.id}` ? '编排中…' : '▶ 飞轮编排'}
                      </span>
                      <span className="btn sm primary"
                        onClick={() => void deposit(t)}>
                        {busy === `dep-${t.id}` ? '沉淀中…' : '✓ 人工确认并沉淀'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="rc-note">
            🔒 <b>Knowledge Gate</b>：飞轮编排只做分析/评审/模拟，<b>不沉淀知识</b>；
            只有「人工确认并沉淀」（Human Accept）后，复盘经验才写入企业投标经验库。
          </div>
        </Panel>

        <Panel title="企业投标经验库（复盘沉淀）" extra={expKb ? <Tag tone="teal">{expKb.document_count} 篇</Tag> : null}>
          {!expKb ? (
            <EmptyBlock>投标经验库尚未生成。<br />对任一已中/已结项招标执行「人工确认并沉淀」后自动创建。</EmptyBlock>
          ) : docs.length === 0 ? (
            <EmptyBlock>经验库已创建，暂无复盘文档</EmptyBlock>
          ) : (
            <div>
              {docs.map((d) => (
                <div key={d.id} className="card rc-card">
                  <div className="rc-row-between">
                    <span className="rc-strong">{d.title}</span>
                    <Tag tone="green">复盘</Tag>
                  </div>
                  <div className="rc-sub">
                    来源：{d.source} · {d.created_at}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </>
  )
}

/* ------------------------------------------------------------------
 * REPAIR-47A-08 — 案例中心（复盘 → 案例投影的读取面）
 *
 * 后端 `GET /api/cases` 只返回 source_retrospective_id 非空的案例，即
 * 「已确认复盘」投影出的成功/失败案例；unknown 结果不生成案例。
 * 此前该读取面无前端入口（U 类），本面板把它接入，使「复盘 → 案例」
 * 可在界面上被验证，而不是只能靠接口断言。
 * ------------------------------------------------------------------ */
interface CaseRow {
  kind: 'success' | 'failure'
  case_id: number
  title: string
  tender_id?: number | null
  biz_project_id?: number | null
  retrospective_id?: number | null
  approval?: string | null
}

function CaseCenterPanel() {
  const [kind, setKind] = useState<'' | 'success' | 'failure'>('')
  const [rows, setRows] = useState<CaseRow[]>([])
  const [total, setTotal] = useState(0)
  const [cur, setCur] = useState<Record<string, any> | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async (k: '' | 'success' | 'failure') => {
    setLoading(true)
    try {
      const q = `?limit=50${k ? `&kind=${k}` : ''}`
      const r = (await api.listCases(q)) as unknown as { items: CaseRow[]; total: number }
      setRows(r.items || [])
      setTotal(r.total || 0)
    } catch (e) {
      notify(e instanceof Error ? e.message : '加载案例失败', 'err')
    } finally { setLoading(false) }
  }
  useEffect(() => { void load(kind) }, [kind])

  const open = async (row: CaseRow) => {
    try { setCur((await api.getCase(row.kind, row.case_id)) as unknown as Record<string, any>) }
    catch (e) { notify(e instanceof Error ? e.message : '读取案例失败', 'err') }
  }

  return (
    <Panel title={`案例中心（${total}）`}
      extra={
        <span className="sw-tools">
          {([['', '全部'], ['success', '成功案例'], ['failure', '失败案例']] as const).map(([v, label]) => (
            <span key={v || 'all'} className={`btn sm${kind === v ? ' primary' : ''}`}
              data-testid={`case-filter-${v || 'all'}`} onClick={() => { setCur(null); setKind(v) }}>
              {label}
            </span>
          ))}
        </span>
      }>
      <div className="grid-2">
        <div>
          {loading ? <LoadingBlock /> : rows.length === 0 ? (
            <EmptyBlock>暂无案例。已确认复盘沉淀后，中标生成成功案例、未中标/废标/弃标生成失败案例；结果未确定的复盘不生成案例。</EmptyBlock>
          ) : (
            <table data-testid="case-table">
              <thead><tr><th>类型</th><th>#</th><th>标题</th><th>招标</th><th>复盘</th><th>操作</th></tr></thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={`${c.kind}-${c.case_id}`}>
                    <td><Tag tone={c.kind === 'success' ? 'green' : 'red'}>{c.kind === 'success' ? '成功' : '失败'}</Tag></td>
                    <td>{c.case_id}</td>
                    <td>{c.title}</td>
                    <td>#{c.tender_id ?? '—'}</td>
                    <td>#{c.retrospective_id ?? '—'}</td>
                    <td>
                      <span className="btn sm" data-testid={`case-open-${c.kind}-${c.case_id}`}
                        onClick={() => void open(c)}>查看</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div>
          {!cur ? <EmptyBlock>从左侧选择一条案例查看详情</EmptyBlock> : (
            <div data-testid="case-detail">
              <div className="rc-strong">{String(cur.title)}</div>
              <div className="rc-meta">
                类型 {cur.kind === 'success' ? '成功案例' : '失败案例'} · 招标 #{String(cur.tender_id ?? '—')}
                {' · '}来源复盘 #{String(cur.retrospective_id ?? '—')}
                {cur.approval ? ` · 审批 ${String(cur.approval)}` : ''}
              </div>
              {cur.retrospective ? (
                <div className="rc-note rc-mt8">
                  复盘结果 {OUTCOME_LABEL[String(cur.retrospective.outcome)] || String(cur.retrospective.outcome)}
                  {' · '}状态 {String(cur.retrospective.status)}
                  {cur.retrospective.confirmed_by ? ` · 确认人 ${String(cur.retrospective.confirmed_by)}` : ''}
                  {cur.retrospective.summary ? ` · 摘要：${String(cur.retrospective.summary)}` : ''}
                </div>
              ) : null}
              <div className="rc-mt8">
                {(cur.retrospective?.findings || []).length === 0
                  ? <div className="rc-meta">该案例无可读条目</div>
                  : (cur.retrospective?.findings || []).map((f: Record<string, any>) => (
                    <div key={String(f.id)} className="rc-meta rc-finding">
                      <Tag tone="gray">{KIND_LABEL[String(f.kind)] || String(f.kind)}</Tag> {String(f.content)}
                    </div>
                  ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </Panel>
  )
}

/* ------------------------------------------------------------------
 * REPAIR-24 — 结构化复盘（状态机 + 人工确认 + 知识沉淀）
 *
 * 与旧「飞轮编排」的区别：旧入口产物是一段拼接文本；这里每条经验/原因/
 * 风险/改进都是独立条目，且必须经 DRAFT → PENDING_REVIEW → CONFIRMED
 * 才能沉淀，AI 或自动流程不得直接把状态写成 CONFIRMED。
 * ------------------------------------------------------------------ */
const KIND_LABEL: Record<string, string> = {
  success: '成功经验', failure: '失败原因', risk: '问题与风险', improvement: '改进措施',
}
const OUTCOME_LABEL: Record<string, string> = {
  won: '中标', lost: '未中标', invalid: '废标', abandoned: '弃标', unknown: '未确定',
}

interface RetroRow {
  id: number; tender_id: number; outcome: string; status: string
  summary?: string | null; knowledge_status?: string | null
  confirmed_by?: string | null; findings?: Array<Record<string, any>>
}

function RetroPanel({ tenders }: { tenders: Tender[] }) {
  const [rows, setRows] = useState<RetroRow[]>([])
  const [cur, setCur] = useState<RetroRow | null>(null)
  const [kind, setKind] = useState('success')
  const [content, setContent] = useState('')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [caseInfo, setCaseInfo] = useState<{ kind: string; id: number } | null>(null)

  const load = async () => {
    try {
      const r = (await api.listRetrospectives('?limit=50')) as unknown as { items: RetroRow[] }
      setRows(r.items || [])
    } catch (e) { setErr(e instanceof Error ? e.message : '加载复盘失败') }
  }
  useEffect(() => { void load() }, [])

  const open = async (id: number) => {
    try { setCur((await api.getRetrospective(id)) as unknown as RetroRow) }
    catch (e) { notify(e instanceof Error ? e.message : '读取失败', 'err') }
  }

  const createFor = async (tenderId: Id) => {
    setBusy(`new-${tenderId}`)
    try {
      const r = (await api.createRetrospective({ tender_id: Number(tenderId), outcome: 'unknown' })) as unknown as RetroRow
      notify(r.status ? '复盘草稿已就绪' : '已创建')
      await load(); await open(r.id)
    } catch (e) { notify(e instanceof Error ? e.message : '创建失败', 'err') }
    finally { setBusy('') }
  }

  const act = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label)
    try {
      await fn()
      if (cur) await open(cur.id)
      await load()
    } catch (e) { notify(e instanceof Error ? e.message : '操作失败', 'err') }
    finally { setBusy('') }
  }

  const addFinding = async () => {
    if (!cur) return
    if (!content.trim()) { notify('请填写内容', 'err'); return }
    await act('finding', async () => {
      await api.addRetroFinding(cur.id, { kind, content })
      setContent('')
    })
  }

  const editable = cur && (cur.status === 'DRAFT' || cur.status === 'REJECTED')
  return (
    <Panel title={`结构化复盘（${rows.length}）`}
      extra={<span className="rc-meta">DRAFT → 待审 → 已确认 → 已沉淀</span>}>
      {err ? <div className="rc-err">{err}</div> : null}
      <div className="grid-2">
        <div>
          <table data-testid="retro-table">
            <thead><tr><th>#</th><th>招标</th><th>结果</th><th>状态</th><th>知识</th><th>操作</th></tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={6} className="rc-meta">尚无复盘记录，请在下方招标行点「新建复盘」</td></tr>}
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.tender_id}</td>
                  <td>{OUTCOME_LABEL[r.outcome] || r.outcome}</td>
                  <td><Tag tone={r.status === 'CONFIRMED' ? 'green' : r.status === 'REJECTED' ? 'red' : 'amber'}>{r.status}</Tag></td>
                  <td>{r.knowledge_status === 'DEPOSITED' ? '已沉淀' : '—'}</td>
                  <td><span className="btn sm" data-testid={`retro-open-${r.id}`} onClick={() => void open(r.id)}>打开</span></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="rc-note rc-mt8">
            尚未建复盘的招标：
            {tenders.filter((t) => !rows.some((r) => r.tender_id === Number(t.id))).slice(0, 4).map((t) => (
              <span key={t.id} className="btn sm rc-mr"
                    data-testid={`retro-new-${t.id}`} onClick={() => void createFor(t.id)}>
                {busy === `new-${t.id}` ? '创建中…' : `新建复盘 #${t.id}`}
              </span>
            ))}
          </div>
        </div>

        <div>
          {!cur ? <EmptyBlock>从左侧选择一条复盘查看详情</EmptyBlock> : (
            <div data-testid="retro-detail">
              <div className="rc-strong">复盘 #{cur.id} · 招标 #{cur.tender_id}</div>
              <div className="rc-meta">状态 {cur.status} · 结果 {OUTCOME_LABEL[cur.outcome] || cur.outcome}
                {cur.confirmed_by ? ` · 确认人 ${cur.confirmed_by}` : ''}</div>

              {editable && (
                <div className="sw-tools rc-tools-tight">
                  <span className="rc-meta">投标结果</span>
                  <select data-testid="retro-outcome" value={cur.outcome}
                          onChange={(e) => void act('outcome', async () => {
                            await api.patchRetrospective(cur.id, { outcome: e.target.value })
                          })}>
                    {Object.entries(OUTCOME_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <select data-testid="retro-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
                    {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <input data-testid="retro-content" placeholder="具体内容（可追溯到招标/评分/报价证据）"
                         value={content} onChange={(e) => setContent(e.target.value)} className="rc-input" />
                  <span className="btn sm" data-testid="retro-add" onClick={() => void addFinding()}>添加</span>
                </div>
              )}

              <div data-testid="retro-findings">
                {(cur.findings || []).length === 0
                  ? <div className="rc-meta">暂无条目</div>
                  : (cur.findings || []).map((f) => (
                    <div key={String(f.id)} className="rc-meta rc-finding">
                      <Tag tone="gray">{KIND_LABEL[String(f.kind)] || String(f.kind)}</Tag> {String(f.content)}
                      {f.evidence_kind ? `（证据 ${String(f.evidence_kind)}#${String(f.evidence_id)}）` : ''}
                    </div>
                  ))}
              </div>

              <div className="sw-tools rc-tools-top">
                {editable && (
                  <span className="btn sm" data-testid="retro-submit"
                        onClick={() => void act('submit', () => api.submitRetrospective(cur.id))}>提交审核</span>
                )}
                {cur.status === 'PENDING_REVIEW' && (
                  <>
                    <span className="btn sm primary" data-testid="retro-confirm"
                          onClick={() => void act('confirm', () => api.confirmRetrospective(cur.id))}>人工确认</span>
                    <span className="btn sm" data-testid="retro-reject"
                          onClick={() => {
                            const reason = window.prompt('驳回原因（必填）')
                            if (reason) void act('reject', () => api.rejectRetrospective(cur.id, reason))
                          }}>驳回</span>
                  </>
                )}
                {cur.status === 'CONFIRMED' && cur.knowledge_status !== 'DEPOSITED' && (
                  <span className="btn sm primary" data-testid="retro-deposit"
                        onClick={() => void act('deposit', async () => {
                          const r = (await api.depositRetrospective(cur.id)) as unknown as
                            { case_kind?: string | null; case_id?: number | null }
                          if (r?.case_id) setCaseInfo({ kind: String(r.case_kind), id: Number(r.case_id) })
                        })}>沉淀知识库</span>
                )}
                {cur.knowledge_status === 'DEPOSITED' && <Tag tone="green">已沉淀到经验库</Tag>}
                {caseInfo && (
                  <Tag tone={caseInfo.kind === 'success' ? 'green' : 'red'}>
                    {caseInfo.kind === 'success' ? '成功案例' : '失败案例'} #{caseInfo.id}
                  </Tag>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </Panel>
  )
}
