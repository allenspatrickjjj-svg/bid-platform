import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify, StatGrid, LoadingBlock,
  type FormField,
} from '../components'
import { api, type Id, type UnknownRecord } from '../api'

// 新多租户作战域归属默认租户（服务端仍强制租户隔离，跨租户 404）。
const TENANT = 1

const ENT_FIELDS: FormField[] = [
  { key: 'name', label: '企业名称', required: true, placeholder: '如：示例科技有限公司' },
  { key: 'code', label: '企业编码', placeholder: '如：ENT-001' },
  { key: 'industry', label: '所属行业', placeholder: '如：软件 / 制造 / 政务' },
  { key: 'scale', label: '企业规模', placeholder: '如：100-500 人' },
  { key: 'description', label: '备注', type: 'textarea', full: true },
]

interface Enterprise {
  id: Id
  name: string
  code?: string | null
  industry?: string | null
  scale?: string | null
  status: string
  created_at?: string
}

interface BidProjectRow {
  id: Id
  name: string
  code?: string | null
  enterprise_id?: Id | null
  status: string
  created_at?: string
}

export default function EnterpriseCenter() {
  const [enterprises, setEnterprises] = useState<Enterprise[] | null>(null)
  const [projects, setProjects] = useState<BidProjectRow[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [selected, setSelected] = useState<Id | null>(null)
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([
      api.listEnterprises(TENANT) as unknown as Promise<Enterprise[]>,
      api.listBidProjects(TENANT) as unknown as Promise<BidProjectRow[]>,
    ])
      .then(([ents, projs]) => { setEnterprises(ents); setProjects(projs) })
      .catch((e: unknown) => {
        notify(e instanceof Error ? e.message : '加载失败', 'err')
        setEnterprises([])
      })
  }, [reloadKey])

  if (!enterprises) return <LoadingBlock />

  const projCount = (eid?: Id) => projects.filter((p) => p.enterprise_id === eid).length

  const createEnt = async (form: UnknownRecord) => {
    await api.createEnterprise(TENANT, form)
    setShowAdd(false)
    notify('企业已创建')
    reload()
  }

  return (
    <>
      <PageTitle
        title="🏢 投标企业中心"
        sub="维护投标主体企业档案，企业归属租户隔离；企业下挂载作战项目"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建企业</AddButton>}
      />

      <StatGrid cols={3}>
        <StatCard label="企业总数" value={enterprises.length} icon="🏢" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="作战项目" value={projects.length} icon="📁" bg="var(--ic-neutral)" />
        <StatCard label="覆盖行业" value={new Set(enterprises.map((e) => e.industry).filter(Boolean)).size} icon="🧭" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      <Panel title="企业档案">
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr><th>企业名称</th><th>编码</th><th>行业</th><th>规模</th><th>作战项目</th><th>状态</th><th>创建时间</th></tr>
            </thead>
            <tbody>
              {enterprises.length === 0 && (
                <tr><td colSpan={7} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>
                  暂无企业，点击右上角「新建企业」开始
                </td></tr>
              )}
              {enterprises.map((e) => (
                <tr key={e.id} style={{ cursor: 'pointer' }}
                  onClick={() => setSelected(selected === e.id ? null : e.id)}
                  className={selected === e.id ? 'active' : ''}>
                  <td style={{ fontWeight: 600 }}>{e.name}</td>
                  <td>{e.code || '—'}</td>
                  <td>{e.industry || '—'}</td>
                  <td>{e.scale || '—'}</td>
                  <td><Tag tone="blue">{projCount(e.id)} 个</Tag></td>
                  <td><Tag tone={e.status === 'active' ? 'green' : 'gray'}>{e.status === 'active' ? '在用' : e.status}</Tag></td>
                  <td style={{ color: 'var(--text-2)' }}>{e.created_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {selected && (
        <Panel title={`企业下的作战项目（${enterprises.find((e) => e.id === selected)?.name || ''}）`}>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead><tr><th>项目名称</th><th>编码</th><th>状态</th><th>创建时间</th></tr></thead>
              <tbody>
                {projects.filter((p) => p.enterprise_id === selected).length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 20 }}>该企业下暂无作战项目</td></tr>
                )}
                {projects.filter((p) => p.enterprise_id === selected).map((p) => (
                  <tr key={p.id}>
                    <td style={{ fontWeight: 600 }}>{p.name}</td>
                    <td>{p.code || '—'}</td>
                    <td><Tag tone="blue">{p.status}</Tag></td>
                    <td style={{ color: 'var(--text-2)' }}>{p.created_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {showAdd && (
        <FormModal
          title="新建投标企业"
          fields={ENT_FIELDS}
          onClose={() => setShowAdd(false)}
          onSubmit={createEnt}
          submitText="创建企业"
        />
      )}
    </>
  )
}
