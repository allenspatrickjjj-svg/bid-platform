import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock, type FormField,
} from '../components'
import { api, defaultTenant, type ParseBasicInfoResult, type UnknownRecord } from '../api'
import type { AbolitionCheckOverview, AbolitionCheckTenderSummary } from '../api'

const TENANT = defaultTenant()

const TENDER_FIELDS: FormField[] = [
  { key: 'title', label: '招标项目名称', required: true, placeholder: '如：XX 信息化平台建设项目' },
  { key: 'code', label: '招标编号', placeholder: '如：ZB-2026-001' },
  { key: 'tenderer', label: '招标人（采购单位）', placeholder: '采购单位名称' },
  { key: 'agency', label: '代理机构', placeholder: '招标代理机构' },
  { key: 'budget', label: '预算金额（万元）', type: 'number' },
  { key: 'bid_deadline', label: '投标截止时间', placeholder: 'YYYY-MM-DD HH:mm' },
  { key: 'open_time', label: '开标时间', placeholder: 'YYYY-MM-DD HH:mm' },
]

const STATUS_TONE: Record<string, string> = { draft: 'gray', active: 'blue', closed: 'red' }
const STATUS_LABEL: Record<string, string> = { draft: '草稿', active: '进行中', closed: '已截止' }

interface TenderRow {
  id: number
  title: string
  code?: string
  tenderer?: string
  agency?: string
  budget?: string | number | null
  bid_deadline?: string
  status: string
}

interface TenderSection {
  id: number
  order_index?: number | string
  title?: string
  content?: string
}

interface TenderRequirement {
  id: number
  name?: string
  category?: string
  requirement_type?: string
  content?: string
  source_ref?: string | null
  // Phase 59：废标自查项人工核对状态（仅 disqualification 行可写）
  check_status?: string | null
  checked_by?: string | null
  checked_at?: string | null
}

interface TenderDocument {
  id: number
  title?: string
  file_type?: string
}

interface TenderDetail {
  tender: TenderRow
  sections: TenderSection[]
  requirements: TenderRequirement[]
  documents: TenderDocument[]
}

// Phase 61：废标/否决自查核对状态筛选 + 风险优先排序（只读视图辅助；零新端点、零迁移）。
// 口径与 Phase 60 徽标/汇总条完全一致：不满足 > 未核 > 全清；无自查项（none）不属于
// 任何核对态，仅出现在「全部」——「没有自查项」不等于「核对已清」，不制造虚假安全感。
// 筛选是视图辅助，不隐藏风险：「全部」始终可见全量，且风险行因优先排序恒在最前。
type AbolitionFilter = 'all' | 'unsatisfied' | 'unchecked' | 'clear'
const ABOLISH_FILTER_OPTIONS: { value: AbolitionFilter; label: string; hint: string }[] = [
  { value: 'all', label: '全部', hint: '显示全部招标（按废标/否决自查风险优先排序）' },
  { value: 'unsatisfied', label: '有不满足项', hint: '只看有「不满足」自查项的招标' },
  { value: 'unchecked', label: '有待核对', hint: '只看还有「未核」自查项的招标' },
  { value: 'clear', label: '已全清', hint: '只看自查项全部核对为「满足」的招标' },
]
// 筛选为空时的明确空态（与「列表本身为空」区分：筛选是视图辅助，切回「全部」即可恢复）
const ABOLISH_FILTER_EMPTY: Record<AbolitionFilter, string> = {
  all: '暂无招标项目，点击右上角「新建招标」开始',
  unsatisfied: '当前没有核对为「不满足」的废标/否决自查项（系统仅提示，不自动判定废标）',
  unchecked: '当前没有待核对的招标：所有废标/否决自查项均已人工核对（系统仅提示，不自动判定废标）',
  clear: '当前没有「已全清」的招标：有自查项的招标均还有未核或不满足项',
}
// 严重度（纯函数）：summary 缺失 = 无自查项 = none；与徽标三态同优先级。
const abolishSeverityOf = (s?: AbolitionCheckTenderSummary): string =>
  !s ? 'none' : (s.unsatisfied > 0 ? 'unsatisfied' : (s.unchecked > 0 ? 'unchecked' : 'clear'))
const matchesAbolitionFilter = (severity: string, filter: AbolitionFilter): boolean =>
  filter === 'all' ? true : severity === filter
const ABOLISH_SEVERITY_RANK: Record<string, number> = {
  unsatisfied: 0, unchecked: 1, clear: 2, none: 3,
}
// 风险优先排序（纯函数）：严重度升序，同级保持原列表顺序（稳定排序）；
// 汇总不可用（403 降级）时全为 none，排序退化为原顺序。
function sortTendersByAbolitionRisk<T>(rows: T[], severityOf: (row: T) => string): T[] {
  return rows
    .map((row, index) => ({ row, index, rank: ABOLISH_SEVERITY_RANK[severityOf(row)] ?? 9 }))
    .sort((a, b) => (a.rank - b.rank) || (a.index - b.index))
    .map((x) => x.row)
}

// Phase 62：投标截止倒计时 × 自查核对的临期风险投影（只读视图辅助；零请求零写）。
// days_left / bid_deadline / pressure 均由后端 abolition_check_overview 计算
// （单一真相，与 Tender.bid_deadline 同库口径），前端只做展示派生：
// - 「临期」= days_left ≤ 7（含已过截止）；无截止（None）不预警、不编造天数；
// - 预警/芯片只看「临期 × 仍有未核/不满足项」——已全清的招标不打扰；
// - 倒计时仅作人工把关提示，不触发任何提醒/推送，不自动判定废标。
type AbolitionDeadlineChip = { cls: string; text: string; title: string }
const ABOLISH_DEADLINE_WINDOW_DAYS = 7
// 临期窗口（含已截止）；days_left 为 None（无截止/不可解析）时恒 false
const abolishDeadlineUrgent = (s?: AbolitionCheckTenderSummary): boolean => {
  if (!s || s.days_left == null) return false
  return s.days_left <= ABOLISH_DEADLINE_WINDOW_DAYS
}
// 待办 = 未核 + 不满足（已全清即无待办）
const abolishDeadlinePending = (s: AbolitionCheckTenderSummary): number =>
  s.unchecked + s.unsatisfied
// 徽标旁倒计时芯片（纯展示派生）：仅临期且仍有待办时出现
const abolishDeadlineChip = (s?: AbolitionCheckTenderSummary): AbolitionDeadlineChip | null => {
  if (!s) return null
  const days = s.days_left
  if (days == null || days > ABOLISH_DEADLINE_WINDOW_DAYS) return null
  if (abolishDeadlinePending(s) <= 0) return null
  const cls = days < 0 ? 'is-overdue' : (days <= 3 ? 'is-critical' : 'is-soon')
  const text = days < 0 ? '⏰ 已截止' : (days === 0 ? '⏰ 今天' : `⏰ T-${days}`)
  const title = `投标截止：${s.bid_deadline || '未设置'}；`
    + (days < 0 ? `已过 ${-days} 天` : (days === 0 ? '今天截止' : `还有 ${days} 天`))
    + `；未核 ${s.unchecked} · 不满足 ${s.unsatisfied}（系统仅提示，不自动判定废标）`
  return { cls, text, title }
}
// 明细面板倒计时行文案（纯派生）：无截止/不可解析 → 明示，不编造天数
const abolishDeadlineText = (s: AbolitionCheckTenderSummary): string => {
  if (s.days_left == null) {
    return s.bid_deadline
      ? `⏰ 投标截止时间「${s.bid_deadline}」无法解析，未纳入倒计时`
      : '⏰ 未设置投标截止时间'
  }
  if (s.days_left < 0) return `⏰ 投标截止时间已过 ${-s.days_left} 天`
  if (s.days_left === 0) return '⏰ 今天投标截止'
  return `⏰ 距投标截止还有 ${s.days_left} 天`
}

export default function TenderCenter() {
  const [tenders, setTenders] = useState<TenderRow[] | null>(null)
  const [projects, setProjects] = useState<UnknownRecord[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [detail, setDetail] = useState<TenderDetail | null>(null)
  const [detailId, setDetailId] = useState<number | null>(null)
  // 智能识别：粘贴文本或读文档 → 解析 → 回填新建表单
  const [smartOpen, setSmartOpen] = useState(false)
  const [smartText, setSmartText] = useState('')
  const [smartResult, setSmartResult] = useState<ParseBasicInfoResult | null>(null)
  const [smartInitial, setSmartInitial] = useState<UnknownRecord | null>(null)
  const [sectionForm, setSectionForm] = useState(false)
  const [reqForm, setReqForm] = useState(false)
  const [docForm, setDocForm] = useState(false)
  const [savingCheckId, setSavingCheckId] = useState<number | null>(null)
  const [reloadKey, setReload] = useState(0)
  // Phase 60：废标/否决自查核对状态「招标级」汇总（只读）。403/失败时置 null，
  // 列表本身不受影响（无 tender.read 的成员看不到汇总徽标，属预期降级）。
  const [abolishOverview, setAbolishOverview] = useState<AbolitionCheckOverview | null>(null)
  // Phase 61：按核对状态筛选（默认「全部」）。汇总不可用时筛选条不渲染（无数据可筛）。
  const [abolishFilter, setAbolishFilter] = useState<AbolitionFilter>('all')

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listTenders(TENANT), api.listBidProjects(TENANT)])
      .then(([ts, ps]) => {
        setTenders(ts as unknown as TenderRow[])
        setProjects(ps)
      })
      .catch((e) => { notify((e as Error).message, 'err'); setTenders([]) })
    // Phase 60：汇总独立加载、独立容错——绝不并入上方 Promise.all，
    // 避免无 tender.read 成员的 403 阻断整个招标列表加载。
    api.getAbolitionCheckOverview(TENANT)
      .then((o) => setAbolishOverview(o))
      .catch(() => setAbolishOverview(null))
  }, [reloadKey])

  const loadDetail = useCallback(async (t: TenderRow) => {
    if (detailId === t.id) { setDetailId(null); setDetail(null); return }
    try {
      const [sections, requirements, documents] = await Promise.all([
        api.listTenderSections(t.id, TENANT),
        api.listTenderRequirements(t.id, TENANT),
        api.listTenderDocuments(t.id, TENANT),
      ])
      setDetailId(t.id)
      setDetail({
        tender: t,
        sections: sections as unknown as TenderSection[],
        requirements: requirements as unknown as TenderRequirement[],
        documents: documents as unknown as TenderDocument[],
      })
    } catch (e) { notify((e as Error).message, 'err') }
  }, [detailId])

  if (!tenders) return <LoadingBlock />

  const TENDER_FIELD_MAP: Record<string, string> = {
    name: 'title', project_code: 'code', tenderer: 'tenderer',
    agency: 'agency', budget: 'budget', bid_ceiling: 'budget',
    deadline: 'bid_deadline', open_time: 'open_time',
  }

  const applyParseResult = (r: ParseBasicInfoResult) => {
    const init: UnknownRecord = {}
    for (const [k, v] of Object.entries(r.fields || {})) {
      const target = TENDER_FIELD_MAP[k]
      if (target && !(target in init)) init[target] = v
    }
    return init
  }

  const runTenderParse = async () => {
    if (!smartText.trim()) { notify('请先粘贴招标信息文本'); return }
    try {
      const r: ParseBasicInfoResult = await api.parseProjectBasicInfo(smartText)
      setSmartResult(r)
      if (r.ok) {
        setSmartInitial(applyParseResult(r))
        notify(`已识别 ${Object.keys(r.fields).length} 个字段，请核对后创建`)
      } else {
        notify(r.message || '未能识别出字段')
      }
    } catch (e) {
      notify(`解析失败：${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const useSmartInitial = () => {
    if (!smartInitial) return
    setShowAdd(true)
    setSmartOpen(false)
    setSmartText('')
    setSmartResult(null)
  }

  const createTender = async (form: UnknownRecord) => {
    const payload: UnknownRecord = { ...form, budget: (form.budget as string) === '' ? null : form.budget }
    await api.createTender(TENANT, payload)
    setShowAdd(false)
    notify('招标已创建')
    reload()
  }

  const addSection = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderSection(detailId, { title: form.title as string, order_index: Number(form.order_index) || 0, content: form.content as string })
    notify('章节已新增'); refreshDetail()
  }
  const addRequirement = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderRequirement(detailId, { name: form.name as string, category: form.category as string, requirement_type: form.requirement_type as string, content: form.content as string })
    notify('要求已新增'); refreshDetail()
  }
  // Phase 59：人工逐条核对废标/否决自查项。状态只能由人工在此设置；
  // 后端仅接受 disqualification 行、核对人与时间均由服务端派生，前端不传。
  const setAbolishCheck = async (r: TenderRequirement, checkStatus: string) => {
    if (detailId == null || r.id == null) return
    if ((r.check_status || 'unchecked') === checkStatus) return
    setSavingCheckId(r.id)
    try {
      await api.setTenderRequirementCheck(detailId, r.id, checkStatus)
      notify('核对状态已更新'); await refreshDetail()
      // Phase 60：同步刷新列表级核对汇总徽标（独立容错，不阻塞主流程）
      api.getAbolitionCheckOverview(TENANT)
        .then(setAbolishOverview)
        .catch(() => { /* 汇总不可用不影响明细核对结果 */ })
    } catch (e) {
      notify((e as Error).message, 'err')
    } finally {
      setSavingCheckId(null)
    }
  }
  const addDocument = async (form: UnknownRecord) => {
    if (detailId == null) return
    await api.createTenderDocument(detailId, { title: form.title as string, file_type: form.file_type as string, content: form.content as string })
    notify('文档已登记'); refreshDetail()
  }
  const refreshDetail = async () => {
    if (detailId == null) return
    const [sections, requirements, documents] = await Promise.all([
      api.listTenderSections(detailId, TENANT),
      api.listTenderRequirements(detailId, TENANT),
      api.listTenderDocuments(detailId, TENANT),
    ])
    const t = tenders.find((x) => x.id === detailId)
    if (!t) return
    setDetail({
      tender: t,
      sections: sections as unknown as TenderSection[],
      requirements: requirements as unknown as TenderRequirement[],
      documents: documents as unknown as TenderDocument[],
    })
  }

  const activeCount = tenders.filter((t) => t.status === 'active' || t.status === 'draft').length

  // Phase 58：废标/否决条款（category=disqualification）是投标前自查清单，
  // 与普通招标要求语义不同 —— 单独成区、红色中文警示，不混入通用要求表，也不自动判定废标。
  const abolishItems = detail
    ? detail.requirements.filter((r) => r.category === 'disqualification')
    : []
  const normalRequirements = detail
    ? detail.requirements.filter((r) => r.category !== 'disqualification')
    : []
  const CATEGORY_LABEL: Record<string, string> = {
    technical: '技术', business: '商务', qualification: '资格', price: '价格',
  }
  const REQ_TYPE_LABEL: Record<string, string> = { must: '强制', should: '应当', optional: '可选' }
  // Phase 59：废标自查核对进度（满足/不满足/未核）。未决=未核；存在「不满足」
  // 时红色强提醒。仅为人工核对进度提示，不据此自动判定废标。
  const abolishSatisfied = abolishItems.filter((r) => r.check_status === 'satisfied').length
  const abolishUnsatisfied = abolishItems.filter((r) => r.check_status === 'unsatisfied').length
  const abolishPending = abolishItems.length - abolishSatisfied - abolishUnsatisfied
  const CHECK_STATUS_LABEL: Record<string, string> = {
    unchecked: '未核', satisfied: '满足', unsatisfied: '不满足',
  }
  const CHECK_STATUS_TONE: Record<string, string> = {
    unchecked: 'gray', satisfied: 'green', unsatisfied: 'red',
  }
  const normCheck = (s?: string | null) =>
    (s === 'satisfied' || s === 'unsatisfied') ? s : 'unchecked'

  // Phase 60：列表级核对汇总辅助（只读）。无自查项的招标无徽标；
  // 徽标仅作人工把关提示，不自动判定废标。
  const abolishSummaryOf = (tenderId: number): AbolitionCheckTenderSummary | undefined =>
    abolishOverview?.tenders.find((x) => x.tender_id === tenderId)
  const abolishBadgeTone = (s: AbolitionCheckTenderSummary) =>
    s.unsatisfied > 0 ? 'is-risk' : (s.unchecked > 0 ? 'is-pending' : 'is-clear')
  const abolishBadgeTitle = (s: AbolitionCheckTenderSummary) =>
    `废标/否决自查共 ${s.total} 条：满足 ${s.satisfied} · 不满足 ${s.unsatisfied} · 未核 ${s.unchecked}`
    + (s.last_checked_at ? `；最近核对 ${s.last_checked_at}` : '')
    + '（系统仅提示，不自动判定废标）'
  // Phase 60：列表级汇总提示条。totals.total=0 不显示——「没有自查项」
  // 不等于「核对已清」，不制造虚假的安全感。严重度：不满足 > 未核 > 全清。
  let abolishBanner: { cls: string; text: string } | null = null
  if (abolishOverview && abolishOverview.totals.total > 0) {
    const tt = abolishOverview.totals
    if (tt.unsatisfied > 0) {
      abolishBanner = {
        cls: 'is-risk',
        text: `⛔ 废标/否决自查共 ${tt.total} 条，其中 ${tt.unsatisfied} 条核对为「不满足」，存在废标/否决风险，请重点处置（系统仅提示，不自动判定废标）。`,
      }
    } else if (tt.unchecked > 0) {
      abolishBanner = {
        cls: 'is-pending',
        text: `⚠️ 废标/否决自查共 ${tt.total} 条，还有 ${tt.unchecked} 条尚未核对，请在投标前逐条核对完毕（系统仅提示，不自动判定废标）。`,
      }
    } else {
      abolishBanner = {
        cls: 'is-clear',
        text: `✅ 全部 ${tt.total} 条废标/否决自查项均已人工核对且满足。系统仅作提示，不自动判定废标。`,
      }
    }
  }

  // Phase 62：临期预警条（列表级）。条件：截止 ≤7 天（含已过）且仍有未核/不满足项。
  // 有已过截止 → is-risk（红）；仅临期 → is-pending（黄）。不隐藏、不自动判定。
  let abolishDeadlineBanner: { cls: string; text: string } | null = null
  if (abolishOverview) {
    const urgent = abolishOverview.tenders.filter((s) => {
      const days = s.days_left
      return days != null && days <= ABOLISH_DEADLINE_WINDOW_DAYS
        && abolishDeadlinePending(s) > 0
    })
    if (urgent.length > 0) {
      const overdue = urgent.filter((s) => (s.days_left ?? 0) < 0)
      if (overdue.length > 0) {
        abolishDeadlineBanner = {
          cls: 'is-risk',
          text: `⏰ ${urgent.length} 个招标临近或已过投标截止时间，其中 ${overdue.length} 个已过截止，废标/否决自查仍未核对完毕，请立即人工复核确认（系统仅提示，不自动判定废标）。`,
        }
      } else {
        abolishDeadlineBanner = {
          cls: 'is-pending',
          text: `⏰ ${urgent.length} 个招标将在 7 天内投标截止，废标/否决自查尚未全部核对完毕，请抓紧逐条核对（系统仅提示，不自动判定废标）。`,
        }
      }
    }
  }

  // Phase 62：明细自查面板倒计时行（只读派生；汇总不可用时降级为不显示，
  // 明细核对功能不受影响）
  const abolishDeadlineRow = (() => {
    if (!detail) return null
    const s = abolishSummaryOf(detail.tender.id)
    if (!s) return null
    return {
      urgent: abolishDeadlineUrgent(s) && abolishDeadlinePending(s) > 0,
      text: abolishDeadlineText(s),
    }
  })()

  // Phase 61：按核对状态筛选 + 风险优先排序（纯函数；计数基于全量列表，
  // 与徽标/汇总条同口径——severity 缺失（无自查项）只计入「全部」）。
  const abolishSeverity = (t: TenderRow) => abolishSeverityOf(abolishSummaryOf(t.id))
  // 类名经辅助函数生成（勿改为模板字符串直接内联 className——design-system
  // 守卫的类名收集正则会被 `${}` 内的引号截断，误报「类未定义」）。
  const abolishFilterBtnCls = (active: boolean) => `tc-abol-filter${active ? ' is-active' : ''}`
  // Phase 62 类名同走辅助函数（动态修饰类）
  const abolishDeadlineBannerCls = (cls: string) => `tc-abol-deadline ${cls}`
  const abolishDeadlineChipCls = (cls: string) => `tc-abol-dl ${cls}`
  const abolishDeadlineRowCls = (urgent: boolean) => `tc-abol-deadline-row${urgent ? ' is-urgent' : ''}`
  const abolishCountOf = (f: AbolitionFilter) =>
    tenders.filter((t) => matchesAbolitionFilter(abolishSeverity(t), f)).length
  const visibleTenders = sortTendersByAbolitionRisk(
    tenders.filter((t) => matchesAbolitionFilter(abolishSeverity(t), abolishFilter)),
    abolishSeverity,
  )

  return (
    <>
      <PageTitle
        title="📄 招标作战中心"
        sub="招标项目建档：章节 / 资格与技术要求 / 招标文档，租户隔离；为评分拆解与方案编制提供输入"
        extra={<>
          <button className="btn" onClick={() => setSmartOpen(true)}>智能识别新建</button>
          <AddButton onClick={() => setShowAdd(true)}>＋ 新建招标</AddButton>
        </>}
      />

      <StatGrid cols={4}>
        <StatCard label="招标项目" value={tenders.length} icon="📄" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中/草稿" value={activeCount} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="作战项目" value={projects.length} icon="📁" bg="var(--ic-green)" tone="down" />
        <StatCard label="总预算（万）" value={tenders.reduce((s, t) => s + (Number(t.budget) || 0), 0)} icon="💰" bg="var(--ic-amber)" tone="warn" />
      </StatGrid>

      <Panel title="招标项目列表">
        {abolishBanner && (
          <div className={`tc-abol-summary ${abolishBanner.cls}`}>{abolishBanner.text}</div>
        )}
        {/* Phase 62：临期预警条（截止 ≤7 天含已过 × 仍有未核/不满足）。
            仅作人工把关提示，不触发任何提醒/推送，不自动判定废标。 */}
        {abolishDeadlineBanner && (
          <div className={abolishDeadlineBannerCls(abolishDeadlineBanner.cls)}>
            {abolishDeadlineBanner.text}
          </div>
        )}
        {/* Phase 61：按核对状态筛选（只读视图辅助）。仅汇总可用时渲染；
            计数实时反映当前列表，点击即筛，不发起任何请求。 */}
        {abolishOverview && (
          <div className="tc-abol-filters" role="group" aria-label="按废标自查核对状态筛选">
            <span className="tc-abol-filters-label">核对状态筛选：</span>
            {ABOLISH_FILTER_OPTIONS.map((opt) => {
              const active = abolishFilter === opt.value
              return (
                <button key={opt.value} type="button"
                  className={abolishFilterBtnCls(active)}
                  aria-pressed={active}
                  title={opt.hint}
                  onClick={() => setAbolishFilter(opt.value)}>
                  {opt.label}（{abolishCountOf(opt.value)}）
                </button>
              )
            })}
          </div>
        )}
        <div className="tc-scroll">
          <table>
            <thead>
              <tr><th>招标名称</th><th>编号</th><th>招标人</th><th>代理机构</th><th>预算(万)</th><th>截止时间</th><th>状态</th><th>废标自查</th><th>详情</th></tr>
            </thead>
            <tbody>
              {visibleTenders.length === 0 && (
                <tr><td colSpan={9} className="tc-empty">
                  {tenders.length === 0 ? ABOLISH_FILTER_EMPTY.all : ABOLISH_FILTER_EMPTY[abolishFilter]}
                </td></tr>
              )}
              {visibleTenders.map((t) => {
                const abol = abolishSummaryOf(t.id)
                const dlChip = abolishDeadlineChip(abol)
                return (
                <tr key={t.id}>
                  <td className="tc-strong">{t.title}</td>
                  <td>{t.code || '—'}</td>
                  <td>{t.tenderer || '—'}</td>
                  <td>{t.agency || '—'}</td>
                  <td>{t.budget ?? '—'}</td>
                  <td className="tc-muted">{t.bid_deadline || '—'}</td>
                  <td><Tag tone={STATUS_TONE[t.status] || 'gray'}>{STATUS_LABEL[t.status] || t.status}</Tag></td>
                  <td>
                    {abol ? (
                      <>
                        <button type="button"
                          className={`tc-abol-badge ${abolishBadgeTone(abol)}`}
                          title={abolishBadgeTitle(abol)}
                          onClick={() => loadDetail(t)}>
                          核 {abol.satisfied}/{abol.total}
                        </button>
                        {/* Phase 62：徽标旁倒计时芯片（仅临期且仍有待办） */}
                        {dlChip && (
                          <span className={abolishDeadlineChipCls(dlChip.cls)}
                            title={dlChip.title}>{dlChip.text}</span>
                        )}
                      </>
                    ) : <span className="tc-muted">—</span>}
                  </td>
                  <td>
                    <button className="btn ghost tc-btn-sm"
                      onClick={() => loadDetail(t)}>
                      {detailId === t.id ? '收起' : '查看'}
                    </button>
                  </td>
                </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Panel>

      {detail && (
        <>
          <Panel
            title={`章节结构（${detail.sections.length}）`}
            extra={<AddButton onClick={() => setSectionForm(true)}>＋ 章节</AddButton>}
          >
            {detail.sections.length === 0 && <EmptyBlock>暂无章节</EmptyBlock>}
            {detail.sections.map((s) => (
              <div key={s.id} className="tc-row-sep">
                <strong>{s.order_index ? `${s.order_index}. ` : ''}{s.title}</strong>
                {s.content && <div className="tc-sub">{s.content}</div>}
              </div>
            ))}
            {sectionForm && (
              <FormModal title="新增招标章节" width={560}
                fields={[
                  { key: 'title', label: '章节标题', required: true },
                  { key: 'order_index', label: '章节序号', type: 'number' },
                  { key: 'content', label: '内容摘要', type: 'textarea' },
                ]}
                onClose={() => setSectionForm(false)} onSubmit={addSection} />
            )}
          </Panel>

          {abolishItems.length > 0 && (
            <Panel
              className="tc-abol-panel"
              title={`⚠️ 废标/否决条款自查（${abolishItems.length}）`}
            >
              <p className="tc-abol-note">
                以下条款来自招标文件解析，是投标前需逐条人工核对的废标/否决风险点。
                本清单仅用于自查提醒，<b>不会自动判定废标或否决投标</b>；请结合原文与实际投标方案核对，
                核对状态只能由人工设置。
              </p>
              <div className="tc-abol-progress">
                核对进度：满足 {abolishSatisfied} · 不满足 {abolishUnsatisfied} · 未核 {abolishPending}
                （共 {abolishItems.length} 条）
              </div>
              {/* Phase 62：投标截止倒计时行（只读派生；临期且未清时红色强调） */}
              {abolishDeadlineRow && (
                <div className={abolishDeadlineRowCls(abolishDeadlineRow.urgent)}>
                  {abolishDeadlineRow.text}
                </div>
              )}
              {abolishPending > 0 && (
                <div className="tc-abol-pending">
                  ⚠️ 还有 {abolishPending} 条废标/否决条款尚未核对，请在投标前逐条核对完毕。
                </div>
              )}
              {abolishUnsatisfied > 0 && (
                <div className="tc-abol-risk">
                  ⛔ 有 {abolishUnsatisfied} 条核对为「不满足」，存在废标/否决风险，请重点处置
                  （系统仅提示，不自动判定废标）。
                </div>
              )}
              {abolishItems.map((r) => {
                const st = normCheck(r.check_status)
                const checkedMeta = [r.checked_by, r.checked_at].filter(Boolean).join(' · ')
                return (
                  <div key={r.id} className="tc-abol-item">
                    <div className="tc-abol-meta">
                      <span className="tc-abol-name">⚠️ {r.name}</span>
                      <Tag tone="red">{r.requirement_type === 'must' ? '强制条款' : (REQ_TYPE_LABEL[r.requirement_type || ''] || '条款')}</Tag>
                      <Tag tone={CHECK_STATUS_TONE[st]}>{CHECK_STATUS_LABEL[st]}</Tag>
                      {checkedMeta && <span className="tc-abol-who">核对：{checkedMeta}</span>}
                    </div>
                    {r.content && <div className="tc-abol-content">{r.content}</div>}
                    {r.source_ref && <div className="tc-abol-src">来源：{r.source_ref}</div>}
                    <div className="tc-abol-controls">
                      <span className="tc-abol-ctl-label">人工核对：</span>
                      {(['satisfied', 'unsatisfied', 'unchecked'] as const).map((opt) => (
                        <button
                          type="button"
                          key={opt}
                          className="tc-check-btn"
                          aria-pressed={st === opt}
                          disabled={savingCheckId === r.id}
                          onClick={() => setAbolishCheck(r, opt)}
                        >
                          {opt === 'unchecked' ? '置为未核' : CHECK_STATUS_LABEL[opt]}
                        </button>
                      ))}
                    </div>
                  </div>
                )
              })}
            </Panel>
          )}

          <Panel
            title={`招标要求（${normalRequirements.length}）`}
            extra={<AddButton onClick={() => setReqForm(true)}>＋ 要求</AddButton>}
          >
            {normalRequirements.length === 0 && <EmptyBlock>暂无要求</EmptyBlock>}
            <div className="tc-scroll">
              <table>
                <thead><tr><th>要求名称</th><th>类别</th><th>类型</th><th>内容</th></tr></thead>
                <tbody>
                  {normalRequirements.map((r) => (
                    <tr key={r.id}>
                      <td className="tc-strong">{r.name}</td>
                      <td><Tag tone="blue">{CATEGORY_LABEL[r.category || ''] || r.category}</Tag></td>
                      <td><Tag tone={r.requirement_type === 'must' ? 'red' : 'amber'}>{REQ_TYPE_LABEL[r.requirement_type || ''] || (r.requirement_type === 'bonus' ? '加分' : r.requirement_type)}</Tag></td>
                      <td className="tc-muted-clip">{r.content || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {reqForm && (
              <FormModal title="新增招标要求" width={560}
                fields={[
                  { key: 'name', label: '要求名称', required: true },
                  { key: 'category', label: '类别', type: 'select', options: ['technical', 'business', 'qualification', 'price'], default: 'technical' },
                  { key: 'requirement_type', label: '要求类型', type: 'select', options: ['must', 'bonus'], default: 'must' },
                  { key: 'content', label: '要求内容', type: 'textarea' },
                ]}
                onClose={() => setReqForm(false)} onSubmit={addRequirement} />
            )}
          </Panel>

          <Panel
            title={`招标文档（${detail.documents.length}）`}
            extra={<AddButton onClick={() => setDocForm(true)}>＋ 文档</AddButton>}
          >
            {detail.documents.length === 0 && <EmptyBlock>暂无文档</EmptyBlock>}
            {detail.documents.map((d) => (
              <div key={d.id} className="tc-row-sep-sm">
                <strong>📎 {d.title}</strong> <Tag tone="gray">{d.file_type}</Tag>
              </div>
            ))}
            {docForm && (
              <FormModal title="登记招标文档" width={560}
                fields={[
                  { key: 'title', label: '文档标题', required: true },
                  { key: 'file_type', label: '文件类型', type: 'select', options: ['pdf', 'docx', 'doc', 'xlsx', 'other'], default: 'pdf' },
                  { key: 'content', label: '备注 / 摘要', type: 'textarea' },
                ]}
                onClose={() => setDocForm(false)} onSubmit={addDocument} />
            )}
          </Panel>
        </>
      )}

      {showAdd && (
        <>
        <FormModal title="新建招标项目" fields={TENDER_FIELDS}
          initial={smartInitial || {}}
          onClose={() => { setShowAdd(false); setSmartInitial(null) }}
          onSubmit={createTender} submitText="创建招标" />
        {smartOpen && (
          <div className="pc-modal-mask"
            onClick={() => { setSmartOpen(false); setSmartText(''); setSmartResult(null) }}>
            <div className="panel pc-modal" onClick={(e) => e.stopPropagation()}>
              <div className="panel-h"><span className="t">智能识别 · 新建招标项目</span></div>
              <div className="panel-b">
                <div className="pc-sub pc-mb8">
                  把招标公告里的零散信息整段粘贴进来，平台自动识别名称、编号、
                  招标人、代理机构、预算/拦标价、时间等字段。
                  <b>只识别文本中真实出现的内容</b>，识别不到的请手工补充。
                </div>
                <textarea className="inp pc-ta" rows={8}
                  placeholder={'例如：\n项目名称：某市智慧城市政务云平台建设项目\n项目编号：ZB-2026-0731\n招标人：某市大数据管理局\n代理机构：某招标有限责任公司\n开标时间：2026年8月15日 09:30\n最高限价：1280万元'}
                  value={smartText}
                  onChange={(e) => setSmartText(e.target.value)} />
                <div className="pc-row pc-mt8">
                  <button className="btn primary" onClick={runTenderParse}>开始识别</button>
                  <button className="btn ghost" onClick={() => { setSmartOpen(false); setSmartText(''); setSmartResult(null) }}>取消</button>
                </div>
                {smartResult && smartResult.ok && (
                  <table className="w-full text-sm pc-mt8">
                    <thead><tr className="text-left text-gray-500 border-b">
                      <th className="py-1">字段</th><th>识别结果</th><th>原文依据</th>
                    </tr></thead>
                    <tbody>
                      {Object.entries(smartResult.fields).map(([k, v]) => (
                        <tr key={k} className="border-b">
                          <td className="py-1">{(TENDER_FIELDS.find((f) => f.key === (TENDER_FIELD_MAP[k] || k))?.label) || k}</td>
                          <td>{String(v)}</td>
                          <td className="text-gray-500 text-xs">{smartResult.evidence[k] || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {smartResult && smartResult.ok && (
                  <div className="pc-row pc-mt8">
                    <button className="btn primary" onClick={useSmartInitial}>带入新建表单</button>
                  </div>
                )}
                {smartResult && !smartResult.ok && (
                  <div className="pc-sub2 pc-mt12">{smartResult.message || '未能识别'}</div>
                )}
              </div>
            </div>
          </div>
        )}
        </>
      )}
    </>
  )
}
