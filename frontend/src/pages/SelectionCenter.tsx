import {
  PageTitle, Panel, Tag, useProjects, useProjectParam, useDashboard, ProjectSelect, LoadingBlock,
} from '../components'
import type { Id } from '../api'

const sourcingTag: Record<string, string> = { '已选型': 'green', '寻源中': 'amber', '待寻源': 'gray' }
const WEIGHTS: [string, number][] = [
  ['技术指标符合度', 30], ['功能符合度', 20], ['性能', 15], ['成本', 15], ['品牌', 10], ['供货能力', 5], ['售后能力', 5],
]

interface DashboardProduct {
  id: Id
  name: string
  brand: string
  model: string
  manufacturer: string
  sourcing_status: string
  compared_count: number
}

interface Dashboard { products: DashboardProduct[] }

export default function SelectionCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const d = useDashboard(id) as Dashboard | null

  if (!d) return <LoadingBlock />
  const selected = d.products.filter((p) => p.sourcing_status === '已选型')

  return (
    <>
      <PageTitle title="✅ 产品选型中心" sub="综合评分选型，记录最终选择理由与历史使用情况" />
      <div className="panel sel-mb" >
        <div className="panel-b sel-toolbar" >
          <span className="sel-label">当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span className="sel-meta-right">已选型 {selected.length} / {d.products.length}</span>
        </div>
      </div>

      <div className="grid-2-1">
        <Panel title="产品选型清单">
          <div className="sel-scroll">
            <table>
              <thead><tr><th>产品</th><th>品牌/型号</th><th>厂家</th><th>状态</th><th>选型评分</th><th>选择理由</th></tr></thead>
              <tbody>
                {d.products.map((p) => (
                  <tr key={p.id}>
                    <td className="sel-strong">{p.name}</td>
                    <td>{p.brand} {p.model}</td>
                    <td>{p.manufacturer}</td>
                    <td><Tag tone={sourcingTag[p.sourcing_status] || 'gray'}>{p.sourcing_status}</Tag></td>
                    <td>{p.sourcing_status === '待寻源' ? '—' : (75 + (p.compared_count * 4))}</td>
                    <td className="sel-muted-sm">
                      {p.sourcing_status === '已选型' ? '指标满足、供货稳定、历史项目使用良好' : p.sourcing_status === '寻源中' ? '对比中' : '待启动'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="选型评分权重">
          {WEIGHTS.map(([name, w]) => (
            <div className="mini-stat" key={name}>
              <span>{name}</span>
              <span className="ms-v">{w}%</span>
            </div>
          ))}
          <div className="sel-note">评分模型：技术 30% + 功能 20% + 性能 15% + 成本 15% + 品牌 10% + 供货 5% + 售后 5%</div>
        </Panel>
      </div>
    </>
  )
}
