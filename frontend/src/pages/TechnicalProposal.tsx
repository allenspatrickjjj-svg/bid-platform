import { useEffect, useMemo, useState } from 'react'
import { api, type Id } from '../api'
import {
  PageTitle, Panel, Tag, useProjects, ProjectSelect,
  notify, LoadingBlock, Modal,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

interface Module {
  id: number; name: string; category?: string; progress?: number
  version: number; content?: string; updated_at?: string
}
interface Draft {
  execution_id: string; review_state: string
  target: { module_id: number; version: number }
  draft?: { result?: { content?: string; title?: string } }
}
interface Score { id: number; name: string; max_score?: number; requirement?: string; category?: string }

export default function TechnicalProposal() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const projectId: Id | undefined = pid ?? undefined
  const [modules, setModules] = useState<Module[] | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [body, setBody] = useState('')
  const [dirty, setDirty] = useState(false)
  const [scores, setScores] = useState<Score[]>([])
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const [conflict, setConflict] = useState<string | null>(null)

  const active = useMemo(
    () => (modules ?? []).find((m) => m.id === activeId) ?? null, [modules, activeId])

  const load = async (keepId?: number) => {
    if (!projectId) { setModules([]); return }
    try {
      const res = (await api.proposalModules(projectId)) as unknown as { modules: Module[] }
      setModules(res.modules)
      const next = keepId ?? activeId ?? res.modules[0]?.id ?? null
      setActiveId(next)
      const row = res.modules.find((m) => m.id === next)
      setBody(row?.content ?? '')
      setDirty(false)
    } catch (e) {
      setModules([])
      notify((e instanceof Error ? e.message : '') || '章节加载失败', 'err')
    }
  }

  useEffect(() => { void load() }, [projectId])

  // 评分要求参考（只读；来自当前项目的可信评分项）
  useEffect(() => {
    if (!projectId) { setScores([]); return }
    let alive = true
    void (async () => {
      try {
        const dash = (await api.get(`/api/projects/${projectId}/dashboard`)) as unknown as { scores?: Score[] }
        if (alive) setScores(dash.scores ?? [])
      } catch { if (alive) setScores([]) }
    })()
    return () => { alive = false }
  }, [projectId])

  const pick = (m: Module) => {
    if (dirty && !confirm('当前章节有未保存修改，切换将丢失。继续？')) return
    setActiveId(m.id); setBody(m.content ?? ''); setDirty(false); setDraft(null); setConflict(null)
  }

  const save = async () => {
    if (!active) return
    setBusy(true); setConflict(null)
    try {
      const res = (await api.saveModuleContent(active.id, body, active.version)) as unknown as { version: number }
      notify(`已保存，版本 v${res.version}`)
      await load(active.id)
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      if (/VERSION_CONFLICT|版本/.test(msg)) {
        setConflict('该章节已被他人修改（版本冲突）。请刷新后重试，系统不会覆盖他人内容。')
      } else notify(msg || '保存失败', 'err')
    } finally { setBusy(false) }
  }

  const generate = async () => {
    if (!active) { notify('请先选择章节', 'err'); return }
    setBusy(true); setDraft(null)
    try {
      const res = (await api.generateModuleDraft(active.id)) as unknown as Draft
      setDraft(res)
      notify('草稿已生成，需人工审批后才能应用')
    } catch (e) {
      notify((e instanceof Error ? e.message : '') || '生成失败', 'err')
    } finally { setBusy(false) }
  }

  const decide = async (action: 'approve' | 'reject') => {
    if (!draft) return
    setBusy(true)
    try {
      await (action === 'approve'
        ? api.approveReview(draft.execution_id)
        : api.rejectReview(draft.execution_id, { comments: '页面驳回' }))
      notify(action === 'approve' ? '已批准，可应用到正式章节' : '已驳回')
      setDraft({ ...draft, review_state: action === 'approve' ? 'APPROVED' : 'REJECTED' })
    } catch (e) { notify((e instanceof Error ? e.message : '') || '操作失败', 'err') }
    finally { setBusy(false) }
  }

  const applyDraft = async () => {
    if (!draft) return
    if (draft.review_state !== 'APPROVED') { notify('必须审批通过后才能应用', 'err'); return }
    setBusy(true)
    try {
      await api.applyReview(draft.execution_id)
      notify('已应用到正式章节')
      setDraft(null)
      await load(active?.id)
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      if (/ALREADY_APPLIED|已应用/.test(msg)) notify('该草稿已应用过，请重新生成', 'err')
      else if (/VERSION_CONFLICT/.test(msg)) setConflict('章节版本已变化，请刷新后重新生成草稿。')
      else notify(msg || '应用失败', 'err')
    } finally { setBusy(false) }
  }

  if (!modules) return <LoadingBlock />
  const draftText = draft?.draft?.result?.content ?? ''

  return (
    <>
      <PageTitle title="📝 技术方案编制" sub="按章节生成草稿，人工审批后写入正式方案；正文不落库前不影响业务数据" />
      <div className="panel sg-mb"><div className="panel-b sg-toolbar">
        <span className="sg-label">当前项目：</span>
        <ProjectSelect projects={projects} value={projectId} onChange={setPid} />
      </div></div>

      <div className="grid-2-1">
        <Panel title="章节">
          {modules.length === 0 && <div className="sg-hint">该项目暂无技术方案章节</div>}
          {(modules ?? []).map((m) => (
            <div className={`sg-row ${m.id === activeId ? 'sg-active' : ''}`} key={m.id}
              onClick={() => pick(m)} style={{ cursor: 'pointer' }}>
              <span>{m.name}</span>
              <span className="sg-hint">v{m.version}{m.content ? ' · 已填写' : ' · 空'}</span>
            </div>
          ))}
        </Panel>

        <Panel title="评分要求参考（当前项目）">
          {scores.length === 0 && <div className="sg-hint">暂无评分项</div>}
          {scores.map((s) => (
            <div className="sg-row" key={s.id}>
              <span>{s.name} · {s.max_score ?? 0} 分</span>
              <span className="sg-hint">{s.requirement || '无说明'}</span>
            </div>
          ))}
        </Panel>
      </div>

      {active && (
        <div className="sg-mt14">
          <Panel title={`${active.name}（v${active.version}）`}>
            <textarea className="inp" rows={10} value={body}
              onChange={(e) => { setBody(e.target.value); setDirty(true) }}
              placeholder="章节正文…" />
            <div className="sg-toolbar sg-mt10">
              <button className="btn" disabled={busy || !dirty} onClick={() => void save()}>保存草稿</button>
              <button className="btn ghost" disabled={busy} onClick={() => void generate()}>
                {busy ? '生成中…' : 'AI 生成草稿'}
              </button>
              {dirty && <Tag tone="blue">未保存</Tag>}
            </div>
            {conflict && <div className="sg-hint sg-mt10" style={{ color: '#b42318' }}>{conflict}</div>}
          </Panel>
        </div>
      )}

      {draft && (
        <Modal title="AI 草稿（需审批）" onClose={() => setDraft(null)} width={760}
          footer={<>
            <button className="btn ghost" disabled={busy} onClick={() => void decide('reject')}>驳回</button>
            <button className="btn ghost" disabled={busy || draft.review_state === 'APPROVED'}
              onClick={() => void decide('approve')}>批准</button>
            <button className="btn" disabled={busy || draft.review_state !== 'APPROVED'}
              onClick={() => void applyDraft()}>应用到章节</button>
          </>}>
          <div className="sg-hint">状态：{draft.review_state} · 草稿不会自动写入正式方案</div>
          <pre className="sg-pre" style={{ whiteSpace: 'pre-wrap' }}>{draftText || '（无正文）'}</pre>
        </Modal>
      )}
    </>
  )
}
