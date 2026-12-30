import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import { writeFailureMessage } from '../writeErrors'
import {
  PageTitle, Panel, useProjects, useDashboard, ProjectSelect,
  useReload, FormModal, Modal, notify, confirmDelete, StatGrid, LoadingBlock, EmptyRow,
  type FormField,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'

const CSV_TEMPLATE = '产品名称,类别,品牌,型号,厂家,数量,成本单价,投标单价,寻源状态\n核心交换机,网络设备,H3C,S6520-30C,新华三,2,12.5,16.8,已选型\n'

const FIELDS: FormField[] = [
  { key: 'name', label: '产品名称', required: true, half: true, placeholder: '如：核心交换机' },
  { key: 'category', label: '产品类别', half: true, default: '未分类' },
  { key: 'brand', label: '品牌', half: true },
  { key: 'model', label: '型号', half: true },
  { key: 'manufacturer', label: '生产厂家', half: true },
  { key: 'sourcing_status', label: '寻源状态', type: 'select', options: ['待寻源', '寻源中', '已选型'], half: true, default: '待寻源' },
  { key: 'quantity', label: '数量', type: 'number', half: true, default: 1 },
  { key: 'cost_price', label: '成本单价（万元）', type: 'number', half: true, default: 0 },
  { key: 'bid_price', label: '投标单价（万元）', type: 'number', half: true, default: 0 },
]

// extends UnknownRecord：需作为 FormModal initial 传入
interface Product extends UnknownRecord {
  id: Id
  name: string
  brand?: string | null
  model?: string | null
  manufacturer?: string | null
  quantity: number
  cost_price?: number | null
  bid_price?: number | null
  sourcing_status?: string
}

interface Dashboard { products: Product[] }

interface ImportResult { created?: number }
interface ExportResult { csv: string; filename: string }

export default function CostCenter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const id: Id | undefined = pid ?? undefined
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [editing, setEditing] = useState<Product | 'new' | null>(null)
  const [importing, setImporting] = useState(false)
  const [csv, setCsv] = useState(CSV_TEMPLATE)
  const [mode, setMode] = useState('append')

  if (!d) return <LoadingBlock />
  const totalCost = d.products.reduce((a, p) => a + (p.cost_price || 0) * (p.quantity || 1), 0)
  const totalBid = d.products.reduce((a, p) => a + (p.bid_price || 0) * (p.quantity || 1), 0)
  const margin = totalBid ? ((totalBid - totalCost) / totalBid) * 100 : 0

  const save = async (form: UnknownRecord) => {
    const payload = { ...form, project_id: id }
    try {
      if (editing === 'new') {
        await api.create('product', payload)
        notify('产品已新增，成本与毛利已重算')
      } else if (editing) {
        await api.update('product', editing.id, payload)
        notify('产品已更新，成本与毛利已重算')
      }
      setEditing(null)
      bump()
    } catch (e: unknown) {
      // V1.0-42：写失败必须可见（canonical 靶 409 指引至「作战项目」页），
      // 且保持弹窗打开以便修正后重试
      notify(writeFailureMessage(editing === 'new' ? '新增产品' : '更新产品', e), 'err')
    }
  }

  const del = async (p: Product) => {
    if (!confirmDelete(p.name)) return
    try {
      await api.remove('product', p.id)
      notify('产品已删除')
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('删除产品', e), 'err')
    }
  }

  const doImport = async () => {
    // d 已非空 ⇒ id 必然已解析（useDashboard 对未解析 id 返回 null）
    try {
      const r = (await api.importProducts(id as Id, csv, mode)) as unknown as ImportResult
      notify(`导入成功，新增 ${r.created} 条产品记录`)
      setImporting(false)
      bump()
    } catch (e: unknown) {
      // 保持导入弹窗打开，便于修正 CSV 后重试
      notify(writeFailureMessage('导入产品', e), 'err')
    }
  }

  const doExport = async () => {
    const r = (await api.exportProducts(id as Id)) as unknown as ExportResult
    const blob = new Blob(['\ufeff' + r.csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = r.filename
    a.click()
    URL.revokeObjectURL(url)
    notify('产品清单已导出')
  }

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="co-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
          <div className="co-need-project-hint">本页不会默认使用第一个项目。</div>
        </div>
      </Panel>
    )
  }

  return (
    <>
      <PageTitle title="🧾 成本与报价中心" sub="记录投标产品的品牌型号、厂家、成本单价，支持标准表格导入与编辑" />
      <div className="panel co-mb" >
        <div className="panel-b co-toolbar" >
          <span className="co-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="co-actions">
            <button className="btn ghost" onClick={() => void doExport()}>⬇ 导出清单</button>
            <button className="btn ghost" onClick={() => { setCsv(CSV_TEMPLATE); setImporting(true) }}>⬆ 导入标准表格</button>
            <button className="btn" onClick={() => setEditing('new')}>＋ 新增产品</button>
          </span>
        </div>
      </div>

      <StatGrid cols={4}>
        <div className="kpi"><span className="k-label">产品数量</span><div className="k-value">{d.products.length}</div></div>
        <div className="kpi"><span className="k-label">预计成本</span><div className="k-value">¥{totalCost.toFixed(1)}万</div></div>
        <div className="kpi primary"><span className="k-label">当前报价</span><div className="k-value">¥{totalBid.toFixed(1)}万</div></div>
        <div className="kpi up"><span className="k-label">毛利 / 毛利率</span><div className="k-value">¥{(totalBid - totalCost).toFixed(1)}万 · {margin.toFixed(1)}%</div></div>
      </StatGrid>

      <Panel title="最终投标产品清单" extra={<span className="co-hint">系统按此表自动汇总成本与毛利</span>}>
        <div className="co-scroll">
          <table>
            <thead><tr><th>产品名称</th><th>品牌</th><th>型号</th><th>厂家</th><th>数量</th><th>成本单价(万)</th><th>成本金额(万)</th><th>投标单价(万)</th><th>投标金额(万)</th><th className="co-right">操作</th></tr></thead>
            <tbody>
              {d.products.map((p) => (
                <tr key={p.id}>
                  <td className="co-strong">{p.name}</td>
                  <td>{p.brand || '—'}</td>
                  <td>{p.model || '—'}</td>
                  <td>{p.manufacturer || '—'}</td>
                  <td>{p.quantity}</td>
                  <td>{p.cost_price || '—'}</td>
                  <td>{p.cost_price ? (p.cost_price * p.quantity).toFixed(1) : '—'}</td>
                  <td>{p.bid_price || '—'}</td>
                  <td>{p.bid_price ? (p.bid_price * p.quantity).toFixed(1) : '—'}</td>
                  <td>
                    <div className="row-ops">
                      <span className="op" onClick={() => setEditing(p)}>编辑</span>
                      <span className="op danger" onClick={() => void del(p)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
              {d.products.length === 0 && (
                <EmptyRow cols={10}>暂无产品记录，可点击「＋ 新增产品」或「导入标准表格」</EmptyRow>
              )}
            </tbody>
            {d.products.length > 0 && (
              <tfoot>
                <tr>
                  <td colSpan={6} className="co-right-strong">合计</td>
                  <td className="co-bolder">¥{totalCost.toFixed(1)}万</td>
                  <td colSpan={2} className="co-bolder-primary">¥{totalBid.toFixed(1)}万</td>
                  <td></td>
                </tr>
              </tfoot>
            )}
          </table>
        </div>
      </Panel>

      {editing && (
        <FormModal
          title={editing === 'new' ? '新增产品' : `编辑产品 · ${editing.name}`}
          fields={FIELDS}
          initial={editing === 'new' ? {} : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
        />
      )}

      {importing && (
        <Modal
          title="导入产品清单（标准表格）"
          onClose={() => setImporting(false)}
          width={720}
          footer={
            <>
              <span className="co-note-right">支持 CSV 文本粘贴，表头需包含：产品名称 / 品牌 / 型号 / 厂家 / 数量 / 成本单价 / 投标单价</span>
              <button className="btn ghost" onClick={() => setImporting(false)}>取消</button>
              <button className="btn" onClick={() => void doImport()}>开始导入</button>
            </>
          }
        >
          <div className="co-row">
            <span className="co-row-label">导入方式：</span>
            {([['append', '追加到现有清单'], ['replace', '清空后覆盖']] as [string, string][]).map(([v, label]) => (
              <label key={v} className="co-check">
                <input type="radio" checked={mode === v} onChange={() => setMode(v)} className="co-wauto" />{label}
              </label>
            ))}
            <button className="op co-ml-auto"  onClick={() => setCsv(CSV_TEMPLATE)}>重置为模板</button>
          </div>
          <textarea
            value={csv}
            onChange={(e) => setCsv(e.target.value)}
            rows={12}
            className="co-editor"
          />
        </Modal>
      )}
    </>
  )
}
