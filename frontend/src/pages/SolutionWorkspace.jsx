import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify } from '../components.jsx'
import { api } from '../api.js'

const TENANT = 1
const SEV_TONE = { critical: 'red', high: 'red', medium: 'amber', low: 'gray' }

export default function SolutionWorkspace() {
  const [solutions, setSolutions] = useState(null)
  const [tenders, setTenders] = useState([])
  const [showAdd, setShowAdd] = useState(false)
  const [sol, setSol] = useState(null)          // 当前方案
  const [chapters, setChapters] = useState([])
  const [reviews, setReviews] = useState([])
  const [sims, setSims] = useState([])
  const [reviewDetail, setReviewDetail] = useState(null)
  const [simDetail, setSimDetail] = useState(null)
  const [chForm, setChForm] = useState(false)
  const [secForm, setSecForm] = useState(null)   // 章节 id
  const [writeForm, setWriteForm] = useState(null) // 小节 {id,title}
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listSolutions(TENANT), api.listTenders(TENANT)])
      .then(([ss, ts]) => { setSolutions(ss); setTenders(ts) })
      .catch((e) => { notify(e.message, 'err'); setSolutions([]) })
  }, [reloadKey])

  const openSolution = useCallback(async (s) => {
    if (sol?.id === s.id) { setSol(null); setChapters([]); setReviews([]); setSims([]); setReviewDetail(null); setSimDetail(null); return }
    setSol(s)
    const [chs, rvs, sms] = await Promise.all([
      api.listChapters(s.id, TENANT),
      api.listReviews(s.id, TENANT),
      api.listSimulations(s.id, TENANT),
    ])
    setChapters(chs); setReviews(rvs); setSims(sms)
    setReviewDetail(null); setSimDetail(null)
  }, [sol])

  if (!solutions) return <div className="empty">加载中…</div>

  const createSolution = async (form) => {
    const tdr = tenders.find((t) => t.name === form.tender)
    await api.createSolution(TENANT, { tender_id: tdr?.id, name: form.name, description: form.description })
    setShowAdd(false); notify('方案已创建'); reload()
  }
  const createChapter = async (form) => { await api.createChapter(sol.id, { title: form.title, order_index: Number(form.order_index) || 0 }); setChForm(false); notify('章节已新增'); refresh() }
  const createSection = async (form) => { await api.createSection(secForm, { title: form.title, order_index: Number(form.order_index) || 0 }); setSecForm(null); notify('小节已新增'); refresh() }
  const writeContent = async (form) => {
    await api.writeSectionContent(sol.id, writeForm.id, { content_type: form.content_type, content: form.content })
    setWriteForm(null); notify('内容已写入（新版本）'); refresh()
  }
  const runReview = async () => { const r = await api.runReview(sol.id, { execution_mode: 'simulated' }); setReviewDetail(await api.getReview(r.id, TENANT)); notify('AI 评审完成'); refresh() }
  const runSim = async () => { const s = await api.runSimulate(sol.id, {}); setSimDetail(await api.getSimulation(s.id, TENANT)); notify('评分模拟完成'); refresh() }
  const refresh = async () => {
    const [chs, rvs, sms] = await Promise.all([
      api.listChapters(sol.id, TENANT), api.listReviews(sol.id, TENANT), api.listSimulations(sol.id, TENANT),
    ])
    setChapters(chs); setReviews(rvs); setSims(sms)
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
            <thead><tr><th>方案名称</th><th>招标</th><th>当前版本</th><th>说明</th><th>操作</th></tr></thead>
            <tbody>
              {solutions.length === 0 && <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无方案</td></tr>}
              {solutions.map((s) => (
                <tr key={s.id}>
                  <td style={{ fontWeight: 600 }}>{s.name}</td>
                  <td>{tenders.find((t) => t.id === s.tender_id)?.title || s.tender_id}</td>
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
            {chapters.length === 0 && <div className="empty">暂无章节，请先新增</div>}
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
            {reviews.length === 0 && !reviewDetail && <div className="empty">尚未评审，点击「运行评审」</div>}
            {reviewDetail && (
              <div>
                <div style={{ marginBottom: 8 }}><Tag tone="blue">v{reviewDetail.solution_version}</Tag> <span style={{ color: 'var(--text-2)' }}>{reviewDetail.summary}</span> <Tag tone="gray">mode:{reviewDetail.execution_mode}</Tag></div>
                {reviewDetail.issues?.length === 0 && <div className="empty">无问题</div>}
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
            {sims.length === 0 && !simDetail && <div className="empty">尚未模拟</div>}
            {simDetail && (
              <div>
                <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(3,1fr)' }}>
                  <StatCard label="预计得分" value={simDetail.expected_score} bg="var(--ic-green)" tone="down" />
                  <StatCard label="得分区间" value={`${simDetail.score_range_min} ~ ${simDetail.score_range_max}`} bg="var(--ic-blue)" tone="primary" />
                  <StatCard label="失分项" value={(simDetail.loss_items || []).length} bg="var(--ic-red)" tone="up" />
                </div>
                {(simDetail.risk_items || []).length > 0 && <div style={{ marginTop: 8 }}><strong>风险项：</strong>{simDetail.risk_items.map((r) => r.severity ? `[${r.severity}] ` : '').join('')}</div>}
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