import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import { writeFailureMessage } from '../writeErrors'
import {
  PageTitle, Panel, Tag, Bar, useProjects, useProjectParam, useDashboard, ProjectSelect,
  useReload, FormModal, notify, confirmDelete, toneOf, LoadingBlock, EmptyRow, type FormField,
} from '../components'

const sourcingTag: Record<string, string> = { '已选型': 'green', '寻源中': 'amber', '待寻源': 'gray' }
const SOURCING_FLOW = ['待寻源', '寻源中', '已选型']

const SPEC_FIELDS: FormField[] = [
  { key: 'spec_type', label: '指标类型', type: 'select', options: ['技术', '功能', '性能'], half: true, default: '技术' },
  { key: 'spec_name', label: '指标名称', half: true, required: true, placeholder: '如：交换容量' },
  { key: 'requirement_value', label: '招标要求', half: true },
  { key: 'our_value', label: '我方产品参数', half: true },
  { key: 'match_status', label: '核对结论', type: 'select', options: ['满足', '优于', '需确认', '偏差', '不满足', '暂无'], default: '满足' },
]

// extends UnknownRecord：需作为 FormModal initial / api payload 传入
interface Spec extends UnknownRecord {
  id: Id
  spec_type: string
  spec_name: string
  requirement_value?: string | null
  our_value?: string | null
  match_status: string
}

interface Product extends UnknownRecord {
  id: Id
  name: string
  brand?: string | null
  model?: string | null
  manufacturer?: string | null
  compared_count: number
  sourcing_status: string
  specs?: Spec[]
}

interface Dashboard { products: Product[] }

interface Editing { product: Product; spec?: Spec }

export default function SourcingCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [editing, setEditing] = useState<Editing | null>(null)   // { product, spec? }  spec 为空表示新增

  if (!d) return <LoadingBlock />

  const saveSpec = async (form: UnknownRecord) => {
    if (!editing) return
    try {
      if (editing.spec) {
        await api.update('spec', editing.spec.id, form)
        notify('指标核对已更新')
      } else {
        await api.create('spec', { ...form, product_id: editing.product.id })
        notify('指标已新增')
      }
      setEditing(null)
      bump()
    } catch (e: unknown) {
      // V1.0-42：写失败必须可见（canonical 靶 409 指引至「作战项目」页），
      // 且保持弹窗打开以便修正后重试
      notify(writeFailureMessage(editing.spec ? '更新指标' : '新增指标', e), 'err')
    }
  }

  const delSpec = async (s: Spec) => {
    if (!confirmDelete(s.spec_name)) return
    try {
      await api.remove('spec', s.id)
      notify('指标已删除')
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('删除指标', e), 'err')
    }
  }

  const cycleSourcing = async (p: Product) => {
    const next = SOURCING_FLOW[(SOURCING_FLOW.indexOf(p.sourcing_status) + 1) % SOURCING_FLOW.length]
    try {
      await api.update('product', p.id, { sourcing_status: next })
      notify(`「${p.name}」寻源状态 → ${next}`)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage(`切换「${p.name}」寻源状态`, e), 'err')
    }
  }

  return (
    <>
      <PageTitle title="🔍 产品寻源中心" sub="每个产品对比多家品牌，逐项核对技术/功能/性能指标，记录问题" />
      <div className="panel so-mb" >
        <div className="panel-b so-toolbar" >
          <span className="so-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="so-meta-right">
            已寻源 {d.products.filter((p) => p.sourcing_status !== '待寻源').length} / {d.products.length}
          </span>
        </div>
      </div>

      {d.products.length === 0 && <div className="panel"><EmptyRow>该项目暂无产品，请先在「成本与报价中心」新增或导入产品</EmptyRow></div>}

      <div className="grid-2">
        {d.products.map((p) => {
          const specs = p.specs || []
          const done = specs.filter((s) => ['满足', '优于'].includes(s.match_status)).length
          const bad = specs.filter((s) => ['偏差', '不满足'].includes(s.match_status)).length
          return (
            <Panel
              key={p.id}
              title={p.name}
              extra={
                <span
                  className={`tag click ${sourcingTag[p.sourcing_status] || 'gray'}`}
                  title="点击切换寻源状态"
                  onClick={() => void cycleSourcing(p)}
                >{p.sourcing_status} ⇄</span>
              }
            >
              <div className="so-hint-mb">
                {p.brand || '—'} {p.model || ''} · {p.manufacturer || '—'} · 已对比 {p.compared_count} 家品牌
              </div>
              <div className="progress-line so-progress-mb" >
                <Bar value={specs.length ? (done / specs.length) * 100 : 0} tone={bad ? 'amber' : done === specs.length && specs.length ? 'green' : ''} />
                <span className="pct">{specs.length ? Math.round((done / specs.length) * 100) : 0}%</span>
              </div>
              <div className="so-row-between">
                <span className="so-sub">
                  {specs.length ? `${specs.length} 项指标 · 满足/优于 ${done} · 偏差 ${bad}` : '暂无指标核对记录'}
                </span>
                <button className="op" onClick={() => setEditing({ product: p })}>＋ 新增指标</button>
              </div>
              {specs.length > 0 && (
                <table className="so-sm">
                  <thead><tr><th>类型</th><th>指标</th><th>招标要求</th><th>我方参数</th><th>核对</th><th></th></tr></thead>
                  <tbody>
                    {specs.map((s) => (
                      <tr key={s.id}>
                        <td>{s.spec_type}</td>
                        <td className="so-strong">{s.spec_name}</td>
                        <td className="so-muted">{s.requirement_value}</td>
                        <td className="so-muted">{s.our_value}</td>
                        <td><Tag tone={toneOf.match(s.match_status)}>{s.match_status}</Tag></td>
                        <td>
                          <div className="row-ops">
                            <span className="op" onClick={() => setEditing({ product: p, spec: s })}>编辑</span>
                            <span className="op danger" onClick={() => void delSpec(s)}>删</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          )
        })}
      </div>

      {editing && (
        <FormModal
          title={editing.spec ? `编辑指标 · ${editing.spec.spec_name}` : `新增指标 · ${editing.product.name}`}
          fields={SPEC_FIELDS}
          initial={editing.spec || {}}
          onSubmit={saveSpec}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
