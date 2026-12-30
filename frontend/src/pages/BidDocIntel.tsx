import { useEffect, useState } from 'react'
import { api, type Id } from '../api'
import { PageTitle, Panel, Tag, useProjects, ProjectSelect, notify, LoadingBlock } from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

interface Doc { id: number; filename?: string; status?: string; extracted: boolean; confirmed: boolean; scoring_count: number }
interface Score { id: string; category: string; name: string; max_score: number; requirement?: string; quote?: string; locator?: string }
interface Field { field: string; value: string; quote?: string; locator?: string }

export default function BidDocIntel() {
  const projects = useProjects()
  const { projectId, setProject } = useCurrentProject()
  // 未选择项目 → undefined（不再回退第一个项目），由下方空态处理
  const id: Id | undefined = projectId ?? undefined
  const [docs, setDocs] = useState<Doc[] | null>(null)
  const [active, setActive] = useState<number | null>(null)
  const [fields, setFields] = useState<Field[]>([])
  const [scores, setScores] = useState<Score[]>([])
  const [picked, setPicked] = useState<Record<number, boolean>>({})
  const [busy, setBusy] = useState(false)

  const loadDocs = async () => {
    if (!id) { setDocs([]); return }
    try {
      const res = (await api.get(`/api/bid-intel/documents?project_id=${id}`)) as unknown as { documents: Doc[] }
      setDocs(res.documents)
    } catch { setDocs([]) }
  }
  useEffect(() => { void loadDocs() }, [id])

  const runExtract = async (docId: number) => {
    setBusy(true)
    try {
      const res = (await api.post(`/api/bid-intel/documents/${docId}/extract`, {})) as unknown as
        { fields: Field[]; scoring: Score[]; status?: string; stats?: { note?: string } }
      setActive(docId); setFields(res.fields || []); setScores(res.scoring || [])
      setPicked(Object.fromEntries((res.scoring || []).map((_, i) => [i, true])))
      if (res.status === 'no_text') notify(res.stats?.note || '文档无可提取文本', 'err')
      await loadDocs()
    } catch (e) { notify((e instanceof Error ? e.message : '') || '解读失败', 'err') }
    finally { setBusy(false) }
  }

  const doConfirm = async () => {
    if (!active) return
    // 只提交提取项标识；评分内容由服务端从已保存的提取结果重读
    const item_ids = scores.filter((_, i) => picked[i]).map((s) => s.id)
    if (!item_ids.length) { notify('请至少勾选一条评分项', 'err'); return }
    setBusy(true)
    try {
      const res = (await api.post(`/api/bid-intel/documents/${active}/confirm`, { item_ids })) as unknown as
        { created?: unknown[]; skipped?: unknown[]; conflicts?: unknown[] }
      const c = res.created?.length ?? 0
      const cf = res.conflicts?.length ?? 0
      notify(cf ? `已写入 ${c} 条，${cf} 条同名冲突需人工处理` : `已写入 ${c} 条评分项`, cf ? 'err' : 'ok')
      await loadDocs()
    } catch (e) { notify((e instanceof Error ? e.message : '') || '确认失败', 'err') }
    finally { setBusy(false) }
  }

  if (!docs) return <LoadingBlock />
  return (
    <>
      <PageTitle title="📑 招标文件解读" sub="提取要求与评分标准，人工确认后才写入评分矩阵" />
      <div className="panel sg-mb"><div className="panel-b sg-toolbar">
        <span className="sg-label">当前项目：</span>
        <ProjectSelect projects={projects} value={id} onChange={setProject} />
      </div></div>

      <Panel title="招标文件">
        {docs.length === 0 && <div className="sg-hint">该项目暂无招标文件（可在「招标文件」页上传解析）</div>}
        {docs.map((d) => (
          <div className="sg-row" key={d.id}>
            <span>{d.filename || `文档 #${d.id}`} · {d.status}</span>
            {d.confirmed ? <Tag tone="green">已确认</Tag>
              : d.extracted ? <Tag tone="blue">已解读 {d.scoring_count} 条</Tag> : null}
            <button className="btn ghost sg-btn-sm" disabled={busy} onClick={() => void runExtract(d.id)}>
              {busy ? '处理中…' : '解读'}
            </button>
          </div>
        ))}
      </Panel>

      {fields.length > 0 && (
        <div className="sg-mt14"><Panel title="招标要求（含原文依据）">
          {fields.map((f, i) => (
            <div className="sg-row" key={i}>
              <span><b>{f.field}</b>：{f.value}</span>
              <span className="sg-hint">{f.locator}</span>
            </div>
          ))}
        </Panel></div>
      )}

      {scores.length > 0 && (
        <div className="sg-mt14"><Panel title="评分标准（勾选后确认写入）">
          {scores.map((s, i) => (
            <div className="sg-row" key={i}>
              <label>
                <input type="checkbox" checked={!!picked[i]}
                  onChange={(e) => setPicked({ ...picked, [i]: e.target.checked })} />
                {' '}{s.category} · {s.name} · {s.max_score} 分
              </label>
              <span className="sg-hint">{s.quote}</span>
            </div>
          ))}
          <div className="sg-mt10">
            <button className="btn" disabled={busy} onClick={() => void doConfirm()}>
              {busy ? '写入中…' : '确认写入评分矩阵'}
            </button>
          </div>
        </Panel></div>
      )}
    </>
  )
}
