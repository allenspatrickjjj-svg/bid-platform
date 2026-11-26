import { useCallback, useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, notify, LoadingBlock, EmptyRow,
  useProjects, useProjectParam, ProjectSelect,
} from '../components'
import { api, defaultTenant } from '../api'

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
  const [pid, setPid] = useProjectParam(projects)
  const projectId = pid ?? projects[0]?.id
  const [packages, setPackages] = useState<Pkg[] | null>(null)
  const [current, setCurrent] = useState<{ pkg: Pkg; items: PkgItem[] } | null>(null)
  const [busy, setBusy] = useState(false)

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
