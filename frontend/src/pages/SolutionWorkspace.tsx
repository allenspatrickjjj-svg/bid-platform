import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock,
} from '../components'
import { api, type UnknownRecord } from '../api'

const TENANT = 1
const SEV_TONE: Record<string, string> = { critical: 'red', high: 'red', medium: 'amber', low: 'gray' }

interface TenderOption {
  id: number
  name: string
  title?: string
}

interface StrategyOption {
  id: number
  name?: string
  status?: string
}

interface SolutionRow {
  id: number
  name?: string
  tender_id?: number
  strategy_id?: number
  current_version?: number
  description?: string
}

interface SectionRow {
  id: number
  title?: string
}

interface ChapterRow {
  id: number
  order_index?: number | string
  title?: string
  sections?: SectionRow[]
}

interface IssueRow {
  id: number
  severity: string
  category?: string
  location?: string
  suggestion?: string
}

interface ReviewDetail {
  solution_version?: number
  summary?: string
  execution_mode?: string
  issues?: IssueRow[]
}

interface RiskRow {
  severity?: string
}

interface SimDetail {
  expected_score?: number | string
  score_range_min?: number | string
  score_range_max?: number | string
  loss_items?: unknown[]
  risk_items?: RiskRow[]
  strategy_impact?: {
    approved_version_no?: number
    before_score?: number
    after_score?: number
    estimated_delta?: number
    basis?: string
    is_final?: boolean
  } | null
}

export default function SolutionWorkspace() {
  const [solutions, setSolutions] = useState<SolutionRow[] | null>(null)
  const [tenders, setTenders] = useState<TenderOption[]>([])
  const [strategies, setStrategies] = useState<StrategyOption[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [sol, setSol] = useState<SolutionRow | null>(null)          // 当前方案
  const [chapters, setChapters] = useState<ChapterRow[]>([])
  const [reviews, setReviews] = useState<UnknownRecord[]>([])
  const [sims, setSims] = useState<UnknownRecord[]>([])
  const [reviewDetail, setReviewDetail] = useState<ReviewDetail | null>(null)
  const [simDetail, setSimDetail] = useState<SimDetail | null>(null)
  const [chForm, setChForm] = useState(false)
  const [secForm, setSecForm] = useState<number | null>(null)       // 章节 id
  const [writeForm, setWriteForm] = useState<SectionRow | null>(null) // 小节 {id,title}
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listSolutions(TENANT), api.listTenders(TENANT), api.listApprovedStrategies(TENANT)])
      .then(([ss, ts, sts]) => {
        setSolutions(ss as unknown as SolutionRow[])
        setTenders(ts as unknown as TenderOption[])
        setStrategies(sts as unknown as StrategyOption[])
      })
      .catch((e) => { notify((e as Error).message, 'err'); setSolutions([]) })
  }, [reloadKey])

  const openSolution = useCallback(async (s: SolutionRow) => {
    if (sol?.id === s.id) { setSol(null); setChapters([]); setReviews([]); setSims([]); setReviewDetail(null); setSimDetail(null); return }
    setSol(s)
    const [chs, rvs, sms] = await Promise.all([
      api.listChapters(s.id, TENANT),
      api.listReviews(s.id, TENANT),
      api.listSimulations(s.id, TENANT),
    ])
    setChapters(chs as unknown as ChapterRow[])
    setReviews(rvs)
    setSims(sms)
    setReviewDetail(null); setSimDetail(null)
  }, [sol])

  if (!solutions) return <LoadingBlock />

  const createSolution = async (form: UnknownRecord) => {
    const tdr = tenders.find((t) => t.name === (form.tender as string))
    const selName = form.strategy as string
    const strat = selName ? strategies.find((s) => s.name === selName) : undefined
    await api.createSolution(TENANT, {
      tender_id: tdr?.id,
      name: form.name,
      description: form.description,
      strategy_id: strat?.id,
    })
    setShowAdd(false); notify('方案已创建'); reload()
  }
  const createChapter = async (form: UnknownRecord) => {
    if (sol == null) return
    await api.createChapter(sol.id, { title: form.title, order_index: Number(form.order_index) || 0 }); setChForm(false); notify('章节已新增'); refresh()
  }
  const createSection = async (form: UnknownRecord) => {
    if (secForm == null) return
    await api.createSection(secForm, { title: form.title, order_index: Number(form.order_index) || 0 }); setSecForm(null); notify('小节已新增'); refresh()
  }
  const writeContent = async (form: UnknownRecord) => {
    if (sol == null || writeForm == null) return
    await api.writeSectionContent(sol.id, writeForm.id, { content_type: form.content_type, content: form.content })
    setWriteForm(null); notify('内容已写入（新版本）'); refresh()
  }
  const runReview = async () => {
    if (sol == null) return
    const r = await api.runReview(sol.id, { execution_mode: 'simulated' }) as unknown as { id: number }
    setReviewDetail((await api.getReview(r.id, TENANT)) as unknown as ReviewDetail)
    notify('AI 评审完成'); refresh()
  }
  const runSim = async () => {
    if (sol == null) return
    const s = await api.runSimulate(sol.id, {}) as unknown as { id: number }
    setSimDetail((await api.getSimulation(s.id, TENANT)) as unknown as SimDetail)
    notify('评分模拟完成'); refresh()
  }
  const refresh = async () => {
    if (sol == null) return
    const [chs, rvs, sms] = await Promise.all([
      api.listChapters(sol.id, TENANT), api.listReviews(sol.id, TENANT), api.listSimulations(sol.id, TENANT),
    ])
    setChapters(chs as unknown as ChapterRow[])
    setReviews(rvs)
    setSims(sms)
  }

  return (
    <>
      <PageTitle
        title="📝 方案工作台"
        sub="方案 → 章节 → 小节 → AI 草稿 / 人工编辑（版本化）→ AI 评审 → 评分模拟；最终版经人工确认产生"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建方案</AddButton>}
      />

      <Panel title="投标方案列表">
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>方案名称</th><th>招标</th><th>关联策略</th><th>当前版本</th><th>说明</th><th>操作</th></tr></thead>
            <tbody>
              {solutions.length === 0 && <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无方案</td></tr>}
              {solutions.map((s) => (
                <tr key={s.id}>
                  <td style={{ fontWeight: 600 }}>{s.name}</td>
                  <td>{tenders.find((t) => t.id === s.tender_id)?.title || s.tender_id}</td>
                  <td>{strategies.find((x) => x.id === s.strategy_id)?.name || '—'}</td>
                  <td>v{s.current_version || 0}</td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 260 }}>{s.description || '—'}</td>
                  <td><button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => openSolution(s)}>{sol?.id === s.id ? '收起' : '进入'}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {sol && (
        <>
          <Panel title={`章节结构（${chapters.length}）`} extra={<AddButton onClick={() => setChForm(true)}>＋ 章节</AddButton>}>
            {chapters.length === 0 && <EmptyBlock>暂无章节，请先新增</EmptyBlock>}
            {chapters.map((ch) => (
              <div key={ch.id} style={{ marginBottom: 8 }}>
                <div style={{ fontWeight: 600, display: 'flex', justifyContent: 'space-between' }}>
                  <span>📄 {ch.order_index ? `${ch.order_index}. ` : ''}{ch.title}</span>
                  <AddButton onClick={() => setSecForm(ch.id)}>＋ 小节</AddButton>
                </div>
                {(ch.sections || []).map((sec) => (
                  <div key={sec.id} style={{ marginLeft: 18, padding: '4px 0', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ color: 'var(--text-2)' }}>· {sec.title}</span>
                    <button className="btn ghost" style={{ padding: '2px 10px' }} onClick={() => setWriteForm(sec)}>写内容</button>
                  </div>
                ))}
              </div>
            ))}
          </Panel>

          <Panel
            title={`AI 评审（${reviews.length}）`}
            extra={<AddButton onClick={runReview}>▶ 运行评审</AddButton>}
          >
            {reviews.length === 0 && !reviewDetail && <EmptyBlock>尚未评审，点击「运行评审」</EmptyBlock>}
            {reviewDetail && (
              <div>
                <div style={{ marginBottom: 8 }}><Tag tone="blue">v{reviewDetail.solution_version}</Tag> <span style={{ color: 'var(--text-2)' }}>{reviewDetail.summary}</span> <Tag tone="gray">mode:{reviewDetail.execution_mode}</Tag></div>
                {reviewDetail.issues?.length === 0 && <EmptyBlock>无问题</EmptyBlock>}
                {reviewDetail.issues?.map((iss) => (
                  <div key={iss.id} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
                    <Tag tone={SEV_TONE[iss.severity] || 'gray'}>{iss.severity}</Tag>{' '}
                    <Tag tone="blue">{iss.category}</Tag>{' '}
                    <strong>{iss.location || '—'}</strong>
                    {iss.suggestion && <div style={{ color: 'var(--text-2)', fontSize: 12.5, marginTop: 2 }}>建议：{iss.suggestion}</div>}
                  </div>
                ))}
                <div style={{ marginTop: 8 }}><button className="btn ghost" onClick={() => { setReviewDetail(null) }}>关闭详情</button></div>
              </div>
            )}
          </Panel>

          <Panel
            title={`评分模拟（${sims.length}）`}
            extra={<AddButton onClick={runSim}>▶ 运行模拟</AddButton>}
          >
            {sims.length === 0 && !simDetail && <EmptyBlock>尚未模拟</EmptyBlock>}
            {simDetail && (
              <div>
                <StatGrid cols={3}>
                  <StatCard label="预计得分" value={simDetail.expected_score} bg="var(--ic-green)" tone="down" />
                  <StatCard label="得分区间" value={`${simDetail.score_range_min} ~ ${simDetail.score_range_max}`} bg="var(--ic-blue)" tone="primary" />
                  <StatCard label="失分项" value={(simDetail.loss_items || []).length} bg="var(--ic-red)" tone="up" />
                </StatGrid>
                {(simDetail.risk_items || []).length > 0 && <div style={{ marginTop: 8 }}><strong>风险项：</strong>{(simDetail.risk_items || []).map((r) => r.severity ? `[${r.severity}] ` : '').join('')}</div>}
                {simDetail.strategy_impact && (
                  <div style={{ marginTop: 10, padding: 10, border: '1px solid var(--border)', borderRadius: 8 }}>
                    <strong>已批准策略执行预估</strong>{' '}
                    <Tag tone="purple">v{simDetail.strategy_impact.approved_version_no}</Tag>
                    <div style={{ marginTop: 5 }}>
                      执行前 {simDetail.strategy_impact.before_score} → 执行后 {simDetail.strategy_impact.after_score}
                      {' '}（预估提升 {simDetail.strategy_impact.estimated_delta}）
                    </div>
                    <div style={{ color: 'var(--text-2)', fontSize: 12.5, marginTop: 3 }}>
                      仅供决策参考，不是最终评分；最终结果仍需人工确认。
                    </div>
                  </div>
                )}
                <div style={{ marginTop: 8 }}><button className="btn ghost" onClick={() => setSimDetail(null)}>关闭详情</button></div>
              </div>
            )}
          </Panel>
        </>
      )}

      {showAdd && (
        <FormModal title="新建投标方案" width={560}
          fields={[
            { key: 'name', label: '方案名称', required: true },
            { key: 'tender', label: '所属招标', type: 'select', options: tenders.map((t) => t.name) },
            { key: 'strategy', label: '关联策略（仅已批准）', type: 'select', default: '（不关联）',
              options: ['（不关联）', ...strategies.map((s) => s.name || `策略#${s.id}`)],
              hint: '只能关联已人工批准的投标策略；未批准策略不可关联' },
            { key: 'description', label: '说明', type: 'textarea', full: true },
          ]}
          onClose={() => setShowAdd(false)} onSubmit={createSolution} submitText="创建方案" />
      )}

      {chForm && (
        <FormModal title="新增章节" width={520}
          fields={[{ key: 'title', label: '章节标题', required: true }, { key: 'order_index', label: '序号', type: 'number' }]}
          onClose={() => setChForm(false)} onSubmit={createChapter} />
      )}

      {secForm && (
        <FormModal title="新增小节" width={520}
          fields={[{ key: 'title', label: '小节标题', required: true }, { key: 'order_index', label: '序号', type: 'number' }]}
          onClose={() => setSecForm(null)} onSubmit={createSection} />
      )}

      {writeForm && (
        <FormModal title={`写内容：${writeForm.title}`} width={620}
          fields={[
            { key: 'content_type', label: '内容类型', type: 'select', options: ['ai_draft', 'human_edit'], default: 'ai_draft',
              hint: 'ai_draft=AI 草稿；human_edit=人工编辑（追加新版本，不覆盖草稿）' },
            { key: 'content', label: '正文', type: 'textarea', rows: 6, required: true },
          ]}
          onClose={() => setWriteForm(null)} onSubmit={writeContent} submitText="写入" />
      )}
    </>
  )
}
