import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, defaultTenant, type Id, type ParseBasicInfoResult, type UnknownRecord } from '../api'
import {
  PageTitle, StatCard, Tag, Bar, useProjects, useReload, FormModal, notify, confirmDelete,
  StatGrid, EmptyRow, type FormField,
} from '../components'

// canonical 写收敛（V1.0-42）：本页（REPLACED legacy 页）经 canonical 端点读写
// BizProject； TENANT 与产品单一真相（tenantStore）同源。
const TENANT = defaultTenant()

// 智能识别弹窗的字段标签（解析器输出全集，与表单字段解耦：表单只保留 canonical 字段）。
const PARSE_FIELD_LABELS: Record<string, string> = {
  name: '项目名称', project_code: '项目编号', tenderer: '招标单位', agency: '代理机构',
  owner: '负责人', budget: '预算（万元）', bid_ceiling: '拦标价（万元）',
  deadline: '投标截止时间', open_time: '开标时间', risk_level: '风险等级',
  stage: '当前阶段', scale: '建设规模',
}

// canonical BizProject 字段集（V1.0-42）：legacy 专属字段（风险等级/阶段/完成度/
// 招标单位/预算/截止等）在 canonical 无对应概念——招标类元数据请维护在招标域
// （Tender），完整项目管理请前往 canonical「作战项目」页。
const FIELDS: FormField[] = [
  { key: 'name', label: '项目名称', required: true, placeholder: '如：某市智慧城市政务云平台建设项目' },
  { key: 'project_code', label: '项目编号', half: true },
  { key: 'description', label: '建设内容概况', type: 'textarea', rows: 3, placeholder: '简述本次建设内容，用于跨项目检索与 AI 方案生成' },
]

// useProjects 的契约只声明 id/name，本页需读更多字段 → 显式视图模型（extends UnknownRecord 便于作 FormModal initial）
interface ProjectRow extends UnknownRecord {
  id: Id
  name: string
  tenderer: string
  agency?: string | null
  owner: string
  stage: string
  status: string
  deadline?: string | null
  completion: number
  risk_level: string
}

interface DocRow {
  id: Id
  title: string
  status?: string
}

interface TenderRow {
  id: Id
  title: string
}

export default function ProjectCenter() {
  const [rk, bump] = useReload()
  const projects = useProjects(rk) as unknown as ProjectRow[]
  const navigate = useNavigate()
  const [status, setStatus] = useState('全部')
  const [q, setQ] = useState('')
  const [editing, setEditing] = useState<ProjectRow | 'new' | null>(null)   // null | 'new' | project对象
  // 智能识别：粘贴文本 → 解析 → 回填表单
  const [smartOpen, setSmartOpen] = useState(false)
  const [smartText, setSmartText] = useState('')
  const [smartResult, setSmartResult] = useState<ParseBasicInfoResult | null>(null)
  const [smartFilled, setSmartFilled] = useState<UnknownRecord | null>(null)
  const [docTenderId, setDocTenderId] = useState<string>('')
  const [docList, setDocList] = useState<DocRow[]>([])
  const [tenders, setTenders] = useState<TenderRow[]>([])

  const filtered = projects.filter((p) =>
    (status === '全部' || p.status === status) &&
    (p.name + p.tenderer + p.owner + p.stage).includes(q))

  const counts: Record<string, number> = {
    全部: projects.length,
    进行中: projects.filter((p) => p.status === '进行中').length,
    中标: projects.filter((p) => p.status === '中标').length,
    未中标: projects.filter((p) => p.status === '未中标').length,
  }

  const loadTenders = async () => {
    try {
      const r = await api.listTenders()
      setTenders(Array.isArray(r) ? (r as unknown as TenderRow[]) : [])
    } catch { setTenders([]) }
  }

  const loadDocs = async (tenderId: Id) => {
    try {
      const r = await api.listTenderDocuments(tenderId)
      setDocList(Array.isArray(r) ? (r as unknown as DocRow[]) : [])
    } catch (e) {
      notify(`文档列表加载失败：${e instanceof Error ? e.message : String(e)}`)
      setDocList([])
    }
  }

  const runParseFromDocument = async (documentId: Id) => {
    try {
      const r: ParseBasicInfoResult = await api.parseFromDocument(
        documentId, docTenderId === '' ? undefined : Number(docTenderId))
      setSmartResult(r)
      if (r.ok) {
        setSmartFilled(r.fields)
        notify(`已从文档解析出 ${Object.keys(r.fields).length} 个字段，请核对`)
      } else {
        notify(r.message || '该文档未能解析出字段')
      }
    } catch (e) {
      notify(`解析失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const runSmartParse = async () => {
    if (!smartText.trim()) { notify('请先粘贴招标信息文本'); return }
    try {
      const r: ParseBasicInfoResult = await api.parseProjectBasicInfo(smartText)
      setSmartResult(r)
      if (r.ok) {
        setSmartFilled(r.fields)
        notify(`已识别 ${Object.keys(r.fields).length} 个字段，请核对后创建`)
      } else {
        notify(r.message || '未能识别出字段，请手工填写')
      }
    } catch (e) {
      notify(`解析失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const applySmartFields = () => {
    if (!smartFilled) return
    // canonical 字段集映射：解析出的招标类元数据（招标单位/代理/预算/截止等）
    // 属于 Tender 域，本表单只带入 canonical 项目字段（名称/编号）；
    // 完整识别结果（含原文依据）已在上方表格展示。
    const f = smartFilled as UnknownRecord
    setEditing('new')
    setSmartOpen(false)
    setSmartResult(null)
    setSmartText('')
    setSmartFilled({
      name: (f.name as string) || '',
      project_code: (f.project_code as string) || '',
    })
    notify('已带入识别结果（名称/编号），请核对后保存')
  }

  const save = async (form: UnknownRecord) => {
    // canonical 写收敛（V1.0-42）：项目唯一权威 = BizProject。legacy 专属字段
    // （风险等级/阶段/完成度/招标单位/预算/截止等）在 canonical 无对应概念，
    // 表单已裁剪；招标类元数据请在「招标作战中心」维护。
    const payload = {
      name: form.name as string,
      code: (form.project_code as string) || '',
      description: (form.description as string) || '',
    }
    if (editing === 'new') {
      await api.createBidProject(TENANT, payload)
      notify('项目已创建')
    } else if (editing) {
      await api.updateBidProject(TENANT, editing.id, payload)
      notify('项目已更新')
    }
    setEditing(null)
    bump()
  }

  const del = async (p: ProjectRow) => {
    if (!confirmDelete(p.name)) return
    await api.deleteBidProject(TENANT, p.id)
    notify('项目已删除')
    bump()
  }

  return (
    <>
      <PageTitle
        title="📁 项目作战中心"
        sub="管理全部投标项目（canonical 项目权威读视图）"
        extra={<><button className="btn ghost" onClick={() => setSmartOpen(true)}>智能识别新建</button><button className="btn" onClick={() => setEditing('new')}>＋ 新建项目</button></>}
      />
      <div className="pc-note">
        项目主数据已收敛至 canonical（BizProject）：招标单位 / 代理机构 / 预算 / 拦标价 /
        截止时间等元数据请在「招标作战中心」维护；阶段 / 完成度 / 风险等级等 legacy 字段
        已随收敛停用（不展示、不伪造）。完整项目管理请前往「作战项目」。
      </div>
      <StatGrid cols={4}>
        <StatCard label="全部项目" value={counts.全部} icon="📁" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中" value={counts.进行中} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="已中标" value={counts.中标} icon="🏆" bg="var(--ic-red)" tone="up" />
        <StatCard label="未中标" value={counts.未中标} icon="📉" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      <div className="panel">
        <div className="panel-h">
          <div className="pj-row-gap8">
            {['全部', '进行中', '中标', '未中标'].map((s) => (
              <button key={s} className={`nav-item ${status === s ? 'active' : ''} pj-tab`}  onClick={() => setStatus(s)}>{s} ({counts[s]})</button>
            ))}
          </div>
          <div className="more pj-more-row" >
            <input placeholder="搜索项目 / 招标单位 / 负责人" value={q} onChange={(e) => setQ(e.target.value)}
              className="pj-search-input" />
          </div>
        </div>
        <div className="pj-scroll">
          <table>
            <thead><tr><th>项目名称</th><th>招标单位</th><th>代理机构</th><th>截止</th><th>阶段</th><th>完成度</th><th>风险</th><th>状态</th><th className="pj-right">操作</th></tr></thead>
            <tbody>
              {filtered.map((p) => (
                <tr className="hover-row" key={p.id}>
                  <td><span className="proj-name" onClick={() => navigate(`/project/${p.id}`)}>{p.name}</span></td>
                  <td>{p.tenderer || '—'}</td>
                  <td>{p.agency || '—'}</td>
                  <td>{(p.deadline || '').slice(0, 10) || '—'}</td>
                  <td>{p.stage ? <Tag tone="gray">{p.stage}</Tag> : '—'}</td>
                  <td className="pj-minw-100"><div className="progress-line"><Bar value={p.completion ?? 0} /><span className="pct">{p.completion ?? 0}%</span></div></td>
                  <td>{p.risk_level ? <Tag tone="gray">{p.risk_level}</Tag> : '—'}</td>
                  <td><Tag tone={p.status === '已暂停' ? 'gray' : 'blue'}>{p.status}</Tag></td>
                  <td>
                    <div className="row-ops">
                      <span className="op" onClick={() => setEditing(p)}>编辑</span>
                      <span className="op danger" onClick={() => void del(p)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <EmptyRow cols={9}>{projects.length ? '没有符合条件的项目' : '还没有项目，点击右上角「＋ 新建项目」开始'}</EmptyRow>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 智能识别：粘贴招标文本 → 解析 → 回填 */}
      {smartOpen && (
        <div className="pc-modal-mask"
          onClick={() => { setSmartOpen(false); setSmartText(''); setSmartResult(null); setSmartFilled(null) }}>
          <div className="panel pc-modal"
            onClick={(e) => e.stopPropagation()}>
            <div className="panel-h"><span className="t">智能识别 · 项目基础信息</span></div>
            <div className="panel-b">
              <div className="pc-sub pc-mb8">
                把招标公告/文件里的零散信息整段粘贴进来，平台自动识别项目名称、编号、
                开标时间、招标单位、代理单位、拦标价等字段。<b>只识别文本中真实出现的内容</b>，
                识别不到的会如实列出，请手工补充。
              </div>
              <textarea className="inp pc-ta" rows={8}
                placeholder={'例如：\n项目名称：某市智慧城市政务云平台建设项目\n项目编号：ZB-2026-0731\n招标人：某市大数据管理局\n代理机构：某招标有限责任公司\n开标时间：2026年8月15日 09:30\n拦标价：1280万元'}
                value={smartText}
                onChange={(e) => setSmartText(e.target.value)} />
              <div className="pc-row pc-mt8">
                <button className="btn primary" onClick={runSmartParse}>开始识别</button>
                <button className="btn ghost" onClick={() => { setSmartOpen(false); setSmartText(''); setSmartResult(null); setSmartFilled(null) }}>取消</button>
              </div>

              <div className="pc-sub pc-mt12">
                或者：直接从平台已上传的<b>招标文件原文</b>解析（无需手工复制粘贴，
                可处理乱序、跨行、带编号的整份文档）。
              </div>
              <div className="pc-row pc-mt8">
                <select className="inp" value={docTenderId}
                  onChange={(e) => { setDocTenderId(e.target.value); loadDocs(Number(e.target.value)) }}
                  onFocus={() => { if (tenders.length === 0) loadTenders() }}>
                  <option value="">选择招标…</option>
                  {tenders.map((t) => (
                    <option key={String(t.id)} value={String(t.id)}>{String(t.title)}</option>
                  ))}
                </select>
              </div>
              {docList.length > 0 && (
                <table className="w-full text-sm pc-mt8">
                  <thead><tr className="text-left text-gray-500 border-b">
                    <th className="py-1">文档</th><th>状态</th><th />
                  </tr></thead>
                  <tbody>
                    {docList.map((d) => (
                      <tr key={String(d.id)} className="border-b">
                        <td className="py-1">{String(d.title)}</td>
                        <td className="text-gray-500">{String(d.status || '—')}</td>
                        <td><button className="btn ghost"
                          onClick={() => runParseFromDocument(d.id)}>解析此文档</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {docTenderId !== '' && docList.length === 0 && (
                <div className="pc-sub2 pc-mt8">该招标下暂无已上传文档</div>
              )}

              {smartResult && smartResult.ok && (
                <div className="pc-mt12">
                  <div className="pc-sub pc-mb8">{smartResult.message}</div>
                  <table className="w-full text-sm">
                    <thead><tr className="text-left text-gray-500 border-b">
                      <th className="py-1">字段</th><th>识别结果</th><th>原文依据</th>
                    </tr></thead>
                    <tbody>
                      {Object.entries(smartResult.fields).map(([k, v]) => (
                        <tr key={k} className="border-b align-top">
                          <td className="py-1 font-medium">{PARSE_FIELD_LABELS[k] || k}</td>
                          <td>{String(v)}</td>
                          <td className="text-gray-500 text-xs">{smartResult.evidence[k] || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {smartResult.missing.length > 0 && (
                    <div className="pc-sub2 pc-mt8">未识别：{smartResult.missing.join('、')}（请手工填写）</div>
                  )}
                  <div className="pc-row pc-mt8">
                    <button className="btn primary" onClick={applySmartFields}>带入新建表单</button>
                  </div>
                </div>
              )}
              {smartResult && !smartResult.ok && (
                <div className="pc-sub2 pc-mt12">{smartResult.message || '未能识别'}</div>
              )}
            </div>
          </div>
        </div>
      )}

      {editing && (
        <FormModal
          title={editing === 'new' ? '新建投标项目' : `编辑项目 · ${editing.name}`}
          fields={FIELDS}
          initial={editing === 'new' ? (smartFilled || {}) : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
          submitText={editing === 'new' ? '创建项目' : '保存修改'}
        />
      )}
    </>
  )
}
