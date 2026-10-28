import { useEffect, useState, useRef, type DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type UnknownRecord } from '../api'
import type {
  DocAutofillResult, DocAutofillSectionKey, DocAutofillSectionResult,
} from '../api.d'
import CitationText, { type CitationItem } from '../CitationText'
import KnowledgeSourcePicker from '../KnowledgeSourcePicker'
import { ProjectSelect, useProjects, notify, AISettingsModal, EngineBadge, Tag, EmptyRow, Modal } from '../components'

// canonical 写收敛（V1.0-42）：分发统一经 api.distributeDocAutofill（内部注入租户）。

const catColor: Record<string, string> = { 技术: 'blue', 商务: 'purple', 价格: 'amber' }
const taskTag: Record<string, string> = { '已完成': 'green', '进行中': 'amber', '未开始': 'gray' }

// Phase 55：可分发区段元数据（key 与后端 doc_autofill.SECTION_PERMISSIONS 对齐）
const AUTOFILL_SECTIONS: Array<{
  key: DocAutofillSectionKey
  title: string
  desc: string
  count: (r: AnalysisResult) => number
}> = [
  { key: 'basic', title: '招标元数据', desc: '项目 + 招标（单位 / 代理 / 预算 / 截止 / 开标）', count: () => 1 },
  { key: 'score', title: '评分卡与评分项', desc: '按评审办法建评分卡与逐项分值、权重', count: (r) => r.score_items.length },
  { key: 'abolishments', title: '废标/否决条款自查', desc: '落为投标前逐条自查清单，不自动判定废标', count: (r) => r.abolishments.length },
  { key: 'tasks', title: '投标任务', desc: '生成未开始的待办任务，可再分派负责人', count: (r) => r.tasks.length },
  { key: 'inquiries', title: '问询草稿', desc: '由疑问点生成「待发函」问询，不自动发函', count: (r) => r.risks.length },
  { key: 'letters', title: '正式澄清函草稿', desc: '由疑问点在澄清函工作台建空正文 DRAFT，不自动起草/发函', count: (r) => r.risks.length },
  { key: 'milestones', title: '里程碑倒排', desc: '依据投标截止时间倒排七个关键节点', count: () => 7 },
]


interface ProjectInfo {
  project_name?: string
  project_code?: string
  tenderer?: string
  agency?: string
  budget?: string
  deadline?: string
  open_time?: string
  scale?: string
}

interface ScoreItem {
  category: string
  name?: string
  max?: number
  requirement?: string
}

interface RiskItem {
  type?: string
  desc?: string
}

interface TaskItem {
  name?: string
  assignee?: string
  deadline?: string
  status: string
}

interface AnalysisResult {
  engine?: string
  filename?: string
  note?: string
  source_chars?: number
  reference_summary?: string
  project_info: ProjectInfo
  score_items: ScoreItem[]
  abolishments: string[]
  risks: RiskItem[]
  tasks: TaskItem[]
  citations?: CitationItem[]
}

export default function BidDocAnalysis() {
  const navigate = useNavigate()
  const projects = useProjects()
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [, setFileName] = useState('')
  const [drag, setDrag] = useState(false)
  const [tab, setTab] = useState('全部')
  const [showSample, setShowSample] = useState(false)
  const [sample, setSample] = useState('')
  const [pasting, setPasting] = useState(false)
  const [rawText, setRawText] = useState('')
  const [aiCfg, setAiCfg] = useState<UnknownRecord | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [sourceIds, setSourceIds] = useState<number[]>([])
  const fileRef = useRef<HTMLInputElement | null>(null)

  // Phase 55：一键分发自动填充（人工确认弹窗）
  const [fillOpen, setFillOpen] = useState(false)
  const [fillSections, setFillSections] = useState<DocAutofillSectionKey[]>(
    ['basic', 'score', 'abolishments', 'tasks', 'inquiries', 'letters', 'milestones'])
  const [fillProject, setFillProject] = useState<number | null>(null)
  const [fillCardName, setFillCardName] = useState('')
  const [allowSimulated, setAllowSimulated] = useState(false)
  const [replanMs, setReplanMs] = useState(false)
  const [filling, setFilling] = useState(false)
  const [fillResult, setFillResult] = useState<DocAutofillResult | null>(null)

  useEffect(() => {
    api.getAIConfig().then(setAiCfg).catch(console.error)
  }, [])

  const runAnalyze = async (file: File | null, text: string | null = null) => {
    setLoading(true)
    setShowSample(false)
    try {
      const fd = new FormData()
      if (file) fd.append('file', file)
      else if (text) fd.append('text', text)
      else fd.append('filename', '某市政务云项目_招标文件.pdf')
      setFileName(file ? file.name : (text ? '粘贴的招标文件原文' : '某市政务云项目_招标文件.pdf'))
      const r = await api.analyzeDoc(fd, sourceIds)
      setResult(r as unknown as AnalysisResult)
      setTab('全部')
    } catch (e) {
      notify((e as Error).message || '解析失败', 'err')
    } finally {
      setLoading(false)
    }
  }

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault(); setDrag(false)
    const f = e.dataTransfer.files[0]
    if (f) runAnalyze(f)
  }

  const loadSample = async () => {
    const r = await api.getSampleDoc()
    setSample(r.content as string)
    setShowSample(true)
  }

  const items = result ? (tab === '全部' ? result.score_items : result.score_items.filter((s) => s.category === tab)) : []
  const realEngine = aiCfg?.enabled && aiCfg?.configured
  const cited = (text: string | null | undefined, fieldPath: string) => (
    <CitationText text={text} citations={result?.citations} fieldPath={fieldPath} />
  )

  const openFillModal = () => {
    setFillResult(null)
    setAllowSimulated(false)
    setFillProject(fillProject ?? projects[0]?.id ?? null)
    setFillSections(['basic', 'score', 'abolishments', 'tasks', 'inquiries', 'letters', 'milestones'])
    setFillOpen(true)
  }

  const closeFillModal = () => {
    if (filling) return
    setFillOpen(false)
    setFillResult(null)
  }

  const toggleSection = (key: DocAutofillSectionKey) => {
    setFillSections((prev) => (
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]))
  }

  const submitAutofill = async () => {
    if (!result) return
    if (fillSections.length === 0) {
      notify('请至少勾选一个要填充的区段', 'err')
      return
    }
    // simulated（示例样例，非本次招标文件）默认不落库：需用户在弹窗显式勾选确认。
    if (isSimulated && !allowSimulated) {
      notify('当前为规则化模拟（示例）结果，请先勾选「我确认这是演示样例，仍要填充」', 'err')
      return
    }
    setFilling(true)
    try {
      const out = await api.distributeDocAutofill({
        sections: fillSections,
        parsed: result as unknown as UnknownRecord,
        project_id: fillProject,
        score_card_name: fillCardName || undefined,
        allow_simulated: allowSimulated,
        replan_milestones: replanMs,
      }) as unknown as DocAutofillResult
      setFillResult(out)
      const totalCreated = Object.values(out.sections).reduce((a, s) => a + (s.created || 0), 0)
      if (out.errors.length > 0) {
        notify(`已填充 ${totalCreated} 项，但 ${out.errors.length} 个区段失败，请查看明细`, 'err')
      } else {
        notify(`一键填充完成：共写入 ${totalCreated} 项（草稿/待办，待人工核对）`)
      }
    } catch (e) {
      const err = e as Error & { status?: number; errorCode?: string }
      // 防御：后端 simulated 闸（直连/竞态）→ 引导勾选，而非裸 409
      if (err.status === 409 && err.errorCode === 'SIMULATED_PARSE_REQUIRES_CONFIRM') {
        setAllowSimulated(true)
        notify('模拟（示例）结果需显式确认后才能填充，请勾选确认框后重试', 'err')
      } else {
        notify(err.message || '一键填充失败', 'err')
      }
    } finally {
      setFilling(false)
    }
  }

  const isSimulated = result?.engine === 'simulated'
  const fillTargetProject = fillResult?.project_id ?? fillProject

  return (
    <div className="bda-mw1">
      <div className="panel bda-mb2">
        <div className="panel-h">
          <span className="t">📄 招标文件智能解读</span>
          <span className="more bda-flex3">
            <span className="bda-txt4">当前引擎：</span>
            <Tag tone={realEngine ? 'green' : 'gray'}>{realEngine ? `✦ ${String(aiCfg?.model || '大模型')}` : '⚙ 规则化模拟'}</Tag>
            <button className="btn ghost bda-pad5"  onClick={() => setSettingsOpen(true)}>⚙ AI 引擎设置</button>
          </span>
        </div>
        <div className="panel-b">
          <div
            className={`upload-zone ${drag ? 'drag' : ''}`}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
            onDragLeave={() => setDrag(false)}
            onDrop={onDrop}
          >
            <div className="big">📤</div>
            <div className="u-t">点击上传招标文件，或拖拽到此处</div>
            <div className="u-s">支持 PDF / Word / 纯文本，自动提取原文后由{realEngine ? '大模型' : '规则引擎'}解析评审标准、废标条款并生成任务清单</div>
            <input ref={fileRef} type="file" hidden accept=".pdf,.doc,.docx,.txt,.md" onChange={(e) => { const f = e.target.files?.[0]; if (f) runAnalyze(f) }} />
            <div className="bda-flex6">
              <button className="btn ghost" onClick={(e) => { e.stopPropagation(); loadSample() }}>查看示例招标文件</button>
              <button className="btn ghost" onClick={(e) => { e.stopPropagation(); setPasting((v) => !v) }}>✎ 粘贴原文</button>
              <button className="btn" onClick={(e) => { e.stopPropagation(); runAnalyze(null, null) }}>{loading ? <span className="spin" /> : '✦ 使用示例一键解析'}</button>
            </div>
          </div>

          {pasting && (
            <div className="bda-mt7">
              <div className="bda-mb8">直接粘贴招标文件原文（适合无法上传文件的场景）</div>
              <textarea
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                rows={8}
                placeholder="将招标文件内容粘贴到这里…"

 className="bda-pad9"/>
              <div className="bda-flex10">
                <button className="btn ghost" onClick={() => setPasting(false)}>取消</button>
                <button className="btn" disabled={!rawText.trim() || loading} onClick={() => runAnalyze(null, rawText)}>
                  {loading && <span className="spin" />}解析粘贴内容
                </button>
              </div>
            </div>
          )}
        </div>
        <KnowledgeSourcePicker value={sourceIds} onChange={setSourceIds} disabled={loading} />
      </div>

      {showSample && (
        <div className="panel bda-mb2">
          <div className="panel-h"><span className="t">示例招标文件（节选）</span><span className="more" onClick={() => setShowSample(false)}>收起 ↑</span></div>
          <div className="panel-b"><pre className="bda-txt11">{sample}</pre></div>
        </div>
      )}

      {result && (
        <>
          <div className="panel bda-mb2">
            <div className="panel-h">
              <span className="t">项目基本信息</span>
              <span className="more bda-flex3">
                <EngineBadge engine={result.engine} />
                <span className="bda-txt4">{result.filename}</span>
              </span>
            </div>
            <div className="panel-b">
              <div className="bda-mb12">
                {result.note}{result.source_chars ? `（原文 ${result.source_chars} 字）` : ''}
              </div>
              {result.reference_summary && (
                <div className="citation-summary">
                  {cited(result.reference_summary, '$.reference_summary')}
                </div>
              )}
              <div className="info-grid">
                <div className="it"><div className="l">项目名称</div><div className="v">{cited(result.project_info.project_name || '—', '$.project_info.project_name')}</div></div>
                <div className="it"><div className="l">项目编号</div><div className="v">{cited(result.project_info.project_code || '—', '$.project_info.project_code')}</div></div>
                <div className="it"><div className="l">招标单位</div><div className="v">{cited(result.project_info.tenderer || '—', '$.project_info.tenderer')}</div></div>
                <div className="it"><div className="l">代理机构</div><div className="v">{cited(result.project_info.agency || '—', '$.project_info.agency')}</div></div>
                <div className="it"><div className="l">预算金额</div><div className="v">{cited(result.project_info.budget || '—', '$.project_info.budget')}</div></div>
                <div className="it"><div className="l">投标截止</div><div className="v">{cited(result.project_info.deadline || '—', '$.project_info.deadline')}</div></div>
              </div>
            </div>
          </div>

          <div className="panel bda-mb2">
            <div className="panel-h">
              <span className="t">➡️ 一键分发自动填充</span>
              <span className="more">解析结果自动回填到各业务表单（人工一次确认生效）</span>
            </div>
            <div className="panel-b">
              <div className="bda-fill-intro">
                一次解析，按区段自动填充到「作战项目 / 招标、评分拆解中心、投标任务、问询函、倒排计划」，
                免逐页手工录入。所有内容先以<span className="bda-fill-hl">草稿 / 待办</span>态写入，
                <span className="bda-fill-hl">不自动批准、不发函、不递交</span>，请核对后再定稿。
              </div>
              <div className="bda-fill-summary">
                {AUTOFILL_SECTIONS.map((s) => (
                  <span key={s.key} className="bda-fill-chip">
                    <span className="bda-fill-chip-t">{s.title}</span>
                    <span className="bda-fill-chip-n">{s.count(result)}</span>
                  </span>
                ))}
                {isSimulated && <Tag tone="amber">规则化模拟（示例）</Tag>}
              </div>
              <div className="bda-fill-actions">
                <button className="btn bda-fill-primary" onClick={openFillModal}>
                  ✦ 选择区段并一键填充
                </button>
                <button className="btn ghost" onClick={() => navigate(fillTargetProject ? `/project/${fillTargetProject}` : '/projects')}>
                  前往作战项目核对 →
                </button>
              </div>
            </div>
          </div>

          <div className="panel bda-mb2">
            <div className="panel-h"><span className="t">评审评分项解读</span><span className="more">共 {result.score_items.length} 项 · 合计 {result.score_items.reduce((a, s) => a + (s.max || 0), 0)} 分</span></div>
            <div className="tabs">
              {['全部', '技术', '商务', '价格'].map((c) => (
                <button key={c} className={tab === c ? 'active' : ''} onClick={() => setTab(c)}>{c}</button>
              ))}
            </div>
            <div className="bda-ox17">
              <table>
                <thead><tr><th>类别</th><th>评分项</th><th>分值</th><th>评审要求</th><th>响应策略</th></tr></thead>
                <tbody>
                  {items.map((s, i) => (
                    <tr key={i}>
                      <td><span className={`tag ${catColor[s.category]}`}>{s.category}</span></td>
                      <td className="bda-fw18">{cited(s.name, `$.score_items[${result.score_items.indexOf(s)}].name`)}</td>
                      <td>{s.max} 分</td>
                      <td className="bda-txt19">{cited(s.requirement, `$.score_items[${result.score_items.indexOf(s)}].requirement`)}</td>
                      <td><span className="tag gray">待生成</span></td>
                    </tr>
                  ))}
                  {items.length === 0 && (
                    <EmptyRow cols={5}>未识别到该类别评分项</EmptyRow>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid-2 bda-mb2">
            <div className="panel">
              <div className="panel-h"><span className="t">⚠️ 废标条款预警</span><span className="more">{result.abolishments.length} 条</span></div>
              <div className="panel-b">
                {result.abolishments.length === 0 && <EmptyRow compact>未识别到废标条款</EmptyRow>}
                {result.abolishments.map((a, i) => (
                  <div className="risk-item" key={i}>
                    <div className="r-ic bda-bg20">🚫</div>
                    <div className="r-txt"><div className="r-t">{cited(a, `$.abolishments[${i}]`)}</div></div>
                    <span className="tag red">需规避</span>
                  </div>
                ))}
              </div>
            </div>
            <div className="panel">
              <div className="panel-h"><span className="t">❓ 发现的疑问点</span><span className="more" onClick={() => navigate('/inquiries')}>生成问询函 →</span></div>
              <div className="panel-b">
                {result.risks.length === 0 && <EmptyRow compact>未发现明显疑问</EmptyRow>}
                {result.risks.map((r, i) => (
                  <div className="risk-item" key={i}>
                    <div className="r-ic bda-bg21">❓</div>
                    <div className="r-txt"><div className="r-t">[{cited(r.type, `$.risks[${i}].type`)}] {cited(r.desc, `$.risks[${i}].desc`)}</div></div>
                    <span className="tag amber">待确认</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panel-h"><span className="t">📋 自动生成的投标任务清单</span><span className="more">{result.tasks.length} 条 · 可写入项目后编辑</span></div>
            <div className="bda-ox17">
              <table>
                <thead><tr><th>任务</th><th>负责人</th><th>截止时间</th><th>状态</th></tr></thead>
                <tbody>
                  {result.tasks.map((t, i) => (
                    <tr key={i}>
                      <td className="bda-fw18">{cited(t.name, `$.tasks[${i}].name`)}</td>
                      <td>{cited(t.assignee, `$.tasks[${i}].assignee`)}</td>
                      <td>{cited(t.deadline, `$.tasks[${i}].deadline`)}</td>
                      <td><span className={`tag ${taskTag[t.status] || 'gray'}`}>{t.status}</span></td>
                    </tr>
                  ))}
                  {result.tasks.length === 0 && (
                    <EmptyRow cols={4}>未生成任务</EmptyRow>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {fillOpen && result && (
        <Modal
          title="一键分发自动填充（人工确认）"
          onClose={closeFillModal}
          width={640}
          footer={fillResult ? (
            <>
              <button className="btn ghost" onClick={closeFillModal}>关闭</button>
              <button className="btn" onClick={() => navigate(fillResult.project_id ? `/project/${fillResult.project_id}` : '/projects')}>
                前往作战项目核对
              </button>
            </>
          ) : (
            <>
              <button className="btn ghost" onClick={closeFillModal} disabled={filling}>取消</button>
              <button className="btn bda-fill-primary" onClick={submitAutofill} disabled={filling || fillSections.length === 0}>
                {filling ? <span className="spin" /> : '✦ 确认填充所选区段'}
              </button>
            </>
          )}
        >
          {!fillResult ? (
            <div className="bda-fill-modal">
              <div className="bda-fill-warn">
                解析结果为 AI/规则提取的<span className="bda-fill-hl">建议内容，不等于最终数据</span>。
                勾选要填充的区段，确认后将以草稿/待办态写入，可在各业务页继续修改。
              </div>

              <div className="bda-fill-field">
                <label className="bda-fill-label">目标作战项目（留空则按解析项目名新建）</label>
                <ProjectSelect projects={projects} value={fillProject} onChange={setFillProject} />
              </div>

              <div className="bda-fill-field">
                <label className="bda-fill-label">填充区段</label>
                <div className="bda-fill-section-list">
                  {AUTOFILL_SECTIONS.map((s) => {
                    const n = s.count(result)
                    const checked = fillSections.includes(s.key)
                    return (
                      <label key={s.key} className={`bda-fill-section${checked ? ' is-on' : ''}`}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSection(s.key)}
                        />
                        <span className="bda-fill-section-main">
                          <span className="bda-fill-section-t">
                            {s.title}
                            <span className="bda-fill-section-n">{n}</span>
                          </span>
                          <span className="bda-fill-section-d">{s.desc}</span>
                        </span>
                      </label>
                    )
                  })}
                </div>
              </div>

              {fillSections.includes('score') && (
                <div className="bda-fill-field">
                  <label className="bda-fill-label">评分卡名称（可选）</label>
                  <input
                    className="bda-fill-input"
                    type="text"
                    value={fillCardName}
                    placeholder="招标文件评分卡（解析自动填充）"
                    onChange={(e) => setFillCardName(e.target.value)}
                  />
                </div>
              )}

              {fillSections.includes('milestones') && (
                <label className="bda-fill-checkline">
                  <input type="checkbox" checked={replanMs} onChange={(e) => setReplanMs(e.target.checked)} />
                  <span>重排已有里程碑（默认保留人工调整，不覆盖）</span>
                </label>
              )}

              {isSimulated && (
                <label className="bda-fill-sim-confirm">
                  <input
                    type="checkbox"
                    checked={allowSimulated}
                    onChange={(e) => setAllowSimulated(e.target.checked)}
                  />
                  <span>
                    我确认当前为<span className="bda-fill-hl-amber">规则化模拟（内置示例样例，并非来自本招标文件）</span>，
                    仅用于演示，仍要填充到系统
                  </span>
                </label>
              )}
            </div>
          ) : (
            <div className="bda-fill-result">
              <div className="bda-fill-result-head">
                <Tag tone={fillResult.errors.length > 0 ? 'amber' : 'green'}>
                  {fillResult.errors.length > 0 ? '部分区段失败' : '填充完成'}
                </Tag>
                <span className="bda-fill-result-engine">来源引擎：{fillResult.engine}</span>
              </div>
              <ul className="bda-fill-result-list">
                {AUTOFILL_SECTIONS.map((s) => {
                  const sec: DocAutofillSectionResult = fillResult.sections[s.key]
                  return (
                    <li key={s.key} className={`bda-fill-result-item is-${sec.status}`}>
                      <span className="bda-fill-result-t">{s.title}</span>
                      <span className="bda-fill-result-note">{sec.note || sec.status}</span>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
        </Modal>
      )}

      {settingsOpen && (
        <AISettingsModal onClose={() => setSettingsOpen(false)} onSaved={setAiCfg} />
      )}
    </div>
  )
}
