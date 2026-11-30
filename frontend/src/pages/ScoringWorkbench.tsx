import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Item = {
  item_id: number; name: string; max_score: number; requirement: string
  requirement_name?: string; evidence_count: number; has_evidence: boolean
  task_id: number | null; task_status: string | null; task_version: number | null
}
type Overview = {
  project: { id: number; name: string; code?: string }
  totals: Record<string, number>
  groups: Record<'technical' | 'commercial' | 'price', Item[]>
  chapters: Array<{ id: number; name: string; category: string; order_no: number; status: string; objective?: string }>
  summary: { exists: boolean; updated_at?: string | null }
  tasks: Array<{ id: number; title: string; status: string; version: number; score_item_id: number | null; chapter_id: number | null }>
}
type Chapter = {
  id: number; name: string; order_no: number; category: string; objective: string
  focus: string; details: string; materials: string; status: string
  score_items: Array<{ id: number; name: string; max_score: number }>
  score_total: number
}

const TAB = [
  ['overview', '项目概况'],
  ['summary', '建设内容总结'],
  ['technical', '技术评分'],
  ['commercial', '商务评分'],
  ['outline', '标书框架'],
  ['progress', '编写进度与审核'],
] as const

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿', pending_review: '待审核', approved: '已通过', rejected: '退回修改',
}
const CAT_LABEL: Record<string, string> = { technical: '技术', commercial: '商务', price: '价格' }

export default function ScoringWorkbench() {
  const { projectId } = useParams()
  const pid = Number(projectId)
  const [tab, setTab] = useState<(typeof TAB)[number][0]>('overview')
  const [ov, setOv] = useState<Overview | null>(null)
  const [summary, setSummary] = useState('')
  const [chapters, setChapters] = useState<Chapter[]>([])
  const [busy, setBusy] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [draft, setDraft] = useState('')

  const load = useCallback(async () => {
    try {
      const [o, s, ol] = await Promise.all([
        api.workbenchOverview(pid),
        api.workbenchSummary(pid),
        api.workbenchOutline(pid),
      ])
      setOv(o as unknown as Overview)
      setSummary((s as { content?: string }).content || '')
      setChapters((ol as { chapters?: Chapter[] }).chapters || [])
    } catch (e) {
      notify((e as Error).message || '加载工作台失败', 'err')
    }
  }, [pid])

  useEffect(() => { void load() }, [load])

  const genSummary = async () => {
    setBusy('生成中…')
    try {
      const r = await api.generateWorkbenchSummary(pid)
      setSummary((r as { content: string }).content)
      notify('已按招标资料生成总结，可编辑后保存')
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
    finally { setBusy('') }
  }

  const saveSummary = async () => {
    setBusy('保存中…')
    try {
      await api.saveWorkbenchSummary(pid, summary)
      notify('总结已保存')
      await load()
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
    finally { setBusy('') }
  }

  const copySummary = async () => {
    try {
      await navigator.clipboard.writeText(summary)
      notify('已复制纯文本')
    } catch { notify('复制失败，请手动选择文本', 'err') }
  }

  const genOutline = async () => {
    setBusy('生成框架…')
    try {
      const r = await api.generateWorkbenchOutline(pid)
      setChapters((r as { chapters?: Chapter[] }).chapters || [])
      notify('标书框架已生成')
      await load()
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
    finally { setBusy('') }
  }

  const newTask = async (item: Item) => {
    try {
      const chapter = chapters.find((c) => c.score_items.some((s) => s.id === item.item_id))
      await api.createWorkbenchTask(pid, { score_item_id: item.item_id, chapter_id: chapter?.id })
      notify(`已创建编写任务：${item.name}`)
      await load()
    } catch (e) { notify((e as Error).message || '创建任务失败', 'err') }
  }

  const saveTask = async (taskId: number, content: string, status?: string) => {
    try {
      await api.updateWorkbenchTask(taskId, { content, status })
      notify(status ? `已${STATUS_LABEL[status] || status}` : '已保存')
      setEditing(null)
      await load()
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
  }

  const totals = ov?.totals || {}
  const pending = useMemo(() => (ov?.tasks || []).filter((t) => t.status === 'pending_review').length, [ov])

  if (!ov) return <Panel title="评分工作台">加载中…</Panel>

  const renderItems = (cat: 'technical' | 'commercial') => {
    const rows = ov.groups[cat] || []
    if (!rows.length) return <EmptyBlock>该类别暂无评分项</EmptyBlock>
    return (
      <div className="sw-scroll">
        <table>
          <thead>
            <tr><th>评分项</th><th>分值</th><th>招标要求</th><th>证据</th><th>方案</th><th>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((it) => (
              <tr key={it.item_id} data-testid={`wb-item-${it.item_id}`}>
                <td>{it.name}</td>
                <td>{it.max_score}</td>
                <td className="sw-muted-clip">{it.requirement ? it.requirement.slice(0, 90) : '—'}</td>
                <td>{it.has_evidence ? `已有 ${it.evidence_count}` : '缺失'}</td>
                <td>{it.task_status ? `${STATUS_LABEL[it.task_status] || it.task_status} v${it.task_version}` : '未开始'}</td>
                <td>
                  {it.task_id ? (
                    <button className="btn ghost sw-btn-xs"
                            onClick={() => { setEditing(it.task_id as number); setDraft('') }}>编写</button>
                  ) : (
                    <button className="btn ghost sw-btn-xs" onClick={() => newTask(it)}>创建任务</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <>
      <PageTitle title={`评分工作台 · ${ov.project.name}`}
                 sub={`项目编号 ${ov.project.code || '待确认'} · 技术 ${totals.technical || 0} 分 · 商务 ${totals.commercial || 0} 分 · 价格 ${totals.price || 0} 分`} />

      <div className="sw-tabs" role="tablist">
        {TAB.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key}
                  className={`btn ghost ${tab === key ? 'active' : ''}`}
                  data-testid={`wb-tab-${key}`} onClick={() => setTab(key)}>
            {label}{key === 'progress' && pending ? `（${pending} 待审）` : ''}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <>
          <Panel title="评分构成">
            <table>
              <thead><tr><th>类别</th><th>分值</th><th>评分项数</th></tr></thead>
              <tbody>
                {(['technical', 'commercial', 'price'] as const).map((k) => (
                  <tr key={k}>
                    <td>{CAT_LABEL[k]}</td><td>{totals[k] || 0}</td>
                    <td>{(ov.groups[k] || []).length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="sw-note">价格评分本期仅展示规则，计算引擎在下一期实现。</p>
          </Panel>
          <Panel title="标书框架概览">
            {ov.chapters.length === 0
              ? <EmptyBlock>尚未生成标书框架，去「标书框架」页生成</EmptyBlock>
              : <ul className="sw-note">{ov.chapters.map((c) => <li key={c.id}>{c.order_no}. {c.name}（{CAT_LABEL[c.category] || c.category}）</li>)}</ul>}
          </Panel>
        </>
      )}

      {tab === 'summary' && (
        <Panel title="项目建设内容总结">
          <div className="sw-tools">
            <button className="btn" onClick={genSummary} disabled={!!busy} data-testid="wb-gen-summary">
              {busy || '按招标资料生成'}
            </button>
            <button className="btn ghost" onClick={saveSummary} disabled={!!busy || !summary} data-testid="wb-save-summary">保存</button>
            <button className="btn ghost" onClick={copySummary} disabled={!summary} data-testid="wb-copy-summary">一键复制</button>
            {ov.summary.exists && <span className="sw-note">上次保存：{ov.summary.updated_at}</span>}
          </div>
          <textarea rows={22} style={{ width: '100%', fontFamily: 'inherit' }}
                    data-testid="wb-summary-text" value={summary}
                    onChange={(e) => setSummary(e.target.value)}
                    placeholder="点击「按招标资料生成」，或直接手写总结" />
        </Panel>
      )}

      {tab === 'technical' && <Panel title={`技术评分（${totals.technical || 0} 分）`}>{renderItems('technical')}</Panel>}
      {tab === 'commercial' && (
        <Panel title={`商务评分（${totals.commercial || 0} 分）`}>
          <p className="sw-note">售后服务、进度安排、培训等方案型评分项可直接创建编写任务；纯资质/业绩类以证明材料为主。</p>
          {renderItems('commercial')}
        </Panel>
      )}

      {tab === 'outline' && (
        <Panel title={`标书框架（${chapters.length} 章）`}>
          <div className="sw-tools">
            <button className="btn" onClick={genOutline} disabled={!!busy} data-testid="wb-gen-outline">
              {busy || (chapters.length ? '已生成（重新生成需先清空）' : '按评分项生成框架')}
            </button>
          </div>
          {chapters.length === 0 ? <EmptyBlock>尚未生成</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>#</th><th>章节</th><th>对应评分项</th><th>分值</th><th>编写目标</th></tr></thead>
                <tbody>
                  {chapters.map((c) => (
                    <tr key={c.id}>
                      <td>{c.order_no}</td>
                      <td>{c.name}</td>
                      <td>{c.score_items.map((s) => s.name).join('、') || '—'}</td>
                      <td>{c.score_total}</td>
                      <td className="sw-muted-clip">{c.objective}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {tab === 'progress' && (
        <Panel title="编写进度与审核">
          {(ov.tasks || []).length === 0 ? <EmptyBlock>还没有编写任务</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>任务</th><th>状态</th><th>版本</th><th>操作</th></tr></thead>
                <tbody>
                  {ov.tasks.map((t) => (
                    <tr key={t.id} data-testid={`wb-task-${t.id}`}>
                      <td>{t.title}</td>
                      <td>{STATUS_LABEL[t.status] || t.status}</td>
                      <td>v{t.version}</td>
                      <td>
                        <button className="btn ghost sw-btn-xs" onClick={() => { setEditing(t.id); setDraft('') }}>编辑</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'pending_review')}>提交审核</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'approved')}>通过</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'rejected')}>退回</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {editing !== null && (
            <div className="sw-tools" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
              <textarea rows={10} data-testid="wb-task-editor" value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        placeholder="在此编写方案正文（保存后生成新版本）" />
              <div>
                <button className="btn" onClick={async () => {
                  await saveTask(editing, draft)
                  setEditing(null)
                }}>保存草稿</button>
                <button className="btn ghost" onClick={() => setEditing(null)}>关闭</button>
              </div>
            </div>
          )}
        </Panel>
      )}
    </>
  )
}
