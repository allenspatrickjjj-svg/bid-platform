import { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { useProjectScope } from '../hooks/useProjectScope'
import { api, type OpeningRecord, type OpeningStats, type OpeningAnalysis, type UnknownRecord } from '../api'
import { writeFailureMessage } from '../writeErrors'
import { projectStatusLabel } from '../commanderContract'
import {
  Tag, useReload, FormModal, notify, confirmDelete, toneOf, StatGrid,
  LoadingBlock, EmptyRow, Panel, EmptyBlock, type FormField,
} from '../components'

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
  canonical_note?: string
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
          <div className={`step ${cls} pd-cur1`} key={s}  onClick={() => onPick?.(s)} title="点击切换到该阶段">
            {i > 0 && <div className="line" />}
            <div className="dot">{i < curIdx ? '✓' : i + 1}</div>
            <div className="s-lb">{s}</div>
          </div>
        )
      })}
    </div>
  )
}

interface OpeningForm {
  competitor_name: string
  quote_amount: string
  ranking: string
  is_self: boolean
  remark: string
}

export default function ProjectDashboard() {
  const { id: routeId } = useParams()
  // 项目上下文统一：/project/:id 的 id 写回 store
  const { projectId: scopedId } = useProjectScope(Number(routeId) || undefined)
  const id = routeId ?? (scopedId ? String(scopedId) : undefined)
  const navigate = useNavigate()
  const [rk, bump] = useReload()
  // 本页直接拉取看板并显式承载错误态：useDashboard 在请求失败时只 console.error
  // 且返回值保持 null，会让页面永久停在 LoadingBlock（无错误可见、无法自愈）。
  const [dash, setDash] = useState<DashboardData | null>(null)
  const [dashError, setDashError] = useState('')
  useEffect(() => {
    if (!id) { setDash(null); setDashError(''); return }
    setDash(null); setDashError('')
    api.getDashboard(id)
      .then((x) => setDash(x as unknown as DashboardData))
      .catch((e: unknown) => {
        setDash(null)
        setDashError(e instanceof Error ? e.message : '看板加载失败')
      })
    // 开标结果：与看板一并加载（失败不阻断看板，如实置空）
    api.listOpeningRecords(Number(id))
      .then((r) => { setOpeningRecords(r.records || []); setOpeningStats(r.stats || null) })
      .catch(() => { setOpeningRecords([]); setOpeningStats(null) })
    // 竞争单位分析（跨项目聚合；失败不阻断看板，如实置空）
    api.getOpeningAnalysis()
      .then((a) => setOpeningAnalysis(a as unknown as OpeningAnalysis))
      .catch(() => setOpeningAnalysis(null))
  }, [id, rk])
  const [editing, setEditing] = useState<ProjectRow | null>(null)
  const [taskEditing, setTaskEditing] = useState<TaskRow | 'new' | null>(null)
  const [resultOpen, setResultOpen] = useState(false)
  // 开标结果登记（各投标单位/报价/名次）
  const [openingRecords, setOpeningRecords] = useState<OpeningRecord[]>([])
  const [openingStats, setOpeningStats] = useState<OpeningStats | null>(null)
  // 竞争单位分析（跨项目，租户隔离；无数据不产数字）
  const [openingAnalysis, setOpeningAnalysis] = useState<OpeningAnalysis | null>(null)
  const [openingForm, setOpeningForm] = useState<OpeningForm>({
    competitor_name: '', quote_amount: '', ranking: '', is_self: false, remark: '',
  })

  if (!dash) {
    // 失败态必须可见：不伪造空看板，也不无限转圈。
    if (dashError) {
      return (
        <Panel title="项目驾驶舱（legacy 看板不可用）">
          <EmptyBlock>
            {dashError}
            {' '}legacy 项目看板数据源未包含该 canonical 项目；请使用「作战指挥台」查看项目作战投影。
          </EmptyBlock>
        </Panel>
      )
    }
    return <LoadingBlock />
  }
  const d = dash
  const p = d.project
  const canonicalSource = typeof p.source === 'string' ? p.source : ''

  // canonical 项目（BizProject）不携带 legacy 集合（scores/products/tasks/...），
  // 若继续套用 legacy 布局会渲染出大量空字段（如“ %”、空阶段条），看起来像故障。
  // 因此显式渲染 canonical 身份视图，并指向权威的项目级作战视图（作战指挥台）。
  if (canonicalSource === 'canonical:biz_projects') {
    const pick = (v: unknown) => (typeof v === 'string' && v ? v : (typeof v === 'number' ? String(v) : '—'))
    const fields: Array<[string, string]> = [
      ['项目名称', pick(p.name) || `项目 #${p.id}`],
      ['项目编号', pick(p.code)],
      ['状态', projectStatusLabel(pick(p.status)) || '—'],
      ['所属租户', `租户 #${pick(p.tenant_id)}`],
      ['数据来源', '业务项目库（平台权威数据）'],
    ]
    const m = (d as unknown as { metrics?: Record<string, { value: unknown; null_reason?: string | null }> }).metrics
    const mval = (k: string) => {
      const item = m?.[k]
      if (!item || item.value === null || item.value === undefined) return '—'
      return String(item.value)
    }
    const mwhy = (k: string) => m?.[k]?.null_reason || ''
    const signals = (d as unknown as {
      risk_signals?: Array<{ key: string; label: string; value: unknown; note?: string }>
    }).risk_signals || []
    return (
      <Panel title="项目驾驶舱">
        <StatGrid cols={3}>
          {fields.map(([k, v]) => (
            <div key={k} className="kpi">
              <span className="k-label">{k}</span>
              <div className="k-value">{v}</div>
            </div>
          ))}
        </StatGrid>

        {/* REPAIR-25：统一指标（服务端计算，口径随响应返回；null 表示「无法计算」而非 0） */}
        <StatGrid cols={3}>
          <div className="kpi" title={mwhy('completion')}>
            <span className="k-label">完成度</span>
            <div className="k-value">{mval('completion') === '—' ? '—' : `${mval('completion')}%`}</div>
          </div>
          <div className="kpi" title={mwhy('expected_score')}>
            <span className="k-label">预计得分（目标分合计）</span>
            <div className="k-value">{mval('expected_score')}</div>
          </div>
          <div className="kpi" title={mwhy('risk_level')}>
            <span className="k-label">风险等级</span>
            <div className="k-value">{mval('risk_level')}</div>
          </div>
        </StatGrid>
        {/* REPAIR-41 B 类修复：后端已计算 risk_signals，此前 UI 只显示静态占位文案。
            这里展示原始信号事实（非等级），空值显示 — 并保留原因。 */}
        <div data-testid="pd-risk-signals" className="pd-risk-signals">
          <div className="pd-risk-signals-h">风险信号（事实值，非等级）</div>
          <div className="pd-risk-signals-list">
            {signals.length === 0
              ? <span className="pd-risk-signal">暂无信号</span>
              : signals.map((sig) => (
                <span key={sig.key} title={sig.note || ''} className="pd-risk-signal">
                  {sig.label}：
                  <b>{sig.value === null || sig.value === undefined ? '—' : String(sig.value)}</b>
                </span>
              ))}
          </div>
        </div>
        <div className="pd-metrics-note">
          口径：完成度=已完成工作台任务/总任务；预计得分=评分卡目标分合计；
          风险等级：{mwhy('risk_level') || '—'}；统计时间窗={mval('time_window')}。
          {' '}评分项 {Array.isArray(d.scores) ? d.scores.length : 0} 条（来源 {(d as unknown as { scores_source?: string }).scores_source || '—'}）。
        </div>
        <EmptyBlock>
          {d.canonical_note || 'legacy 集合性数据尚未迁移到 canonical 项目。'}
          {' '}项目级作战投影请使用「作战指挥台」。
        </EmptyBlock>
      </Panel>
    )
  }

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
    try {
      await api.update('project', p.id, form)
      notify('项目信息已保存')
      setEditing(null)
      bump()
    } catch (e: unknown) {
      // V1.0-42：写失败必须可见；保持弹窗打开以便修正后重试
      notify(writeFailureMessage('保存项目信息', e), 'err')
    }
  }

  const gotoStage = async (stage: string) => {
    if (stage === p.stage) return
    try {
      await api.update('project', p.id, { stage })
      notify(`项目阶段已推进到「${stage}」`)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('推进项目阶段', e), 'err')
    }
  }

  const saveTask = async (form: UnknownRecord) => {
    const payload: UnknownRecord = { ...form, project_id: Number(id) }
    try {
      if (taskEditing === 'new') {
        await api.create('task', payload)
        notify('任务已新增，项目完成度已重算')
      } else if (taskEditing) {
        await api.update('task', taskEditing.id, payload)
        notify('任务已更新')
      }
      setTaskEditing(null)
      bump()
    } catch (e: unknown) {
      // canonical 靶 409 指引至「作战项目」页；保持弹窗打开以便修正后重试
      notify(writeFailureMessage(taskEditing === 'new' ? '新增任务' : '更新任务', e), 'err')
    }
  }

  const cycleTask = async (t: TaskRow) => {
    const next = TASK_FLOW[(TASK_FLOW.indexOf(t.status) + 1) % TASK_FLOW.length]
    try {
      await api.update('task', t.id, { status: next })
      notify(`「${t.name}」→ ${next}`)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage(`切换「${t.name}」任务状态`, e), 'err')
    }
  }

  const delTask = async (t: TaskRow) => {
    if (!confirmDelete(t.name)) return
    try {
      await api.remove('task', t.id)
      notify('任务已删除')
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('删除任务', e), 'err')
    }
  }

  const saveResult = async (form: UnknownRecord) => {
    try {
      await api.saveResult(p.id, form)
      notify('开标结果已录入，项目状态同步更新')
      setResultOpen(false)
      bump()
    } catch (e: unknown) {
      notify(writeFailureMessage('录入开标结果', e), 'err')
    }
  }

  const loadOpening = async () => {
    try {
      const r = await api.listOpeningRecords(Number(id))
      setOpeningRecords(r.records || [])
      setOpeningStats(r.stats || null)
    } catch (e) {
      notify(`开标结果加载失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const addOpening = async () => {
    const name = openingForm.competitor_name.trim()
    if (!name) { notify('请填写投标单位名称'); return }
    try {
      await api.addOpeningRecord(Number(id), {
        competitor_name: name,
        quote_amount: openingForm.quote_amount === '' ? null : Number(openingForm.quote_amount),
        ranking: openingForm.ranking === '' ? null : Number(openingForm.ranking),
        is_self: openingForm.is_self,
        remark: openingForm.remark.trim() || null,
      })
      setOpeningForm({ competitor_name: '', quote_amount: '', ranking: '', is_self: false, remark: '' })
      notify('已登记')
      await loadOpening()
    } catch (e) {
      notify(`登记失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const delOpening = async (rec: OpeningRecord) => {
    if (!window.confirm(`删除「${rec.competitor_name}」的开标记录？`)) return
    try {
      await api.deleteOpeningRecord(Number(id), rec.id)
      await loadOpening()
    } catch (e) {
      notify(`删除失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  return (
    <>
      <div className="proj-hero pd-mb2">
        <div className="p-title">{p.name}</div>
        <div className="p-meta">
          <span>🏢 招标单位：{p.tenderer}</span>
          <span>🤝 代理机构：{p.agency}</span>
          <span>💰 项目预算：¥ {p.budget} 万元</span>
          <span>📋 项目编号：{p.project_code}</span>
        </div>
        <div className="p-tags">
          <span className="tag pd-bg3">{p.status}</span>
          <span className="tag pd-bg3">负责人：{p.owner}</span>
        </div>
        <div className="deadline">
          <div className="d-num">{p.days_left}<span className="pd-txt4">天</span></div>
          <div className="d-lb">距投标截止 · {p.deadline}</div>
        </div>
        <div className="pd-flex5">
          <button className="btn ghost pd-bg6"  onClick={() => setEditing(p)}>✎ 编辑项目</button>
          <button className="btn ghost pd-bg6"  onClick={() => setResultOpen(true)}>🏁 录入开标结果</button>
        </div>
      </div>

      <div className="panel pd-mb2">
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

      <div className="grid-2 pd-x7">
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
            <div className="pd-flex8">
              <span className="pd-txt9">当前预计总分</span>
              <span className="pd-fw10">{totalScore.toFixed(1)} <span className="pd-txt11">/ 100</span></span>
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

      <div className="panel pd-mb2">
        <div className="panel-h">
          <span className="t">投标任务清单</span>
          <span className="more">完成 {doneTasks}/{d.tasks.length} · 完成度由任务自动汇总</span>
          <button className="btn pd-ml12"  onClick={() => setTaskEditing('new')}>＋ 新增任务</button>
        </div>
        <div className="pd-ox13">
          <table>
            <thead><tr><th>任务名称</th><th>负责人</th><th>截止时间</th><th>状态</th><th className="pd-tc14">操作</th></tr></thead>
            <tbody>
              {d.tasks.map((t) => (
                <tr key={t.id}>
                  <td className="pd-fw15">{t.name}</td>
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
              <div className="progress-line pd-pad16"  key={s.id}>
                <span className="pd-w17">{s.name}</span>
                <div className="bar pd-w18"><i style={{ width: `${s.progress}%` }} /></div>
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
            {/* Phase 29 RC：AI 作战建议暂无正式数据源，不得展示写死的伪造评分/建议。
                接入真实 AI 建议服务前，统一展示「待评估」占位。 */}
            <div className="ai-card"><div className="ai-h"><span className="spark">✦</span>AI 作战建议</div><div className="ai-b">待评估 — AI 建议数据源尚未接入（V1.2 候选），当前不提供固定/伪造评分与建议。</div></div>
          </div>
        </div>
      </div>

      {d.result && (
        <div className="panel pd-mt19">
          <div className="panel-h"><span className="t">🏁 开标结果</span><span className="more" onClick={() => setResultOpen(true)}>编辑结果</span></div>
          <div className="panel-b pd-flex20">
            <span>结果：<Tag tone={d.result.result === '中标' ? 'green' : 'red'}>{d.result.result}</Tag></span>
            <span>名次：第 {d.result.rank} 名</span>
            <span>中标金额：¥ {d.result.bid_amount} 万元</span>
            <span>最终得分：{d.result.score}</span>
            <span>采购单位：{d.result.purchase_unit}</span>
            {d.result.reason && <span className="pd-w21">原因：{d.result.reason}</span>}
          </div>
        </div>
      )}

      <div className="panel pd-mt19">
        <div className="panel-h"><span className="t">项目建设内容概况</span></div>
        <div className="panel-b">
          <div className="pd-mb22"><b>建设内容：</b>{p.description}</div>
          <div><b>建设规模：</b>{p.scale}</div>
        </div>
      </div>

      <div className="pd-mt23">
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

      <Panel title="开标结果登记（竞争对手）">
        {openingRecords.length === 0 ? (
          <EmptyBlock>
            尚未登记开标结果。开标后请登记各投标单位名称与报价，用于后续竞争分析。
          </EmptyBlock>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-gray-500 border-b">
                <th className="py-1">名次</th><th>投标单位</th><th>报价（万元）</th><th>备注</th><th />
              </tr>
            </thead>
            <tbody>
              {openingRecords.map((r) => (
                <tr key={r.id} className="border-b">
                  <td className="py-1">{r.ranking ?? '—'}</td>
                  <td className="font-medium">
                    {r.competitor_name}
                    {r.is_self && <span className="tag ml8">本单位</span>}
                  </td>
                  <td>{r.quote_amount ?? '—'}</td>
                  <td className="text-gray-500">{r.remark || '—'}</td>
                  <td><button className="btn ghost" onClick={() => delOpening(r)}>删除</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {openingStats && openingStats.quote_count > 0 && (
          <div className="pc-row pd-opening-stats pc-mt8">
            <span className="pc-sub">最低报价：{openingStats.min_quote} 万元</span>
            <span className="pc-sub">最高报价：{openingStats.max_quote} 万元</span>
            <span className="pc-sub">平均报价：{openingStats.avg_quote} 万元</span>
            <span className="pc-sub">本单位名次：{openingStats.self_ranking ?? '未登记'}</span>
          </div>
        )}

        <div className="pc-row pd-opening-row pc-mt8">
          <input className="inp" placeholder="投标单位名称"
            value={openingForm.competitor_name}
            onChange={(e) => setOpeningForm((f) => ({ ...f, competitor_name: e.target.value }))} />
          <input className="inp pd-w140" placeholder="报价（万元）" type="number"
            value={openingForm.quote_amount}
            onChange={(e) => setOpeningForm((f) => ({ ...f, quote_amount: e.target.value }))} />
          <input className="inp pd-w100" placeholder="名次" type="number"
            value={openingForm.ranking}
            onChange={(e) => setOpeningForm((f) => ({ ...f, ranking: e.target.value }))} />
          <label className="pc-sub pd-opening-row">
            <input type="checkbox" checked={openingForm.is_self}
              onChange={(e) => setOpeningForm((f) => ({ ...f, is_self: e.target.checked }))} />
            本单位
          </label>
          <input className="inp pd-w160" placeholder="备注（可选）"
            value={openingForm.remark}
            onChange={(e) => setOpeningForm((f) => ({ ...f, remark: e.target.value }))} />
          <button className="btn primary" onClick={addOpening}>登记</button>
        </div>
      </Panel>

      <Panel title="竞争单位分析（跨项目）">
        {!openingAnalysis || !openingAnalysis.has_data ? (
          <EmptyBlock>
            尚未登记开标结果，暂无法进行竞争分析。请先在「开标结果登记」录入各投标单位报价与名次。
          </EmptyBlock>
        ) : (
          <>
            <div className="pd-analysis-self">
              <span className="pd-analysis-chip"><b>参战项目</b>{openingAnalysis.self.participations} 个</span>
              <span className="pd-analysis-chip"><b>中标次数</b>{openingAnalysis.self.wins} 次</span>
              <span className="pd-analysis-chip">
                <b>名次分布</b>
                {Object.entries(openingAnalysis.self.ranking_distribution)
                  .sort((x, y) => Number(x[0]) - Number(y[0]))
                  .map(([rk, n]) => `第${rk}名 ${n} 次`).join('，') || '未登记名次'}
              </span>
              <span className="pd-analysis-chip">
                <b>我方报价区间</b>
                {openingAnalysis.self.quote_range.min === null
                  ? '未登记报价'
                  : `${openingAnalysis.self.quote_range.min} ~ ${openingAnalysis.self.quote_range.max} 万元（平均 ${openingAnalysis.self.quote_range.avg}）`}
              </span>
            </div>
            {openingAnalysis.competitors.length === 0 ? (
              <EmptyBlock>已登记开标结果，但暂无竞争对手数据（当前仅登记了我方）。</EmptyBlock>
            ) : (
              <table className="w-full text-sm pd-analysis-table">
                <thead>
                  <tr className="text-left text-gray-500 border-b">
                    <th className="py-1">投标单位</th>
                    <th>同场次数</th>
                    <th>与我方同场</th>
                    <th>报价区间（万元）</th>
                    <th>平均报价</th>
                    <th>中标次数</th>
                    <th>最好名次</th>
                    <th>平均名次</th>
                    <th>最近出现</th>
                  </tr>
                </thead>
                <tbody>
                  {openingAnalysis.competitors.map((c) => (
                    <tr key={c.name} className="border-b">
                      <td className="py-1 font-medium">{c.name}</td>
                      <td>{c.participations}</td>
                      <td>{c.co_bid_count}</td>
                      <td>{c.quote_count > 0 ? `${c.min_quote} ~ ${c.max_quote}` : '未登记报价'}</td>
                      <td>{c.avg_quote ?? '—'}</td>
                      <td>{c.wins}</td>
                      <td>{c.best_ranking ?? '—'}</td>
                      <td>{c.avg_ranking ?? '—'}</td>
                      <td>{c.last_seen ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="pd-analysis-note">
              仅统计人工登记的开标结果，未登记的数据不做推测；报价单位为万元。
            </div>
          </>
        )}
      </Panel>

      {resultOpen && (
        <FormModal title="录入 / 编辑开标结果" fields={RESULT_FIELDS} initial={d.result || {}}
          onSubmit={saveResult} onClose={() => setResultOpen(false)} width={620}
          submitText="保存结果" />
      )}
    </>
  )
}
