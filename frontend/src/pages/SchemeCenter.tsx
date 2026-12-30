import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import { writeFailureMessage } from '../writeErrors'
import CitationText, { type CitationItem } from '../CitationText'
import KnowledgeSourcePicker from '../KnowledgeSourcePicker'
import {
  PageTitle, Panel, Tag, Bar, useProjects, useDashboard, ProjectSelect,
  useReload, FormModal, Modal, notify, confirmDelete, LoadingBlock, EmptyRow, type FormField,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

const FIELDS: FormField[] = [
  { key: 'name', label: '模块名称', required: true, half: true, placeholder: '如：技术方案 / 售后服务方案' },
  { key: 'category', label: '模块类别', type: 'select', options: ['技术', '商务'], half: true, default: '技术' },
  { key: 'progress', label: '编制进度（%）', type: 'number', default: 0 },
]

// extends UnknownRecord：需作为 FormModal initial 传入
interface SchemeModule extends UnknownRecord {
  id: Id
  name: string
  category: string
  progress: number
}

interface Dashboard { schemes: SchemeModule[] }

interface RewriteData {
  title?: string
  content?: string
  outline?: string[]
  key_points?: string[]
  materials_needed?: string[]
  citations?: CitationItem[]
  engine?: string
  note?: string
  generated_at?: string
}

interface RewriteState { module: SchemeModule; data: RewriteData }

export default function SchemeCenter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const id: Id | undefined = pid ?? undefined
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [editing, setEditing] = useState<SchemeModule | 'new' | null>(null)
  const [rw, setRw] = useState<RewriteState | null>(null)      // { module, data }
  const [busy, setBusy] = useState<Id | null>(null)
  const [batchBusy, setBatchBusy] = useState(false)
  const [sourceIds, setSourceIds] = useState<Id[]>([])

  if (!d) return <LoadingBlock />

  const rewrite = async (s: SchemeModule) => {
    setBusy(s.id)
    try {
      // d 已非空 ⇒ id 必然已解析（useDashboard 对未解析 id 返回 null）
      const data = (await api.rewriteModule(id as Id, s.name, s.category, sourceIds)) as unknown as RewriteData
      setRw({ module: s, data })
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '生成失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const rewriteAll = async () => {
    if (!d.schemes.length) return
    setBatchBusy(true)
    let last: RewriteState | null = null
    try {
      for (const s of d.schemes) {
        last = { module: s, data: (await api.rewriteModule(id as Id, s.name, s.category, sourceIds)) as unknown as RewriteData }
      }
      setRw(last)
      notify(`已完成 ${d.schemes.length} 个模块的重写`)
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '批量重写失败', 'err')
    } finally {
      setBatchBusy(false)
    }
  }

  const save = async (form: UnknownRecord) => {
    const payload = { ...form, project_id: id, progress: Math.max(0, Math.min(100, Number(form.progress) || 0)) }
    try {
      if (editing === 'new') {
        await api.create('scheme', payload)
        notify('方案模块已新增')
      } else if (editing) {
        await api.update('scheme', editing.id, payload)
        notify('方案模块已更新')
      }
      setEditing(null)
      bump()
    } catch (e: unknown) {
      // V1.0-42：写失败必须可见（canonical 靶 409 指引至「作战项目」页），
      // 且保持弹窗打开以便修正后重试
      notify(writeFailureMessage(editing === 'new' ? '新增方案模块' : '更新方案模块', e), 'err')
    }
  }

  const del = async (s: SchemeModule) => {
    if (!confirmDelete(s.name)) return
    try {
      await api.remove('scheme', s.id)
      notify('方案模块已删除')
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('删除方案模块', e), 'err')
    }
  }

  const setProgress = async (s: SchemeModule, v: number) => {
    try {
      await api.update('scheme', s.id, { progress: v })
      notify(`「${s.name}」进度已更新为 ${v}%`)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage(`更新「${s.name}」进度`, e), 'err')
    }
  }

  const avg = d.schemes.length ? Math.round(d.schemes.reduce((a, s) => a + s.progress, 0) / d.schemes.length) : 0

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="sch-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
        </div>
      </Panel>
    )
  }

  return (
    <>
      <PageTitle title="📝 模块化方案编制中心" sub="按评审标准拆分为独立模块，支持套用历史模板针对当前项目重写" />
      <div className="panel sch-mb" >
        <div className="panel-b sch-toolbar" >
          <span className="sch-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="sch-meta-right">
            {d.schemes.length} 个模块 · 平均进度 <b className="sch-link">{avg}%</b>
          </span>
          <button className="btn ghost" disabled={batchBusy || !d.schemes.length} onClick={() => void rewriteAll()}>
            {batchBusy && <span className="spin" />}{batchBusy ? '批量重写中…' : '✦ 套用模板批量重写'}
          </button>
          <button className="btn" onClick={() => setEditing('new')}>＋ 新增模块</button>
        </div>
      </div>
      <KnowledgeSourcePicker value={sourceIds} onChange={setSourceIds} disabled={batchBusy || busy !== null} />

      {d.schemes.length === 0 && <div className="panel"><EmptyRow>暂无方案模块，点击「＋ 新增模块」按评审标准拆分</EmptyRow></div>}

      <div className="grid-3">
        {d.schemes.map((s) => (
          <Panel key={s.id} title={s.name} extra={<Tag tone={s.category === '技术' ? 'blue' : 'purple'}>{s.category}</Tag>}>
            <div className="sch-row">
              <div className="sch-flex1"><Bar value={s.progress} tone={s.progress === 100 ? 'green' : s.progress < 50 ? 'red' : ''} /></div>
              <span className="pct">{s.progress}%</span>
            </div>
            <div className="sch-hint">
              {s.progress === 100 ? '已完成' : s.progress > 0 ? '编制中' : '未开始'}
            </div>
            <div className="sch-chip-row">
              <button className="btn ghost sch-btn-sm"  disabled={busy === s.id} onClick={() => void rewrite(s)}>
                {busy === s.id && <span className="spin" />}{busy === s.id ? '生成中…' : '✦ 套用模板重写'}
              </button>
              <button className="op" onClick={() => void setProgress(s, Math.min(100, s.progress + 25))}>+25%</button>
              <button className="op" onClick={() => void setProgress(s, 100)}>标记完成</button>
              <button className="op" onClick={() => setEditing(s)}>编辑</button>
              <button className="op danger" onClick={() => void del(s)}>删除</button>
            </div>
          </Panel>
        ))}
      </div>

      {rw && (
        <Modal
          title={<><span>✦ </span><CitationText text={rw.data.title || rw.module.name} citations={rw.data.citations} fieldPath="$.title" /></>}
          onClose={() => setRw(null)}
          width={760}
          footer={
            <>
              <span className="sch-note-right">
                引擎：{rw.data.engine === 'llm' ? '真实大模型' : '规则化示例'} · {rw.data.note} · {rw.data.generated_at}
              </span>
              <button className="btn ghost" onClick={() => setRw(null)}>关闭</button>
              <button className="btn" onClick={async () => {
                try {
                  await api.update('scheme', rw.module.id, { progress: 100 })
                  notify(`「${rw.module.name}」已标记完成`)
                  setRw(null); bump()
                } catch (e: unknown) {
                  notify(writeFailureMessage(`标记「${rw.module.name}」完成`, e), 'err')
                }
              }}>标记为已完成</button>
            </>
          }
        >
          {rw.data.outline && rw.data.outline.length > 0 && (
            <>
              <div className="sch-head">内容大纲</div>
              <div className="sch-tag-row">
                {rw.data.outline.map((o, i) => <Tag key={i} tone="blue"><CitationText text={o} citations={rw.data.citations} fieldPath={`$.outline[${i}]`} /></Tag>)}
              </div>
            </>
          )}
          <div className="sch-head2">方案内容</div>
          <div className="sch-pre">
            <CitationText text={rw.data.content} citations={rw.data.citations} fieldPath="$.content" />
          </div>
          {rw.data.key_points && rw.data.key_points.length > 0 && (
            <>
              <div className="sch-head3">关键量化承诺</div>
              <ul className="sch-list">
                {rw.data.key_points.map((k, i) => <li key={i}><CitationText text={k} citations={rw.data.citations} fieldPath={`$.key_points[${i}]`} /></li>)}
              </ul>
            </>
          )}
          {rw.data.materials_needed && rw.data.materials_needed.length > 0 && (
            <>
              <div className="sch-head3">需补充材料</div>
              <div className="sch-chip-row2">
                {rw.data.materials_needed.map((m, i) => <Tag key={i} tone="amber"><CitationText text={m} citations={rw.data.citations} fieldPath={`$.materials_needed[${i}]`} /></Tag>)}
              </div>
            </>
          )}
        </Modal>
      )}

      {editing && (
        <FormModal
          title={editing === 'new' ? '新增方案模块' : `编辑模块 · ${editing.name}`}
          fields={FIELDS}
          initial={editing === 'new' ? {} : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
          width={520}
        />
      )}
    </>
  )
}
