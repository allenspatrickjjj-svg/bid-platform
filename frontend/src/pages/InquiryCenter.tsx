import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import {
  PageTitle, Panel, Tag, useProjects, useProjectParam, useDashboard, ProjectSelect,
  useReload, FormModal, notify, confirmDelete, EmptyBlock, LoadingBlock, EmptyRow, type FormField,
} from '../components'

const statusTag: Record<string, string> = { '待发函': 'red', '待确认': 'amber', '已解决': 'green' }
const NEXT_STATUS: Record<string, string> = { '待发函': '待确认', '待确认': '已解决' }

const FIELDS: FormField[] = [
  { key: 'question', label: '疑问内容', required: true, placeholder: '如：招标文件 P.32 与 P.57 存储容量描述不一致' },
  { key: 'status', label: '处理状态', type: 'select', options: ['待发函', '待确认', '已解决'], half: true, default: '待发函' },
  { key: 'source', label: '原文依据', type: 'textarea', rows: 2, placeholder: '招标文件章节 / 页码 / 原文摘录' },
  { key: 'understanding', label: '我方理解', type: 'textarea', rows: 2 },
  { key: 'suggested', label: '建议询问内容', type: 'textarea', rows: 3, placeholder: '希望招标方澄清的具体问题' },
]

interface Inquiry extends UnknownRecord {
  id: Id
  question: string
  status: string
  source?: string | null
  understanding?: string | null
  suggested?: string | null
}

interface DashboardProject {
  name: string
  agency?: string | null
  owner?: string | null
}

interface Dashboard { project: DashboardProject; inquiries: Inquiry[] }

interface Letter { id: Id; title: string; body: string }

export default function InquiryCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [letter, setLetter] = useState<Letter | null>(null)
  const [editing, setEditing] = useState<Inquiry | 'new' | null>(null)

  if (!d) return <LoadingBlock />

  const genLetter = (iq: Inquiry) => {
    setLetter({
      id: iq.id,
      title: `关于「${d.project.name}」招标文件的询问函`,
      body: `致：${d.project.agency}

我方在编制投标文件过程中，对招标文件存在以下疑问，恳请贵方予以澄清：

【原文依据】${iq.source || '—'}
【疑问】${iq.question}
【我方理解】${iq.understanding || '—'}
【建议答复】${iq.suggested || '—'}

盼复。

${d.project.owner || '投标负责人'}
2026年9月`,
    })
  }

  const save = async (form: UnknownRecord) => {
    const payload = { ...form, project_id: id }
    if (editing === 'new') {
      await api.create('inquiry', payload)
      notify('疑问已新增')
    } else if (editing) {
      await api.update('inquiry', editing.id, payload)
      notify('疑问已更新')
    }
    setEditing(null)
    bump()
  }

  const del = async (iq: Inquiry) => {
    if (!confirmDelete(iq.question.slice(0, 20))) return
    await api.remove('inquiry', iq.id)
    notify('疑问已删除')
    bump()
  }

  const advance = async (iq: Inquiry) => {
    const next = NEXT_STATUS[iq.status]
    if (!next) return
    await api.update('inquiry', iq.id, { status: next })
    notify(`状态已更新为「${next}」`)
    bump()
  }

  const copyLetter = () => {
    if (!letter) return
    navigator.clipboard?.writeText(letter.body)
    notify('问询函正文已复制到剪贴板')
  }

  const pending = d.inquiries.filter((i) => i.status !== '已解决').length

  return (
    <>
      <PageTitle title="✉️ 问题 / 问询函中心" sub="梳理招标文件疑问，自动生成规范问询函并跟踪答复状态" />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span style={{ marginLeft: 'auto', fontSize: 13, color: 'var(--text-2)' }}>待处理 <b style={{ color: 'var(--red)' }}>{pending}</b> / 共 {d.inquiries.length} 条</span>
          <button className="btn" onClick={() => setEditing('new')}>＋ 新增疑问</button>
        </div>
      </div>

      <div className="grid-2">
        <Panel title="疑问清单">
          {d.inquiries.length === 0 && <EmptyRow>暂无疑问记录，点击右上角「＋ 新增疑问」添加</EmptyRow>}
          {d.inquiries.map((iq) => (
            <div className="risk-item" key={iq.id} style={{ alignItems: 'flex-start' }}>
              <div className="r-ic" style={{ background: iq.status === '已解决' ? 'var(--ic-green)' : iq.status === '待确认' ? 'var(--ic-amber)' : 'var(--ic-red)' }}>{iq.status === '已解决' ? '✅' : '❓'}</div>
              <div className="r-txt">
                <div className="r-t">{iq.question}</div>
                <div className="r-s">原文依据：{iq.source || '—'}</div>
                {iq.suggested && iq.suggested !== '—' && <div className="r-s">建议询问：{iq.suggested}</div>}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, alignItems: 'flex-end' }}>
                <Tag tone={statusTag[iq.status]}>{iq.status}</Tag>
                <div className="row-ops">
                  <span className="op" onClick={() => genLetter(iq)}>生成问询函</span>
                  {NEXT_STATUS[iq.status] && <span className="op" onClick={() => void advance(iq)}>→ {NEXT_STATUS[iq.status]}</span>}
                  <span className="op" onClick={() => setEditing(iq)}>编辑</span>
                  <span className="op danger" onClick={() => void del(iq)}>删除</span>
                </div>
              </div>
            </div>
          ))}
        </Panel>

        <Panel title="问询函预览">
          {letter ? (
            <div style={{ background: 'var(--panel-2)', border: '1px solid var(--border-2)', borderRadius: 10, padding: 16, fontSize: 13 }}>
              <div style={{ fontWeight: 700, textAlign: 'center', marginBottom: 12 }}>{letter.title}</div>
              <pre style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', lineHeight: 1.8, color: 'var(--text-2)' }}>{letter.body}</pre>
              <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
                <button className="btn" style={{ padding: '6px 12px', fontSize: 12 }} onClick={copyLetter}>复制正文</button>
                <button className="btn ghost" style={{ padding: '6px 12px', fontSize: 12 }} onClick={() => setLetter(null)}>关闭</button>
              </div>
            </div>
          ) : (
            <EmptyBlock>点击疑问清单中的「生成问询函」即可预览</EmptyBlock>
          )}
        </Panel>
      </div>

      {editing && (
        <FormModal
          title={editing === 'new' ? '新增疑问' : '编辑疑问'}
          fields={FIELDS}
          initial={editing === 'new' ? {} : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
          width={680}
        />
      )}
    </>
  )
}
