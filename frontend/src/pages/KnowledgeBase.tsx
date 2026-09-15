import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, toneOf, EmptyBlock, LoadingBlock } from '../components'
import { api, type Id } from '../api'

interface Spec {
  id: Id
  spec_type: string
  spec_name: string
  our_value: string
  match_status: string
}

interface Product {
  id: Id
  name: string
  brand: string
  model: string
  project_name: string
  category: string
  manufacturer: string
  quantity: number
  specs: Spec[]
}

export default function KnowledgeBase() {
  const [rows, setRows] = useState<Product[]>([])
  const [q, setQ] = useState('')
  const [loading, setLoading] = useState(false)

  const search = async (kw: string) => {
    setLoading(true)
    try {
      setRows((await api.getKnowledge(kw)) as unknown as Product[])
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { void search('') }, [])

  return (
    <>
      <PageTitle title="📚 产品 / 指标知识库" sub="跨项目检索产品技术指标、功能指标、性能指标，沉淀企业产品数据资产" />
      <div className="panel kb-mb" >
        <div className="panel-b kb-toolbar" >
          <input placeholder="搜索产品 / 品牌 / 型号 / 指标（如：交换机 40G、内存、国产化…）"
            value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void search(q)}
            className="kb-input" />
          <span className="btn" onClick={() => void search(q)}>搜索</span>
        </div>
      </div>

      {loading ? <LoadingBlock text="检索中…" /> : (
        <div className="grid-2">
          {rows.map((p) => (
            <Panel key={p.id} title={`${p.name}（${p.brand} ${p.model}）`} extra={<Tag tone="gray">{p.project_name}</Tag>}>
              <div className="kb-hint-mb">{p.category} · {p.manufacturer} · 数量 {p.quantity}</div>
              {(p.specs || []).length === 0 ? <div className="kb-hint">暂无指标数据</div> : (
                <table className="kb-sm">
                  <thead><tr><th>类型</th><th>指标</th><th>参数</th><th>核对</th></tr></thead>
                  <tbody>
                    {p.specs.map((s) => (
                      <tr key={s.id}>
                        <td>{s.spec_type}</td>
                        <td className="kb-strong">{s.spec_name}</td>
                        <td className="kb-muted">{s.our_value}</td>
                        <td><Tag tone={toneOf.match(s.match_status)}>{s.match_status}</Tag></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          ))}
          {rows.length === 0 && <EmptyBlock>未找到匹配的产品或指标</EmptyBlock>}
        </div>
      )}
    </>
  )
}
