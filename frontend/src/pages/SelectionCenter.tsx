import { useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, useProjects, useDashboard, ProjectSelect, LoadingBlock, EmptyBlock,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'
import { api, type Id } from '../api'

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
interface SelectionRow {
  id: number; tender_id: number; name: string; created_by?: string; created_at?: string
}
type SelPhase = 'loading' | 'ready' | 'empty' | 'error'

export default function SelectionCenter() {
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const id = pid ?? undefined
  const d = useDashboard(id) as Dashboard | null
  // REPAIR-05：选型工作区走真实列表接口（租户隔离 + 项目过滤 + 分页）
  const [sels, setSels] = useState<SelectionRow[]>([])
  const [selPhase, setSelPhase] = useState<SelPhase>('loading')
  const [selErr, setSelErr] = useState('')
  const [page, setPage] = useState(0)
  const PAGE = 10
  useEffect(() => {
    if (!id) return
    let alive = true
    setSelPhase('loading'); setSelErr('')
    api.listSelections(`?project_id=${id}&limit=${PAGE}&offset=${page * PAGE}`)
      .then((r: any) => {
        if (!alive) return
        const items = (r?.items || []) as SelectionRow[]
        setSels(items)
        setSelPhase(items.length ? 'ready' : 'empty')
      })
      .catch((e: any) => {
        if (!alive) return
        setSelPhase('error'); setSelErr(e?.message || '选型工作区加载失败')
      })
    return () => { alive = false }
  }, [id, page])

  if (!d) return <LoadingBlock />
  const selected = d.products.filter((p) => p.sourcing_status === '已选型')
  // Phase 29 RC：无正式选型评分数据源 → 评分/理由一律展示「待评估」，
  // 不得以固定数字或写死文案替代伪造业务评分（V1.2 接入真实评分后 wire）。
  const scoreText = () => '待评估'
  const reasonText = (status: string) =>
    status === '已选型' ? '已确认选型（评分待接入）' : status === '寻源中' ? '对比中（评分待接入）' : '待启动'

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="sel-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
        </div>
      </Panel>
    )
  }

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

      <Panel title="选型工作区（真实数据）">
        {selPhase === 'loading' && <LoadingBlock />}
        {selPhase === 'error' && (
          <div data-testid="sc-error" className="sel-note">
            加载失败：{selErr}
            <button className="btn sel-ml8" onClick={() => setPage((p) => p)}>重试</button>
          </div>
        )}
        {selPhase === 'empty' && <EmptyBlock>当前项目下还没有选型工作区记录</EmptyBlock>}
        {selPhase === 'ready' && (
          <>
            <div className="sel-scroll">
              <table data-testid="sc-selections">
                <thead><tr><th>#</th><th>名称</th><th>招标</th><th>创建人</th><th>创建时间</th></tr></thead>
                <tbody>
                  {sels.map((r) => (
                    <tr key={r.id}>
                      <td>{r.id}</td><td>{r.name}</td><td>#{r.tender_id}</td>
                      <td>{r.created_by || '—'}</td><td>{r.created_at || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="sel-toolbar sel-mt8">
              <button className="btn ghost" disabled={page === 0}
                      onClick={() => setPage((p) => Math.max(0, p - 1))}>上一页</button>
              <span className="sel-meta-right">第 {page + 1} 页</span>
              <button className="btn ghost" disabled={sels.length < PAGE}
                      onClick={() => setPage((p) => p + 1)}>下一页</button>
            </div>
          </>
        )}
      </Panel>
    </>
  )
}
