import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock, type FormField,
} from '../components'
import { api, type UnknownRecord } from '../api'

const TENANT = 1

const TENDER_FIELDS: FormField[] = [
  { key: 'title', label: '招标项目名称', required: true, placeholder: '如：XX 信息化平台建设项目' },
  { key: 'code', label: '招标编号', placeholder: '如：ZB-2026-001' },
  { key: 'tenderer', label: '招标人（采购单位）', placeholder: '采购单位名称' },
  { key: 'agency', label: '代理机构', placeholder: '招标代理机构' },
  { key: 'budget', label: '预算金额（万元）', type: 'number' },
  { key: 'bid_deadline', label: '投标截止时间', placeholder: 'YYYY-MM-DD HH:mm' },
  { key: 'open_time', label: '开标时间', placeholder: 'YYYY-MM-DD HH:mm' },
]

const STATUS_TONE: Record<string, string> = { draft: 'gray', active: 'blue', closed: 'red' }
const STATUS_LABEL: Record<string, string> = { draft: '草稿', active: '进行中', closed: '已截止' }

interface TenderRow {
  id: number
  title: string
  code?: string
  tenderer?: string
  agency?: string
  budget?: string | number | null
  bid_deadline?: string
  status: string
}

interface TenderSection {
  id: number
  order_index?: number | string
  title?: string
  content?: string
}

interface TenderRequirement {
  id: number
  name?: string
  category?: string
  requirement_type?: string
  content?: string
}

interface TenderDocument {
  id: number
  title?: string
  file_type?: string
}

interface TenderDetail {
  tender: TenderRow
  sections: TenderSection[]
  requirements: TenderRequirement[]
  documents: TenderDocument[]
}

export default function TenderCenter() {
  const [tenders, setTenders] = useState<TenderRow[] | null>(null)
  const [projects, setProjects] = useState<UnknownRecord[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [detail, setDetail] = useState<TenderDetail | null>(null)
  const [detailId, setDetailId] = useState<number | null>(null)
  const [sectionForm, setSectionForm] = useState(false)
  const [reqForm, setReqForm] = useState(false)
  const [docForm, setDocForm] = useState(false)
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listTenders(TENANT), api.listBidProjects(TENANT)])
      .then(([ts, ps]) => {
        setTenders(ts as unknown as TenderRow[])
        setProjects(ps)
      })
      .catch((e) => { notify((e as Error).message, 'err'); setTenders([]) })
  }, [reloadKey])

  const loadDetail = useCallback(async (t: TenderRow) => {
    if (detailId === t.id) { setDetailId(null); setDetail(null); return }
    try {
      const [sections, requirements, documents] = await Promise.all([
        api.listTenderSections(t.id, TENANT),
        api.listTenderRequirements(t.id, TENANT),
        api.listTenderDocuments(t.id, TENANT),
      ])
      setDetailId(t.id)
      setDetail({
        tender: t,
        sections: sections as unknown as TenderSection[],
        requirements: requirements as unknown as TenderRequirement[],
        documents: documents as unknown as TenderDocument[],
      })
    } catch (e) { notify((e as Error).message, 'err') }
  }, [detailId])

  if (!tenders) return <LoadingBlock />

  const createTender = async (form: UnknownRecord) => {
    const payload: UnknownRecord = { ...form, budget: (form.budget as string) === '' ? null : form.budget }
    await api.createTender(TENANT, payload)
    setShowAdd(false)
    notify('招标已创建')
    reload()
  }

  const addSection = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderSection(detailId, { title: form.title as string, order_index: Number(form.order_index) || 0, content: form.content as string })
    notify('章节已新增'); refreshDetail()
  }
  const addRequirement = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderRequirement(detailId, { name: form.name as string, category: form.category as string, requirement_type: form.requirement_type as string, content: form.content as string })
    notify('要求已新增'); refreshDetail()
  }
  const addDocument = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderDocument(detailId, { title: form.title as string, file_type: form.file_type as string, content: form.content as string })
    notify('文档已登记'); refreshDetail()
  }
  const refreshDetail = async () => {
    if (detailId == null) return
    const [sections, requirements, documents] = await Promise.all([
      api.listTenderSections(detailId, TENANT),
      api.listTenderRequirements(detailId, TENANT),
      api.listTenderDocuments(detailId, TENANT),
    ])
    const t = tenders.find((x) => x.id === detailId)
    if (!t) return
    setDetail({
      tender: t,
      sections: sections as unknown as TenderSection[],
      requirements: requirements as unknown as TenderRequirement[],
      documents: documents as unknown as TenderDocument[],
    })
  }

  const activeCount = tenders.filter((t) => t.status === 'active' || t.status === 'draft').length

  return (
    <>
      <PageTitle
        title="📄 招标作战中心"
        sub="招标项目建档：章节 / 资格与技术要求 / 招标文档，租户隔离；为评分拆解与方案编制提供输入"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建招标</AddButton>}
      />

      <StatGrid cols={4}>
        <StatCard label="招标项目" value={tenders.length} icon="📄" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中/草稿" value={activeCount} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="作战项目" value={projects.length} icon="📁" bg="var(--ic-green)" tone="down" />
        <StatCard label="总预算（万）" value={tenders.reduce((s, t) => s + (Number(t.budget) || 0), 0)} icon="💰" bg="var(--ic-amber)" tone="warn" />
      </StatGrid>

      <Panel title="招标项目列表">
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr><th>招标名称</th><th>编号</th><th>招标人</th><th>代理机构</th><th>预算(万)</th><th>截止时间</th><th>状态</th><th>详情</th></tr>
            </thead>
            <tbody>
              {tenders.length === 0 && (
                <tr><td colSpan={8} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>
                  暂无招标项目，点击右上角「新建招标」开始
                </td></tr>
              )}
              {tenders.map((t) => (
                <tr key={t.id}>
                  <td style={{ fontWeight: 600 }}>{t.title}</td>
                  <td>{t.code || '—'}</td>
                  <td>{t.tenderer || '—'}</td>
                  <td>{t.agency || '—'}</td>
                  <td>{t.budget ?? '—'}</td>
                  <td style={{ color: 'var(--text-2)' }}>{t.bid_deadline || '—'}</td>
                  <td><Tag tone={STATUS_TONE[t.status] || 'gray'}>{STATUS_LABEL[t.status] || t.status}</Tag></td>
                  <td>
                    <button className="btn ghost" style={{ padding: '3px 12px' }}
                      onClick={() => loadDetail(t)}>
                      {detailId === t.id ? '收起' : '查看'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {detail && (
        <>
          <Panel
            title={`章节结构（${detail.sections.length}）`}
            extra={<AddButton onClick={() => setSectionForm(true)}>＋ 章节</AddButton>}
          >
            {detail.sections.length === 0 && <EmptyBlock>暂无章节</EmptyBlock>}
            {detail.sections.map((s) => (
              <div key={s.id} style={{ padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                <strong>{s.order_index ? `${s.order_index}. ` : ''}{s.title}</strong>
                {s.content && <div style={{ color: 'var(--text-2)', fontSize: 13, marginTop: 4 }}>{s.content}</div>}
              </div>
            ))}
            {sectionForm && (
              <FormModal title="新增招标章节" width={560}
                fields={[
                  { key: 'title', label: '章节标题', required: true },
                  { key: 'order_index', label: '章节序号', type: 'number' },
                  { key: 'content', label: '内容摘要', type: 'textarea' },
                ]}
                onClose={() => setSectionForm(false)} onSubmit={addSection} />
            )}
          </Panel>

          <Panel
            title={`招标要求（${detail.requirements.length}）`}
            extra={<AddButton onClick={() => setReqForm(true)}>＋ 要求</AddButton>}
          >
            {detail.requirements.length === 0 && <EmptyBlock>暂无要求</EmptyBlock>}
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>要求名称</th><th>类别</th><th>类型</th><th>内容</th></tr></thead>
                <tbody>
                  {detail.requirements.map((r) => (
                    <tr key={r.id}>
                      <td style={{ fontWeight: 600 }}>{r.name}</td>
                      <td><Tag tone="blue">{r.category}</Tag></td>
                      <td><Tag tone={r.requirement_type === 'must' ? 'red' : 'amber'}>{r.requirement_type === 'must' ? '强制' : '加分'}</Tag></td>
                      <td style={{ color: 'var(--text-2)', maxWidth: 360 }}>{r.content || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {reqForm && (
              <FormModal title="新增招标要求" width={560}
                fields={[
                  { key: 'name', label: '要求名称', required: true },
                  { key: 'category', label: '类别', type: 'select', options: ['technical', 'business', 'qualification', 'price'], default: 'technical' },
                  { key: 'requirement_type', label: '要求类型', type: 'select', options: ['must', 'bonus'], default: 'must' },
                  { key: 'content', label: '要求内容', type: 'textarea' },
                ]}
                onClose={() => setReqForm(false)} onSubmit={addRequirement} />
            )}
          </Panel>

          <Panel
            title={`招标文档（${detail.documents.length}）`}
            extra={<AddButton onClick={() => setDocForm(true)}>＋ 文档</AddButton>}
          >
            {detail.documents.length === 0 && <EmptyBlock>暂无文档</EmptyBlock>}
            {detail.documents.map((d) => (
              <div key={d.id} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
                <strong>📎 {d.title}</strong> <Tag tone="gray">{d.file_type}</Tag>
              </div>
            ))}
            {docForm && (
              <FormModal title="登记招标文档" width={560}
                fields={[
                  { key: 'title', label: '文档标题', required: true },
                  { key: 'file_type', label: '文件类型', type: 'select', options: ['pdf', 'docx', 'doc', 'xlsx', 'other'], default: 'pdf' },
                  { key: 'content', label: '备注 / 摘要', type: 'textarea' },
                ]}
                onClose={() => setDocForm(false)} onSubmit={addDocument} />
            )}
          </Panel>
        </>
      )}

      {showAdd && (
        <FormModal title="新建招标项目" fields={TENDER_FIELDS}
          onClose={() => setShowAdd(false)} onSubmit={createTender} submitText="创建招标" />
      )}
    </>
  )
}
