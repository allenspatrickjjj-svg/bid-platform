import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify, StatGrid, LoadingBlock,
  type FormField,
} from '../components'
import { api, type Id, type UnknownRecord } from '../api'

interface Enterprise { id: Id; name: string }
interface BidProject {
  id: Id
  name: string
  code?: string | null
  enterprise_id?: Id
  status: string
  description?: string | null
  created_at?: string
}

const TENANT = 1

export default function BidProjectCenter() {
  const [projects, setProjects] = useState<BidProject[] | null>(null)
  const [enterprises, setEnterprises] = useState<Enterprise[]>([])
  const [filterEnt, setFilterEnt] = useState('all')
  const [showAdd, setShowAdd] = useState(false)
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([
      api.listBidProjects(TENANT, filterEnt === 'all' ? null : Number(filterEnt)) as unknown as Promise<BidProject[]>,
      api.listEnterprises(TENANT) as unknown as Promise<Enterprise[]>,
    ])
      .then(([ps, es]) => { setProjects(ps); setEnterprises(es) })
      .catch((e: unknown) => {
        notify(e instanceof Error ? e.message : '加载失败', 'err')
        setProjects([])
      })
  }, [reloadKey, filterEnt])

  if (!projects) return <LoadingBlock />

  const entName = (id?: Id) => enterprises.find((e) => e.id === id)?.name || '—'

  const fields: FormField[] = [
    { key: 'name', label: '作战项目名称', required: true, placeholder: '如：XX 智慧政务平台投标' },
    { key: 'code', label: '项目编码', placeholder: '如：BID-2026-001' },
    { key: 'enterprise_id', label: '归属企业', type: 'select',
      options: enterprises.length ? enterprises.map((e) => e.name) : ['（暂无企业，请先新建）'],
      hint: '选择项目归属的投标企业' },
    { key: 'description', label: '项目说明', type: 'textarea', full: true },
  ]

  const createProject = async (form: UnknownRecord) => {
    const ent = enterprises.find((e) => e.name === (form.enterprise_id as string))
    await api.createBidProject(TENANT, {
      name: form.name,
      code: form.code,
      description: form.description,
      enterprise_id: ent ? ent.id : null,
    })
    setShowAdd(false)
    notify('作战项目已创建')
    reload()
  }

  return (
    <>
      <PageTitle
        title="🎯 投标作战项目"
        sub="投标作战域项目档案（区别于 legacy 项目中心），挂载企业、承接招标与方案工作台"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建作战项目</AddButton>}
      />

      <StatGrid cols={3}>
        <StatCard label="作战项目" value={projects.length} icon="🎯" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="归属企业" value={enterprises.length} icon="🏢" bg="var(--ic-neutral)" />
        <StatCard label="进行中" value={projects.filter((p) => p.status === 'active').length} icon="🔄" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      <Panel
        title="作战项目列表"
        extra={
          <select value={filterEnt} onChange={(e) => setFilterEnt(e.target.value)}
            style={{ padding: '6px 10px' }}>
            <option value="all">全部企业</option>
            {enterprises.map((e) => <option key={e.id} value={String(e.id)}>{e.name}</option>)}
          </select>
        }
      >
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr><th>项目名称</th><th>编码</th><th>归属企业</th><th>状态</th><th>说明</th><th>创建时间</th></tr>
            </thead>
            <tbody>
              {projects.length === 0 && (
                <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>
                  暂无作战项目，点击右上角「新建作战项目」开始
                </td></tr>
              )}
              {projects.map((p) => (
                <tr key={p.id}>
                  <td style={{ fontWeight: 600 }}>{p.name}</td>
                  <td>{p.code || '—'}</td>
                  <td>{entName(p.enterprise_id)}</td>
                  <td><Tag tone={p.status === 'active' ? 'green' : 'gray'}>{p.status === 'active' ? '进行中' : p.status}</Tag></td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 280 }}>{p.description || '—'}</td>
                  <td style={{ color: 'var(--text-2)' }}>{p.created_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {showAdd && (
        <FormModal title="新建作战项目" fields={fields}
          onClose={() => setShowAdd(false)} onSubmit={createProject} submitText="创建项目" />
      )}
    </>
  )
}
