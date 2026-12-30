import { useCallback, useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, notify, LoadingBlock, EmptyRow,
  useProjects, ProjectSelect,
} from '../components'
import { api, defaultTenant } from '../api'
import { useCurrentProject } from '../hooks/useProjectScope'

const TENANT = defaultTenant()

interface Pkg {
  id: number; project_id: number; title: string; version_no: number; status: string
  confirmed_by?: string | null; confirmed_at?: string | null; export_digest?: string | null
}
interface PkgItem {
  id: number; section_key: string; section_label: string; source_type: string
  source_label?: string | null; included: boolean; content_digest?: string | null
}

export default function DeliveryCenter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const projectId = pid ?? undefined
  const [packages, setPackages] = useState<Pkg[] | null>(null)
  const [current, setCurrent] = useState<{ pkg: Pkg; items: PkgItem[] } | null>(null)
  const [busy, setBusy] = useState(false)
  // 成果项：后端按 section upsert（一个章节一条），此前页面没有入口 →
  // 成果包永远为空 → 冻结恒 409 → 导出永远不可用。
  const [itemForm, setItemForm] = useState({ section_key: 'basic', manual_text: '' })

  const reload = useCallback(async () => {
    if (!projectId) return
    try {
      const res = (await api.deliveryPackages(String(projectId))) as unknown as { packages: Pkg[] }
      setPackages(res.packages || [])
    } catch (e) {
      setPackages([])
      notify(e instanceof Error ? e.message : '读取成果包失败', 'err')
    }
  }, [projectId])

  useEffect(() => { void reload() }, [reload])

  const open = async (id: number) => {
    try {
      const res = (await api.deliveryPackage(String(id))) as unknown as Pkg & { items: PkgItem[] }
      setCurrent({ pkg: res, items: res.items || [] })
    } catch (e) {
      notify(e instanceof Error ? e.message : '读取详情失败', 'err')
    }
  }

  const create = async () => {
    if (!projectId) return
    const title = window.prompt('成果包标题', `投标成果包-${new Date().toISOString().slice(0, 10)}`)
    if (!title) return
    setBusy(true)
    try {
      const res = (await api.createDeliveryPackage({ project_id: projectId, title })) as unknown as Pkg
      notify('成果包已创建')
      await reload()
      await open(res.id)
    } catch (e) {
      notify(e instanceof Error ? e.message : '创建失败', 'err')
    } finally { setBusy(false) }
  }

  const freeze = async () => {
    if (!current) return
    const ok = window.confirm('冻结后内容不可修改，变更需派生新版本。继续？')
    if (!ok) return
    setBusy(true)
    try {
      await api.freezeDeliveryPackage(current.pkg.id)
      notify('成果包已冻结')
      await open(current.pkg.id)
      await reload()
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      notify(/409/.test(msg) ? '存在未确认/未锁定的成果，无法冻结' : (msg || '冻结失败'), 'err')
    } finally { setBusy(false) }
  }

  const addItem = async () => {
    if (!current) return
    if (!itemForm.manual_text.trim()) { notify('请填写成果内容', 'err'); return }
    setBusy(true)
    try {
      await api.upsertDeliveryItem(current.pkg.id, {
        section_key: itemForm.section_key,
        source_type: 'manual',
        manual_text: itemForm.manual_text,
      })
      notify('成果项已保存')
      setItemForm({ ...itemForm, manual_text: '' })
      await open(current.pkg.id)
      await reload()
    } catch (e) {
      notify(e instanceof Error ? e.message : '保存成果项失败', 'err')
    } finally { setBusy(false) }
  }

  const download = async () => {
    if (!current) return
    setBusy(true)
    try {
      const url = `/api/delivery/packages/${current.pkg.id}/export.zip?tenant_id=${TENANT}`
      const token = localStorage.getItem('token') || ''
      const resp = await fetch(url, {
        headers: { Authorization: `Bearer ${token}`, 'X-Tenant-ID': String(TENANT) },
      })
      if (!resp.ok) throw new Error(`导出失败：${resp.status}`)
      const blob = await resp.blob()
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `delivery-${current.pkg.id}-v${current.pkg.version_no}.zip`
      a.click()
      URL.revokeObjectURL(a.href)
      notify('已下载成果包')
      await open(current.pkg.id)
    } catch (e) {
      notify(e instanceof Error ? e.message : '导出失败', 'err')
    } finally { setBusy(false) }
  }

  if (!packages) return <LoadingBlock />

  return (
    <>
      <PageTitle title="交付成果包"
        sub="汇总澄清函 / 选型 / 报价 → 人工确认 → 冻结版本 → 导出可校验 ZIP" />

      <Panel title="项目与成果包"
        extra={
          <div className="sg-toolbar">
            <ProjectSelect projects={projects} value={projectId} onChange={setPid} />
            <button className="btn" data-testid="dl-create" disabled={busy} onClick={() => void create()}>
              新建成果包
            </button>
          </div>
        }>
        {packages.length === 0 && <EmptyRow>该项目暂无成果包</EmptyRow>}
        {packages.map((p) => (
          <div className="sg-row" key={p.id} data-testid={`dl-pkg-${p.id}`}
               style={{ cursor: 'pointer' }} onClick={() => void open(p.id)}>
            <span>{p.title} · v{p.version_no}</span>
            <span className="sg-hint">
              <Tag tone={p.status === 'FROZEN' ? 'green' : 'amber'}>
                {p.status === 'FROZEN' ? '已冻结' : '草稿'}
              </Tag>
              {p.confirmed_by ? ` ｜ ${p.confirmed_by}` : ''}
            </span>
          </div>
        ))}
      </Panel>

      {current && (
        <Panel title={`成果目录 · ${current.pkg.title} v${current.pkg.version_no}`}
          extra={
            <div className="sg-toolbar">
              <button className="btn ghost" data-testid="dl-freeze" disabled={busy}
                      onClick={() => void freeze()}>确认并冻结</button>
              <button className="btn" data-testid="dl-export" disabled={busy || current.pkg.status !== 'FROZEN'}
                      onClick={() => void download()}>导出 ZIP</button>
            </div>
          }>
          <div className="sg-hint" data-testid="dl-status">
            状态：{current.pkg.status === 'FROZEN' ? '已冻结（不可修改）' : '草稿'}
            {current.pkg.export_digest ? ` ｜ manifest ${current.pkg.export_digest.slice(0, 12)}…` : ''}
          </div>
          {current.pkg.status !== 'FROZEN' && (
            <div className="form-grid" style={{ margin: '10px 0' }}>
              <label className="field">
                <span>成果章节</span>
                <select data-testid="dl-item-section" value={itemForm.section_key}
                        onChange={(e) => setItemForm({ ...itemForm, section_key: e.target.value })}>
                  <option value="basic">一、项目与投标基本信息</option>
                  <option value="proposal">二、技术方案</option>
                  <option value="deviation">三、技术参数响应与偏差</option>
                  <option value="selection">四、产品选型及供应商资料</option>
                  <option value="clarification">五、澄清问询函</option>
                  <option value="quote">六、报价汇总</option>
                </select>
              </label>
              <label className="field" style={{ gridColumn: 'span 2' }}>
                <span>手工成果内容</span>
                <input data-testid="dl-item-text" value={itemForm.manual_text}
                       placeholder="填写该章节的正式内容（冻结后不可修改）"
                       onChange={(e) => setItemForm({ ...itemForm, manual_text: e.target.value })} />
              </label>
              <div className="field">
                <span>&nbsp;</span>
                <button className="btn ghost" data-testid="dl-item-add" disabled={busy}
                        onClick={() => void addItem()}>保存成果项</button>
              </div>
            </div>
          )}
          {current.items.length === 0 && <EmptyRow>尚未选择任何成果</EmptyRow>}
          {current.items.map((it) => (
            <div className="sg-row" key={it.id} data-testid={`dl-item-${it.section_key}`}>
              <span>{it.section_label}</span>
              <span className="sg-hint">
                {it.source_type} ｜ {it.included ? (it.content_digest ? `摘要 ${it.content_digest.slice(0, 10)}…` : '未冻结') : '已排除'}
              </span>
            </div>
          ))}
        </Panel>
      )}
    </>
  )
}
