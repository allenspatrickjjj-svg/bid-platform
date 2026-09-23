import {
  PageTitle, Panel, Tag, useProjects, useProjectParam, useDashboard, ProjectSelect, LoadingBlock,
} from '../components'
import type { Id } from '../api'

const sourcingTag: Record<string, string> = { '已选型': 'green', '寻源中': 'amber', '待寻源': 'gray' }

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
  // Phase 29 RC：无正式选型评分数据源 → 评分/理由一律展示「待评估」，
  // 不得以固定数字或写死文案替代伪造业务评分（V1.2 接入真实评分后 wire）。
  const scoreText = () => '待评估'
  const reasonText = (status: string) =>
    status === '已选型' ? '已确认选型（评分待接入）' : status === '寻源中' ? '对比中（评分待接入）' : '待启动'

  return (
    <>
      <PageTitle title="✅ 产品选型中心" sub="产品选型清单与状态跟踪；综合评分待接入正式数据源" />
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
                    <td><Tag tone="gray">{scoreText()}</Tag></td>
                    <td className="sel-muted-sm">{reasonText(p.sourcing_status)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="选型评分">
          <div className="sel-note">正式选型评分数据源尚未接入（V1.2 候选）。当前不展示任何固定/伪造评分；评分与权重模型将在接入真实数据后启用。</div>
        </Panel>
      </div>
    </>
  )
}
