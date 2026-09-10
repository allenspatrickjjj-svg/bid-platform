import { useState } from 'react'
import { api } from '../api.js'
import CitationText from '../CitationText.jsx'
import KnowledgeSourcePicker from '../KnowledgeSourcePicker.jsx'
import {
  PageTitle, Panel, Tag, Bar, useProjects, useProjectParam, useDashboard, ProjectSelect,
  useReload, FormModal, Modal, notify, confirmDelete,
} from '../components.jsx'

const FIELDS = [
  { key: 'name', label: '模块名称', required: true, half: true, placeholder: '如：技术方案 / 售后服务方案' },
  { key: 'category', label: '模块类别', type: 'select', options: ['技术', '商务'], half: true, default: '技术' },
  { key: 'progress', label: '编制进度（%）', type: 'number', default: 0 },
]

export default function SchemeCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk)
  const [editing, setEditing] = useState(null)
  const [rw, setRw] = useState(null)      // { module, data }
  const [busy, setBusy] = useState(null)
  const [batchBusy, setBatchBusy] = useState(false)
  const [sourceIds, setSourceIds] = useState([])

  if (!d) return <div className="empty">加载中…</div>

  const rewrite = async (s) => {
    setBusy(s.id)
    try {
      const data = await api.rewriteModule(id, s.name, s.category, sourceIds)
      setRw({ module: s, data })
    } catch (e) {
      notify(e.message || '生成失败', 'err')
    } finally {
      setBusy(null)
    }
  }

  const rewriteAll = async () => {
    if (!d.schemes.length) return
    setBatchBusy(true)
    let last = null
    try {
      for (const s of d.schemes) {
        last = { module: s, data: await api.rewriteModule(id, s.name, s.category, sourceIds) }
      }
      setRw(last)
      notify(`已完成 ${d.schemes.length} 个模块的重写`)
    } catch (e) {
      notify(e.message || '批量重写失败', 'err')
    } finally {
      setBatchBusy(false)
    }
  }

  const save = async (form) => {
    const payload = { ...form, project_id: id, progress: Math.max(0, Math.min(100, Number(form.progress) || 0)) }
    if (editing === 'new') {
      await api.create('scheme', payload)
      notify('方案模块已新增')
    } else {
      await api.update('scheme', editing.id, payload)
      notify('方案模块已更新')
    }
    setEditing(null)
    bump()
  }

  const del = async (s) => {
    if (!confirmDelete(s.name)) return
    await api.remove('scheme', s.id)
    notify('方案模块已删除')
    bump()
  }

  const setProgress = async (s, v) => {
    await api.update('scheme', s.id, { progress: v })
    notify(`「${s.name}」进度已更新为 ${v}%`)
    bump()
  }

  const avg = d.schemes.length ? Math.round(d.schemes.reduce((a, s) => a + s.progress, 0) / d.schemes.length) : 0

  return (
    <>
      <PageTitle title="📝 模块化方案编制中心" sub="按评审标准拆分为独立模块，支持套用历史模板针对当前项目重写" />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span style={{ marginLeft: 'auto', fontSize: 13, color: 'var(--text-2)' }}>
            {d.schemes.length} 个模块 · 平均进度 <b style={{ color: 'var(--primary)' }}>{avg}%</b>
          </span>
          <button className="btn ghost" disabled={batchBusy || !d.schemes.length} onClick={rewriteAll}>
            {batchBusy && <span className="spin" />}{batchBusy ? '批量重写中…' : '✦ 套用模板批量重写'}
          </button>
          <button className="btn" onClick={() => setEditing('new')}>＋ 新增模块</button>
        </div>
      </div>
      <KnowledgeSourcePicker value={sourceIds} onChange={setSourceIds} disabled={batchBusy || busy !== null} />

      {d.schemes.length === 0 && <div className="panel"><div className="empty-row">暂无方案模块，点击「＋ 新增模块」按评审标准拆分</div></div>}

      <div className="grid-3">
        {d.schemes.map((s) => (
          <Panel key={s.id} title={s.name} extra={<Tag tone={s.category === '技术' ? 'blue' : 'purple'}>{s.category}</Tag>}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
              <Bar value={s.progress} tone={s.progress === 100 ? 'green' : s.progress < 50 ? 'red' : ''} style={{ flex: 1 }} />
              <span className="pct">{s.progress}%</span>
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>
              {s.progress === 100 ? '已完成' : s.progress > 0 ? '编制中' : '未开始'}
            </div>
            <div style={{ display: 'flex', gap: 6, marginTop: 12, flexWrap: 'wrap' }}>
              <button className="btn ghost" style={{ padding: '5px 10px', fontSize: 12 }} disabled={busy === s.id} onClick={() => rewrite(s)}>
                {busy === s.id && <span className="spin" />}{busy === s.id ? '生成中…' : '✦ 套用模板重写'}
              </button>
              <button className="op" onClick={() => setProgress(s, Math.min(100, s.progress + 25))}>+25%</button>
              <button className="op" onClick={() => setProgress(s, 100)}>标记完成</button>
              <button className="op" onClick={() => setEditing(s)}>编辑</button>
              <button className="op danger" onClick={() => del(s)}>删除</button>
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
              <span style={{ marginRight: 'auto', fontSize: 12, color: 'var(--text-3)' }}>
                引擎：{rw.data.engine === 'llm' ? '真实大模型' : '规则化示例'} · {rw.data.note} · {rw.data.generated_at}
              </span>
              <button className="btn ghost" onClick={() => setRw(null)}>关闭</button>
              <button className="btn" onClick={async () => {
                await api.update('scheme', rw.module.id, { progress: 100 })
                notify(`「${rw.module.name}」已标记完成`)
                setRw(null); bump()
              }}>标记为已完成</button>
            </>
          }
        >
          {rw.data.outline?.length > 0 && (
            <>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>内容大纲</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 14 }}>
                {rw.data.outline.map((o, i) => <Tag key={i} tone="blue"><CitationText text={o} citations={rw.data.citations} fieldPath={`$.outline[${i}]`} /></Tag>)}
              </div>
            </>
          )}
          <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>方案内容</div>
          <div style={{ fontSize: 13, lineHeight: 1.85, whiteSpace: 'pre-wrap', color: 'var(--text-2)' }}>
            <CitationText text={rw.data.content} citations={rw.data.citations} fieldPath="$.content" />
          </div>
          {rw.data.key_points?.length > 0 && (
            <>
              <div style={{ fontWeight: 600, fontSize: 13, margin: '14px 0 6px' }}>关键量化承诺</div>
              <ul style={{ paddingLeft: 18, fontSize: 13, color: 'var(--text-2)', lineHeight: 1.8 }}>
                {rw.data.key_points.map((k, i) => <li key={i}><CitationText text={k} citations={rw.data.citations} fieldPath={`$.key_points[${i}]`} /></li>)}
              </ul>
            </>
          )}
          {rw.data.materials_needed?.length > 0 && (
            <>
              <div style={{ fontWeight: 600, fontSize: 13, margin: '14px 0 6px' }}>需补充材料</div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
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
