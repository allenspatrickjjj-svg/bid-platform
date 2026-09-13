import { useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { api, type UnknownRecord } from '../api'
import { Tag, useDashboard, useReload, FormModal, notify, confirmDelete, toneOf, StatGrid, LoadingBlock, EmptyRow, type FormField } from '../components'

const STAGES = ['获取招标文件', '招标分析', '评审分析', '投标策略', '产品寻源', '产品选型', '方案编制', '成本报价', '文件编制', '内部审核', '正式投标', '开标结果']

const CATS = ['技术', '商务', '价格'] as const

const PROJECT_FIELDS: FormField[] = [
  { key: 'name', label: '项目名称', required: true },
  { key: 'project_code', label: '项目编号', half: true },
  { key: 'tenderer', label: '招标单位', half: true },
  { key: 'agency', label: '代理机构', half: true },
  { key: 'owner', label: '项目负责人', half: true },
  { key: 'budget', label: '项目预算（万元）', type: 'number', half: true },
  { key: 'risk_level', label: '风险等级', type: 'select', options: ['低', '中', '高'], half: true },
  { key: 'deadline', label: '投标截止时间', type: 'date', half: true },
  { key: 'open_time', label: '开标时间', half: true },
  { key: 'stage', label: '当前阶段', type: 'select', options: STAGES, half: true },
  { key: 'status', label: '项目状态', type: 'select', options: ['进行中', '中标', '未中标', '已暂停'], half: true },
  { key: 'scale', label: '建设规模', half: true },
  { key: 'description', label: '建设内容概况', type: 'textarea', rows: 3 },
]

const TASK_FIELDS: FormField[] = [
  { key: 'name', label: '任务名称', required: true },
  { key: 'assignee', label: '负责人', half: true },
  { key: 'deadline', label: '截止时间', half: true },
  { key: 'status', label: '状态', type: 'select', options: ['未开始', '进行中', '已完成'], default: '未开始' },
]

const RESULT_FIELDS: FormField[] = [
  { key: 'result', label: '投标结果', type: 'select', options: ['中标', '未中标', '流标', '待定'], half: true, default: '中标' },
  { key: 'rank', label: '名次', type: 'number', half: true, default: 1 },
  { key: 'bid_amount', label: '中标金额（万元）', type: 'number', half: true, default: 0 },
  { key: 'score', label: '最终得分', type: 'number', half: true, default: 0 },
  { key: 'purchase_unit', label: '采购单位', half: true },
  { key: 'agency', label: '代理机构', half: true },
  { key: 'reason', label: '中标 / 未中标原因', type: 'textarea', rows: 3 },
]

const TASK_FLOW = ['未开始', '进行中', '已完成']

interface ProjectRow extends UnknownRecord {
  id: number
  name?: string
  tenderer?: string
  agency?: string
  budget?: string | number
  project_code?: string
  status?: string
  owner?: string
  days_left?: number
  deadline?: string
  stage: string
  completion?: number
  risk_level?: string
  description?: string
  scale?: string
}

interface ScoreRow {
  category?: string
  current_score: number
  target_score: number
  max_score: number
}

interface ProductRow {
  id: number
  name?: string
  sourcing_status: string
  compared_count?: number
}

interface TaskRow extends UnknownRecord {
  id: number
  name: string
  assignee?: string
  deadline?: string
  status: string
}

interface SchemeRow {
  id: number
  name?: string
  progress?: number
}

interface InquiryRow {
  id: number
  status?: string
  question?: string
  source?: string
}

interface CostRow {
  estimated_cost: number
  gross_margin: number
}

interface ResultRow extends UnknownRecord {
  result?: string
  rank?: number
  bid_amount?: number
  score?: number
  purchase_unit?: string
  reason?: string
}

interface DashboardData {
  project: ProjectRow
  scores: ScoreRow[]
  products: ProductRow[]
  tasks: TaskRow[]
  schemes: SchemeRow[]
  inquiries: InquiryRow[]
  cost?: CostRow | null
  result?: ResultRow | null
}

interface StepperProps {
  stage: string
  onPick?: (s: string) => void
}

function Stepper({ stage, onPick }: StepperProps) {
  const curIdx = Math.max(0, STAGES.indexOf(stage))
  return (
    <div className="steps">
      {STAGES.map((s, i) => {
        const cls = i < curIdx ? 'done' : i === curIdx ? 'cur' : ''
        return (
          <div className={`step ${cls}`} key={s} style={{ cursor: 'pointer' }} onClick={() => onPick?.(s)} title="点击切换到该阶段">
            {i > 0 && <div className="line" />}
            <div className="dot">{i < curIdx ? '✓' : i + 1}</div>
            <div className="s-lb">{s}</div>
          </div>
        )
      })}
    </div>
  )
}

export default function ProjectDashboard() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [rk, bump] = useReload()
  const dash = useDashboard(id, rk)
  const [editing, setEditing] = useState<ProjectRow | null>(null)
  const [taskEditing, setTaskEditing] = useState<TaskRow | 'new' | null>(null)
  const [resultOpen, setResultOpen] = useState(false)

  if (!dash) return <LoadingBlock />
  const d = dash as unknown as DashboardData
  const p = d.project

  const totalScore = d.scores.reduce((a, s) => a + s.current_score, 0)
  const byCat = {
    技术: d.scores.filter((s) => s.category === '技术'),
    商务: d.scores.filter((s) => s.category === '商务'),
    价格: d.scores.filter((s) => s.category === '价格'),
  }
  const catTarget = {
    技术: byCat.技术.reduce((a, s) => a + s.target_score, 0),
    商务: byCat.商务.reduce((a, s) => a + s.target_score, 0),
    价格: byCat.价格.reduce((a, s) => a + s.target_score, 0),
  }
  const catCur = {
    技术: byCat.技术.reduce((a, s) => a + s.current_score, 0),
    商务: byCat.商务.reduce((a, s) => a + s.current_score, 0),
    价格: byCat.价格.reduce((a, s) => a + s.current_score, 0),
  }
  const catMax = {
    技术: byCat.技术.reduce((a, s) => a + s.max_score, 0),
    商务: byCat.商务.reduce((a, s) => a + s.max_score, 0),
    价格: byCat.价格.reduce((a, s) => a + s.max_score, 0),
  }

  const sourcingTag: Record<string, string> = { '已选型': 'green', '寻源中': 'amber', '待寻源': 'gray' }
  const selected = d.products.filter((pr) => pr.sourcing_status === '已选型').length
  const doneTasks = d.tasks.filter((t) => t.status === '已完成').length

  const saveProject = async (form: UnknownRecord) => {
    await api.update('project', p.id, form)
    notify('项目信息已保存')
    setEditing(null)
    bump()
  }

  const gotoStage = async (stage: string) => {
    if (stage === p.stage) return
    await api.update('project', p.id, { stage })
    notify(`项目阶段已推进到「${stage}」`)
    bump()
  }

  const saveTask = async (form: UnknownRecord) => {
    const payload: UnknownRecord = { ...form, project_id: Number(id) }
    if (taskEditing === 'new') {
      await api.create('task', payload)
      notify('任务已新增，项目完成度已重算')
    } else if (taskEditing) {
      await api.update('task', taskEditing.id, payload)
      notify('任务已更新')
    }
    setTaskEditing(null)
    bump()
  }

  const cycleTask = async (t: TaskRow) => {
    const next = TASK_FLOW[(TASK_FLOW.indexOf(t.status) + 1) % TASK_FLOW.length]
    await api.update('task', t.id, { status: next })
    notify(`「${t.name}」→ ${next}`)
    bump()
  }

  const delTask = async (t: TaskRow) => {
    if (!confirmDelete(t.name)) return
    await api.remove('task', t.id)
    notify('任务已删除')
    bump()
  }

  const saveResult = async (form: UnknownRecord) => {
    await api.saveResult(p.id, form)
    notify('开标结果已录入，项目状态同步更新')
    setResultOpen(false)
    bump()
  }

  return (
    <>
      <div className="proj-hero" style={{ marginBottom: 16 }}>
        <div className="p-title">{p.name}</div>
        <div className="p-meta">
          <span>🏢 招标单位：{p.tenderer}</span>
          <span>🤝 代理机构：{p.agency}</span>
          <span>💰 项目预算：¥ {p.budget} 万元</span>
          <span>📋 项目编号：{p.project_code}</span>
        </div>
        <div className="p-tags">
          <span className="tag" style={{ background: 'rgba(255,255,255,.22)', color: '#fff' }}>{p.status}</span>
          <span className="tag" style={{ background: 'rgba(255,255,255,.22)', color: '#fff' }}>负责人：{p.owner}</span>
        </div>
        <div className="deadline">
          <div className="d-num">{p.days_left}<span style={{ fontSize: 15 }}>天</span></div>
          <div className="d-lb">距投标截止 · {p.deadline}</div>
        </div>
        <div style={{ marginTop: 14, display: 'flex', gap: 8, position: 'relative', zIndex: 1 }}>
          <button className="btn ghost" style={{ background: 'rgba(255,255,255,.18)', color: '#fff', borderColor: 'transparent' }} onClick={() => setEditing(p)}>✎ 编辑项目</button>
          <button className="btn ghost" style={{ background: 'rgba(255,255,255,.18)', color: '#fff', borderColor: 'transparent' }} onClick={() => setResultOpen(true)}>🏁 录入开标结果</button>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-h"><span className="t">项目状态流程</span><span className="more">当前：{p.stage}阶段 · 点击任意节点可直接跳转阶段</span></div>
        <div className="panel-b"><Stepper stage={p.stage} onPick={gotoStage} /></div>
      </div>

      <StatGrid cols={8}>
        <div className="kpi primary"><span className="k-label">评审总分</span><div className="k-value">100</div></div>
        <div className="kpi up"><span className="k-label">预计得分</span><div className="k-value">{totalScore.toFixed(1)}</div></div>
        <div className="kpi"><span className="k-label">任务完成</span><div className="k-value">{doneTasks}/{d.tasks.length}</div></div>
        <div className="kpi"><span className="k-label">产品选型进度</span><div className="k-value">{selected}/{d.products.length}</div></div>
        <div className="kpi"><span className="k-label">项目完成度</span><div className="k-value">{p.completion}%</div></div>
        <div className="kpi warn"><span className="k-label">风险等级</span><div className="k-value">{p.risk_level}</div></div>
        <div className="kpi"><span className="k-label">预计成本</span><div className="k-value">¥{d.cost ? Math.round(d.cost.estimated_cost) : '—'}万</div></div>
        <div className="kpi up"><span className="k-label">毛利率</span><div className="k-value">{d.cost ? d.cost.gross_margin : '—'}%</div></div>
      </StatGrid>

      <div className="grid-2" style={{ margin: '16px 0' }}>
        <div className="panel">
          <div className="panel-h"><span className="t">评审得分作战地图</span><span className="more" onClick={() => navigate('/scores')}>评分详情 →</span></div>
          <div className="panel-b">
            {CATS.map((c) => (
              <div className="score-row" key={c}>
                <div className="s-name">{c}部分</div>
                <div className="s-bar"><div className="bar"><i style={{ width: `${Math.min(100, (catCur[c] / catMax[c]) * 100)}%` }} /></div></div>
                <div className="s-num"><b>{catCur[c].toFixed(1)}</b> / 目标 {catTarget[c].toFixed(0)} / 满分 {catMax[c].toFixed(0)}</div>
              </div>
            ))}
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--border-2)', display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
              <span style={{ color: 'var(--text-2)' }}>当前预计总分</span>
              <span style={{ fontWeight: 800, fontSize: 16, color: 'var(--primary)' }}>{totalScore.toFixed(1)} <span style={{ fontSize: 12, color: 'var(--text-3)' }}>/ 100</span></span>
            </div>
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">产品寻源与选型</span><span className="more" onClick={() => navigate('/sourcing')}>寻源工作台 →</span></div>
          <div className="panel-b">
            {d.products.length === 0 && <EmptyRow compact>暂无产品</EmptyRow>}
            {d.products.map((pr) => (
              <div className="mini-stat" key={pr.id}>
                <span>🖥️ {pr.name}</span>
                <span className="ms-v"><span className={`tag ${sourcingTag[pr.sourcing_status] || 'gray'}`}>{pr.sourcing_status}</span> {pr.compared_count}家对比</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-h">
          <span className="t">投标任务清单</span>
          <span className="more">完成 {doneTasks}/{d.tasks.length} · 完成度由任务自动汇总</span>
          <button className="btn" style={{ marginLeft: 10, padding: '6px 12px', fontSize: 12 }} onClick={() => setTaskEditing('new')}>＋ 新增任务</button>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>任务名称</th><th>负责人</th><th>截止时间</th><th>状态</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
            <tbody>
              {d.tasks.map((t) => (
                <tr key={t.id}>
                  <td style={{ fontWeight: 600 }}>{t.name}</td>
                  <td>{t.assignee}</td>
                  <td>{t.deadline}</td>
                  <td>
                    <span className={`tag click ${toneOf.task(t.status)}`} onClick={() => cycleTask(t)} title="点击切换状态">{t.status} ⇄</span>
                  </td>
                  <td>
                    <div className="row-ops">
                      <span className="op" onClick={() => setTaskEditing(t)}>编辑</span>
                      <span className="op danger" onClick={() => delTask(t)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
              {d.tasks.length === 0 && (
                <EmptyRow cols={5}>暂无任务，点击「＋ 新增任务」或在招标文件解析后一键生成</EmptyRow>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="grid-3">
        <div className="panel">
          <div className="panel-h"><span className="t">方案编制状态</span><span className="more" onClick={() => navigate('/schemes')}>编制中心 →</span></div>
          <div className="panel-b">
            {d.schemes.map((s) => (
              <div className="progress-line" style={{ padding: '6px 0' }} key={s.id}>
                <span style={{ width: 70, fontSize: 13 }}>{s.name}</span>
                <div className="bar" style={{ flex: 1 }}><i style={{ width: `${s.progress}%` }} /></div>
                <span className="pct">{s.progress}%</span>
              </div>
            ))}
            {d.schemes.length === 0 && <EmptyRow compact>暂无模块</EmptyRow>}
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">问题 / 问询函中心</span><span className="more" onClick={() => navigate('/inquiries')}>生成问询函 →</span></div>
          <div className="panel-b">
            {d.inquiries.map((iq) => (
              <div className="risk-item" key={iq.id}>
                <div className="r-ic" style={{ background: iq.status === '待发函' ? 'var(--ic-red)' : iq.status === '待确认' ? 'var(--ic-amber)' : 'var(--ic-green)' }}>{iq.status === '已解决' ? '✅' : '❓'}</div>
                <div className="r-txt"><div className="r-t">{iq.question}</div><div className="r-s">{iq.source}</div></div>
                <span className={`tag ${iq.status === '已解决' ? 'green' : iq.status === '待确认' ? 'amber' : 'red'}`}>{iq.status}</span>
              </div>
            ))}
            {d.inquiries.length === 0 && <EmptyRow compact>暂无疑问</EmptyRow>}
          </div>
        </div>
        <div className="panel">
          <div className="panel-h"><span className="t">✦ AI 作战建议</span></div>
          <div className="panel-b">
            <div className="ai-card warn"><div className="ai-h"><span className="spark">✦</span>售后服务响应不足</div><div className="ai-b">「售后服务」评分点响应仅 30%，存在失分风险，建议套用企业售后模板重写。</div><div className="ai-btn-inline" onClick={() => navigate('/schemes')}>套用模板 →</div></div>
            <div className="ai-card"><div className="ai-h"><span className="spark">✦</span>报价策略</div><div className="ai-b">当前报价评分预计 20.5 分，若下浮 3% 预计可提升至 22 分，毛利降至 15.8%。</div><div className="ai-btn-inline" onClick={() => navigate('/cost')}>模拟测算 →</div></div>
          </div>
        </div>
      </div>

      {d.result && (
        <div className="panel" style={{ marginTop: 16 }}>
          <div className="panel-h"><span className="t">🏁 开标结果</span><span className="more" onClick={() => setResultOpen(true)}>编辑结果</span></div>
          <div className="panel-b" style={{ display: 'flex', gap: 28, flexWrap: 'wrap', fontSize: 13 }}>
            <span>结果：<Tag tone={d.result.result === '中标' ? 'green' : 'red'}>{d.result.result}</Tag></span>
            <span>名次：第 {d.result.rank} 名</span>
            <span>中标金额：¥ {d.result.bid_amount} 万元</span>
            <span>最终得分：{d.result.score}</span>
            <span>采购单位：{d.result.purchase_unit}</span>
            {d.result.reason && <span style={{ color: 'var(--text-2)', width: '100%' }}>原因：{d.result.reason}</span>}
          </div>
        </div>
      )}

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-h"><span className="t">项目建设内容概况</span></div>
        <div className="panel-b">
          <div style={{ marginBottom: 8 }}><b>建设内容：</b>{p.description}</div>
          <div><b>建设规模：</b>{p.scale}</div>
        </div>
      </div>

      <div style={{ marginTop: 14 }}>
        <button className="btn ghost" onClick={() => navigate('/')}>← 返回首页</button>
      </div>

      {editing && (
        <FormModal title={`编辑项目 · ${editing.name}`} fields={PROJECT_FIELDS} initial={editing}
          onSubmit={saveProject} onClose={() => setEditing(null)} width={680} />
      )}

      {taskEditing && (
        <FormModal
          title={taskEditing === 'new' ? '新增投标任务' : `编辑任务 · ${taskEditing.name}`}
          fields={TASK_FIELDS} initial={taskEditing === 'new' ? {} : taskEditing}
          onSubmit={saveTask} onClose={() => setTaskEditing(null)} width={520}
        />
      )}

      {resultOpen && (
        <FormModal title="录入 / 编辑开标结果" fields={RESULT_FIELDS} initial={d.result || {}}
          onSubmit={saveResult} onClose={() => setResultOpen(false)} width={620}
          submitText="保存结果" />
      )}
    </>
  )
}
