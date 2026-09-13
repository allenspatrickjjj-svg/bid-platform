import { useEffect, useState, useRef, type DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type UnknownRecord } from '../api'
import CitationText, { type CitationItem } from '../CitationText'
import KnowledgeSourcePicker from '../KnowledgeSourcePicker'
import { ProjectSelect, useProjects, notify, AISettingsModal, EngineBadge, Tag, EmptyRow } from '../components'

const catColor: Record<string, string> = { 技术: 'blue', 商务: 'purple', 价格: 'amber' }
const taskTag: Record<string, string> = { '已完成': 'green', '进行中': 'amber', '未开始': 'gray' }

interface ProjectInfo {
  project_name?: string
  project_code?: string
  tenderer?: string
  agency?: string
  budget?: string
  deadline?: string
  open_time?: string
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

interface ApplyResult {
  created_scores: number
  created_tasks: number
}

export default function BidDocAnalysis() {
  const navigate = useNavigate()
  const projects = useProjects()
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [targetId, setTargetId] = useState<number | null>(null)
  const [applying, setApplying] = useState(false)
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
  const tid = targetId ?? projects[0]?.id
  const realEngine = aiCfg?.enabled && aiCfg?.configured
  const cited = (text: string | null | undefined, fieldPath: string) => (
    <CitationText text={text} citations={result?.citations} fieldPath={fieldPath} />
  )

  const applyToProject = async () => {
    if (!result) return
    if (!tid) { notify('请先选择目标项目', 'err'); return }
    setApplying(true)
    try {
      const r = await api.applyAnalysis(tid, result.score_items, result.tasks) as unknown as ApplyResult
      notify(`已写入项目：评分点 ${r.created_scores} 项、任务 ${r.created_tasks} 条${r.created_scores + r.created_tasks === 0 ? '（已存在，跳过重复项）' : ''}`)
    } catch (e) {
      notify((e as Error).message || '写入失败', 'err')
    } finally {
      setApplying(false)
    }
  }

  const createProjectFromDoc = async () => {
    if (!result) return
    const info = result.project_info
    const budget = parseFloat(String(info.budget).replace(/[^\d.]/g, '')) || 0
    const p = await api.create('project', {
      name: info.project_name || '未命名招标项目',
      project_code: info.project_code,
      tenderer: info.tenderer,
      agency: info.agency,
      budget,
      deadline: String(info.deadline || '').slice(0, 10),
      open_time: info.open_time,
      stage: '评审分析',
      status: '进行中',
      risk_level: '中',
    }) as unknown as { id: number }
    notify('已用解析结果创建项目，正在写入评分点与任务…')
    const r = await api.applyAnalysis(p.id, result.score_items, result.tasks) as unknown as ApplyResult
    notify(`项目创建完成：评分点 ${r.created_scores} 项、任务 ${r.created_tasks} 条`)
    navigate(`/project/${p.id}`)
  }

  return (
    <div style={{ maxWidth: 1080 }}>
      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-h">
          <span className="t">📄 招标文件智能解读</span>
          <span className="more" style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ color: 'var(--text-3)' }}>当前引擎：</span>
            <Tag tone={realEngine ? 'green' : 'gray'}>{realEngine ? `✦ ${String(aiCfg?.model || '大模型')}` : '⚙ 规则化模拟'}</Tag>
            <button className="btn ghost" style={{ padding: '5px 10px', fontSize: 12 }} onClick={() => setSettingsOpen(true)}>⚙ AI 引擎设置</button>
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
            <div style={{ marginTop: 14, display: 'flex', gap: 10, justifyContent: 'center' }}>
              <button className="btn ghost" onClick={(e) => { e.stopPropagation(); loadSample() }}>查看示例招标文件</button>
              <button className="btn ghost" onClick={(e) => { e.stopPropagation(); setPasting((v) => !v) }}>✎ 粘贴原文</button>
              <button className="btn" onClick={(e) => { e.stopPropagation(); runAnalyze(null, null) }}>{loading ? <span className="spin" /> : '✦ 使用示例一键解析'}</button>
            </div>
          </div>

          {pasting && (
            <div style={{ marginTop: 14, border: '1px solid var(--border)', borderRadius: 10, padding: 12 }}>
              <div style={{ fontSize: 13, color: 'var(--text-2)', marginBottom: 8 }}>直接粘贴招标文件原文（适合无法上传文件的场景）</div>
              <textarea
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                rows={8}
                placeholder="将招标文件内容粘贴到这里…"
                style={{ width: '100%', border: '1px solid var(--border)', borderRadius: 9, padding: 11, fontSize: 13, lineHeight: 1.7, resize: 'vertical' }}
              />
              <div style={{ marginTop: 10, display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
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
        <div className="panel" style={{ marginBottom: 16 }}>
          <div className="panel-h"><span className="t">示例招标文件（节选）</span><span className="more" onClick={() => setShowSample(false)}>收起 ↑</span></div>
          <div className="panel-b"><pre style={{ whiteSpace: 'pre-wrap', fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.7 }}>{sample}</pre></div>
        </div>
      )}

      {result && (
        <>
          <div className="panel" style={{ marginBottom: 16 }}>
            <div className="panel-h">
              <span className="t">项目基本信息</span>
              <span className="more" style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <EngineBadge engine={result.engine} />
                <span style={{ color: 'var(--text-3)' }}>{result.filename}</span>
              </span>
            </div>
            <div className="panel-b">
              <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginBottom: 12 }}>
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

          <div className="panel" style={{ marginBottom: 16 }}>
            <div className="panel-h"><span className="t">➡️ 落库到项目</span><span className="more">评分项将写入评审中心，任务写入项目任务清单</span></div>
            <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 13, color: 'var(--text-2)' }}>写入到已有项目：</span>
              <ProjectSelect projects={projects} value={tid} onChange={setTargetId} />
              <button className="btn" onClick={applyToProject} disabled={applying}>
                {applying && <span className="spin" />}{applying ? '写入中…' : '一键写入该项目'}
              </button>
              <span style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
                <span style={{ fontSize: 12.5, color: 'var(--text-3)' }}>或</span>
                <button className="btn ghost" onClick={createProjectFromDoc}>✦ 用解析结果新建项目</button>
              </span>
            </div>
          </div>

          <div className="panel" style={{ marginBottom: 16 }}>
            <div className="panel-h"><span className="t">评审评分项解读</span><span className="more">共 {result.score_items.length} 项 · 合计 {result.score_items.reduce((a, s) => a + (s.max || 0), 0)} 分</span></div>
            <div className="tabs">
              {['全部', '技术', '商务', '价格'].map((c) => (
                <button key={c} className={tab === c ? 'active' : ''} onClick={() => setTab(c)}>{c}</button>
              ))}
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>类别</th><th>评分项</th><th>分值</th><th>评审要求</th><th>响应策略</th></tr></thead>
                <tbody>
                  {items.map((s, i) => (
                    <tr key={i}>
                      <td><span className={`tag ${catColor[s.category]}`}>{s.category}</span></td>
                      <td style={{ fontWeight: 600 }}>{cited(s.name, `$.score_items[${result.score_items.indexOf(s)}].name`)}</td>
                      <td>{s.max} 分</td>
                      <td style={{ color: 'var(--text-2)' }}>{cited(s.requirement, `$.score_items[${result.score_items.indexOf(s)}].requirement`)}</td>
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

          <div className="grid-2" style={{ marginBottom: 16 }}>
            <div className="panel">
              <div className="panel-h"><span className="t">⚠️ 废标条款预警</span><span className="more">{result.abolishments.length} 条</span></div>
              <div className="panel-b">
                {result.abolishments.length === 0 && <EmptyRow compact>未识别到废标条款</EmptyRow>}
                {result.abolishments.map((a, i) => (
                  <div className="risk-item" key={i}>
                    <div className="r-ic" style={{ background: 'var(--ic-red)' }}>🚫</div>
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
                    <div className="r-ic" style={{ background: 'var(--ic-amber)' }}>❓</div>
                    <div className="r-txt"><div className="r-t">[{cited(r.type, `$.risks[${i}].type`)}] {cited(r.desc, `$.risks[${i}].desc`)}</div></div>
                    <span className="tag amber">待确认</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panel-h"><span className="t">📋 自动生成的投标任务清单</span><span className="more">{result.tasks.length} 条 · 可写入项目后编辑</span></div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>任务</th><th>负责人</th><th>截止时间</th><th>状态</th></tr></thead>
                <tbody>
                  {result.tasks.map((t, i) => (
                    <tr key={i}>
                      <td style={{ fontWeight: 600 }}>{cited(t.name, `$.tasks[${i}].name`)}</td>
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

      {settingsOpen && (
        <AISettingsModal onClose={() => setSettingsOpen(false)} onSaved={setAiCfg} />
      )}
    </div>
  )
}
