import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Opts = {
  project: { id: number; name: string; code?: string }
  totals: Record<string, number>
  items: Array<{ id: number; name: string; category: string; max_score: number }>
  chapters: Array<{ id: number; name: string; category: string; order_no: number; task_status?: string }>
  requirements: Array<{ name: string }>
  note: string
}
type Preview = { token: string; outline: string[]; risks: Array<{ where: string; label: string; evidence: string }>; risk_note: string; title: string }

const SCOPES = [
  ['summary', '项目建设内容总结'],
  ['technical', '整套技术方案'],
  ['commercial', '整套商务方案'],
  ['chapters', '选中的章节'],
  ['items', '选中的评分点'],
] as const

const FORMATS = [['docx', 'Word DOCX'], ['xlsx', 'Excel XLSX'], ['pptx', 'PowerPoint PPTX']] as const

export default function ExportCenter() {
  const [params] = useSearchParams()
  const pid = Number(params.get('project') || 0)
  const [opts, setOpts] = useState<Opts | null>(null)
  const [scope, setScope] = useState<string>('technical')
  const [pickedItems, setPickedItems] = useState<number[]>([])
  const [pickedChapters, setPickedChapters] = useState<number[]>([])
  const [format, setFormat] = useState<'docx' | 'xlsx' | 'pptx'>('docx')
  const [filename, setFilename] = useState('')
  const [pv, setPv] = useState<Preview | null>(null)
  const [ack, setAck] = useState(false)
  const [withQuality, setWithQuality] = useState(true)
  const [busy, setBusy] = useState('')

  useEffect(() => {
    if (!pid) return
    void (async () => {
      try {
        const o = await api.exportOptions(pid) as unknown as Opts
        setOpts(o)
        setFilename(`${o.project.name}-${new Date().toISOString().slice(0, 10)}`)
      } catch (e) { notify((e as Error).message || '加载项目内容失败', 'err') }
    })()
  }, [pid])

  const totals = opts?.totals || {}
  const totalScore = useMemo(
    () => Object.values(totals).reduce((a, b) => a + Number(b || 0), 0), [totals])

  const doPreview = async () => {
    setBusy('生成预览…')
    setPv(null); setAck(false)
    try {
      const body: Record<string, unknown> = { format, scope, filename, include_quality: withQuality }
      if (scope === 'items') body.item_ids = pickedItems
      if (scope === 'chapters') body.chapter_ids = pickedChapters
      setPv(await api.exportPreview(pid, body) as unknown as Preview)
    } catch (e) { notify((e as Error).message || '预览失败', 'err') }
    finally { setBusy('') }
  }

  const doGenerate = async () => {
    if (!pv) { notify('请先生成预览', 'err'); return }
    setBusy('生成文件中…')
    try {
      const blob = await api.exportGenerate(pid, {
        format, scope, filename, token: pv.token, acknowledged: ack, include_quality: withQuality,
        item_ids: scope === 'items' ? pickedItems : undefined,
        chapter_ids: scope === 'chapters' ? pickedChapters : undefined,
      }) as Blob
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${filename}.${format}`
      a.click()
      URL.revokeObjectURL(url)
      notify(`已生成 ${format.toUpperCase()}`)
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
    finally { setBusy('') }
  }

  if (!pid) return <Panel title="多格式成果生成">请从项目进入（/export?project=项目ID）</Panel>
  if (!opts) return <Panel title="多格式成果生成">加载中…</Panel>

  return (
    <>
      <PageTitle title="多格式成果生成"
                 sub={`${opts.project.name} · ${opts.project.code || '待确认'} · 合计 ${totalScore} 分`} />

      <div className="tpl-grid">
        <Panel title="1. 选择内容">
          <ul className="tpl-list">
            {SCOPES.map(([k, label]) => (
              <li key={k} data-testid={`exp-scope-${k}`} className={scope === k ? 'active' : ''}
                  onClick={() => { setScope(k); setPv(null) }}>
                {label}
                {k === 'items' && <span className="sw-note">（{opts.items.length}）</span>}
                {k === 'chapters' && <span className="sw-note">（{opts.chapters.length}）</span>}
              </li>
            ))}
          </ul>

          {scope === 'items' && (
            <div className="sw-scroll" data-testid="exp-items">
              {opts.items.map((i) => (
                <label key={i.id} className="sw-note" style={{ display: 'block' }}>
                  <input type="checkbox" checked={pickedItems.includes(i.id)}
                         onChange={(e) => setPickedItems(e.target.checked
                           ? [...pickedItems, i.id] : pickedItems.filter((x) => x !== i.id))} />
                  {' '}{i.name}（{i.max_score} 分）
                </label>
              ))}
            </div>
          )}

          {scope === 'chapters' && (
            <div className="sw-scroll" data-testid="exp-chapters">
              {opts.chapters.map((c) => (
                <label key={c.id} className="sw-note" style={{ display: 'block' }}>
                  <input type="checkbox" checked={pickedChapters.includes(c.id)}
                         onChange={(e) => setPickedChapters(e.target.checked
                           ? [...pickedChapters, c.id] : pickedChapters.filter((x) => x !== c.id))} />
                  {' '}{c.order_no}. {c.name}
                </label>
              ))}
            </div>
          )}
        </Panel>

        <Panel title="2. 结构预览与导出前检查">
          {!pv ? <EmptyBlock>选择内容与格式后点「生成预览」</EmptyBlock> : (
            <>
              <p><strong>文档结构</strong></p>
              <ol className="sw-note">{pv.outline.map((t, i) => <li key={i}>{t}</li>)}</ol>
              <p><strong>导出前检查</strong>　<span className="sw-note">{pv.risk_note}</span></p>
              {pv.risks.length === 0
                ? <p className="sw-note" data-testid="exp-no-risk">未发现需额外确认的承诺类表述。</p>
                : (
                  <ul data-testid="exp-risks">
                    {pv.risks.map((r, i) => (
                      <li key={i} className="diff-add">
                        [{r.where}] {r.label}：{r.evidence}
                      </li>
                    ))}
                  </ul>
                )}
            </>
          )}
        </Panel>

        <Panel title="3. 输出设置">
          <label className="field full"><span>文件格式</span>
            <select data-testid="exp-format" value={format}
                    onChange={(e) => { setFormat(e.target.value as typeof format); setPv(null) }}>
              {FORMATS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select></label>
          <label className="field full"><span>文件命名</span>
            <input data-testid="exp-name" value={filename} onChange={(e) => setFilename(e.target.value)} /></label>

          <label className="sw-note" style={{ display: 'block', margin: '8px 0' }}>
            <input type="checkbox" checked={withQuality} data-testid="exp-quality"
                   onChange={(e) => { setWithQuality(e.target.checked); setPv(null) }} /> 附带质量附录（覆盖分析 + 承诺核验）
          </label>
          <div className="sw-tools">
            <button className="btn ghost" onClick={doPreview} disabled={!!busy} data-testid="exp-preview">
              {busy || '生成预览'}
            </button>
          </div>

          {pv && (
            <>
              <label className="sw-note" style={{ display: 'block', margin: '10px 0' }}>
                <input type="checkbox" checked={ack} data-testid="exp-ack"
                       onChange={(e) => setAck(e.target.checked)} />
                {' '}我已核对以上结构，并确认其中承诺类表述需人工负责
              </label>
              <button className="btn" disabled={!ack || !!busy} onClick={doGenerate} data-testid="exp-generate">
                生成并下载
              </button>
              <p className="sw-note">Excel 会按真实字段生成多工作表；无真实报价时不生成报价表。</p>
            </>
          )}
        </Panel>
      </div>
    </>
  )
}
