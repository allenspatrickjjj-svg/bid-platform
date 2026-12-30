import { useEffect, useState } from 'react'
import { api, type Id } from '../api'
import {
  PageTitle, Panel, Tag, useProjects, ProjectSelect,
  notify, LoadingBlock,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

interface Item {
  id?: number; order?: number; title: string; question: string
  question_type?: string; suggestion?: string; severity?: string
  included: boolean; source_quote?: string; source_locator?: string
}
interface Letter {
  id: number; title: string; status: string; version: number
  items: Item[]; confirmed_by?: string | null
}
interface DocRow { id: number; filename?: string; status?: string; confirmed?: boolean }

export default function ClarificationLetter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const projectId: Id | undefined = pid ?? undefined
  const [letters, setLetters] = useState<{ id: number; title: string; status: string; items: number; version: number }[] | null>(null)
  const [letter, setLetter] = useState<Letter | null>(null)
  const [docs, setDocs] = useState<DocRow[]>([])
  const [busy, setBusy] = useState(false)

  const loadList = async () => {
    if (!projectId) { setLetters([]); return }
    try {
      const res = (await api.clarificationLetters(projectId)) as unknown as { letters: typeof letters }
      setLetters(res.letters)
    } catch { setLetters([]) }
  }
  useEffect(() => { void loadList() }, [projectId])

  useEffect(() => {
    if (!projectId) return
    void (async () => {
      try {
        const r = (await api.get(`/api/bid-intel/documents?project_id=${projectId}`)) as unknown as { documents: DocRow[] }
        setDocs(r.documents ?? [])
      } catch { setDocs([]) }
    })()
  }, [projectId])

  const open = async (id: number) => {
    try { setLetter((await api.getClarification(id)) as unknown as Letter) }
    catch (e) { notify(e instanceof Error ? e.message : '加载失败', 'err') }
  }

  const create = async (documentId?: number) => {
    if (!projectId) { notify('请先选择项目', 'err'); return }
    setBusy(true)
    try {
      const res = (await api.createClarification({ project_id: projectId, document_id: documentId })) as unknown as Letter
      setLetter(res); await loadList()
      notify(res.items.length ? `已生成 ${res.items.length} 条候选问题` : '未识别到待澄清问题，可手工添加')
    } catch (e) { notify(e instanceof Error ? e.message : '生成失败', 'err') }
    finally { setBusy(false) }
  }

  const patchItem = (idx: number, patch: Partial<Item>) => {
    if (!letter) return
    const items = letter.items.map((it, i) => (i === idx ? { ...it, ...patch } : it))
    setLetter({ ...letter, items })
  }
  const move = (idx: number, dir: -1 | 1) => {
    if (!letter) return
    const to = idx + dir
    if (to < 0 || to >= letter.items.length) return
    const items = [...letter.items]
    const a = items[idx], b = items[to]
    if (!a || !b) return
    items[idx] = b; items[to] = a
    setLetter({ ...letter, items })
  }

  const save = async () => {
    if (!letter) return
    setBusy(true)
    try {
      const res = (await api.saveClarification(letter.id, {
        title: letter.title, expected_version: letter.version, items: letter.items,
      })) as unknown as Letter
      setLetter(res); await loadList()
      notify(`草稿已保存 v${res.version}`)
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      notify(/VERSION_CONFLICT|版本/.test(msg) ? '版本冲突：请刷新后重试，不会覆盖他人修改' : (msg || '保存失败'), 'err')
    } finally { setBusy(false) }
  }

  const confirmLetter = async () => {
    if (!letter) return
    if (!confirm('确认后将生成正式问询函，内容不可再修改。继续？')) return
    setBusy(true)
    try {
      const res = (await api.confirmClarification(letter.id)) as unknown as Letter
      setLetter(res); await loadList()
      notify('已确认，可导出正式问询函')
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      if (/403/.test(msg)) notify('无审核权限（需要 agent.review）', 'err')
      else notify(msg || '确认失败', 'err')
    } finally { setBusy(false) }
  }

  const exportDoc = async () => {
    if (!letter) return
    setBusy(true)
    try {
      const blob = await api.exportClarification(letter.id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = `澄清问询函-${letter.id}.docx`; a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      notify(e instanceof Error ? e.message : '导出失败（仅已确认可导出）', 'err')
    } finally { setBusy(false) }
  }

  if (!letters) return <LoadingBlock />

  return (
    <>
      <PageTitle title="❓ 澄清问询函" sub="从招标文件识别待澄清问题，人工编辑与确认后导出正式函件" />
      <div className="panel sg-mb"><div className="panel-b sg-toolbar">
        <span className="sg-label">当前项目：</span>
        <span data-testid="cl-project"><ProjectSelect projects={projects} value={projectId} onChange={setPid} /></span>
        <button className="btn" disabled={busy} onClick={() => void create(docs[0]?.id)}>
          {busy ? '处理中…' : '从招标文件生成'}
        </button>
      </div>
      {docs.length > 0 && (
        <div className="sg-hint sg-mt10">
          可用文档：{docs.map((d) => d.filename || `#${d.id}`).join('、')}
        </div>
      )}
      </div>

      <div className="grid-2-1">
        <Panel title="问询函">
          {letters.length === 0 && <div className="sg-hint">暂无问询函</div>}
          {letters.map((l) => (
            <div className="sg-row" key={l.id} style={{ cursor: 'pointer' }}
              data-testid={`cl-letter-${l.id}`} onClick={() => void open(l.id)}>
              <span>{l.title}（{l.items} 条）</span>
              <span className="sg-hint">v{l.version} · {l.status === 'CONFIRMED'
                ? <Tag tone="green">已确认</Tag> : <Tag tone="blue">草稿</Tag>}</span>
            </div>
          ))}
        </Panel>
        <Panel title="操作">
          <div className="sg-hint">草稿可改；确认后锁定并成为正式函件。</div>
          <div className="sg-toolbar sg-mt10">
            <button data-testid="cl-save" className="btn ghost" disabled={busy || !letter || letter.status === 'CONFIRMED'}
              onClick={() => void save()}>保存草稿</button>
            <button data-testid="cl-confirm" className="btn ghost" disabled={busy || !letter || letter.status === 'CONFIRMED'}
              onClick={() => void confirmLetter()}>确认正式</button>
            <button data-testid="cl-export" className="btn" disabled={busy || !letter || letter.status !== 'CONFIRMED'}
              onClick={() => void exportDoc()}>导出 DOCX</button>
          </div>
        </Panel>
      </div>

      {letter && (
        <div className="sg-mt14">
          <Panel title={`${letter.title}（v${letter.version} · ${letter.status}）`}>
            {letter.items.map((it, idx) => (
              <div className="sg-row" key={it.id ?? idx} style={{ alignItems: 'flex-start' }}>
                <div style={{ flex: 1 }}>
                  <input className="inp" value={it.title}
                    onChange={(e) => patchItem(idx, { title: e.target.value })} />
                  <textarea data-testid={`cl-q-${idx}`} className="inp sg-mt6" rows={2} value={it.question}
                    onChange={(e) => patchItem(idx, { question: e.target.value })} />
                  {it.source_quote && (
                    <div className="sg-hint">依据（{it.source_locator}）：{it.source_quote}</div>
                  )}
                </div>
                <div className="sg-toolbar">
                  <label className="sg-hint">
                    <input type="checkbox" checked={it.included}
                      onChange={(e) => patchItem(idx, { included: e.target.checked })} /> 采用
                  </label>
                  <button className="btn ghost sg-btn-sm" onClick={() => move(idx, -1)}>↑</button>
                  <button className="btn ghost sg-btn-sm" onClick={() => move(idx, 1)}>↓</button>
                </div>
              </div>
            ))}
            {letter.items.length === 0 && <div className="sg-hint">暂无问题条目</div>}
          </Panel>
        </div>
      )}
    </>
  )
}
