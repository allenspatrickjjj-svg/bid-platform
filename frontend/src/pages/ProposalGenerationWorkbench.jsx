import React, { useState, useEffect, useCallback } from 'react'
import {
  FileText, Layers, GitBranch, Shield, ShieldCheck, CheckCircle, XCircle,
  RefreshCw, AlertTriangle, Eye, Download, Package, BookOpen, Clock, ListChecks,
} from 'lucide-react'
import { api } from '../api.js'
import { notify } from '../components.jsx'

/**
 * Proposal Generation Workbench — /proposal-generation
 *
 * TASK-AI-BID-006 第四阶段前端工作台，覆盖 9 个区块：
 *   1. 计划创建与列表         — 创建/选择生成计划（internal/external/mixed）
 *   2. 招标要求与评分项       — 只读上下文（Requirement / ScoreItem）
 *   3. 章节规划               — 8 章节类型 + 执行模式
 *   4. 生成状态               — 章节状态机实时展示 + 内部/外部执行/推进
 *   5. 来源引用               — citation trace（知识资产/招标文档/外部草稿）
 *   6. Validation Findings    — 验证发现
 *   7. Human Review           — 章节人工审核（接受/拒绝，职责分离）
 *   8. Draft Preview          — 组装草稿预览 + Version History
 *   9. Quality Gate           — 质量门禁聚合（缺失/冲突/低置信度/阻断）
 *
 * 红线条例（前端同步遵守，绝不自行裁决）：
 *   - AI 推荐 ≠ 已批准：Human Review 必须人工显式操作（window.prompt）
 *   - 仅生成 Draft：组装结果恒 HUMAN_REVIEW_REQUIRED，绝不写 SolutionContent.final
 *   - 权限/状态机/审批有效性一律由服务端判定，前端只发请求不裁决
 */

const SECTION_TITLES = {
  PROJECT_UNDERSTANDING: '项目理解',
  TECHNICAL_SOLUTION: '技术方案',
  IMPLEMENTATION_PLAN: '实施计划',
  PERSONNEL_ORGANIZATION: '人员组织',
  SERVICE_ASSURANCE: '服务保障',
  RISK_CONTROL: '风险控制',
  COMMERCIAL_RESPONSE: '商务响应',
  SCORING_CRITERIA_RESPONSE: '评分项响应',
}

const STATUS_LABELS = {
  PENDING: '待展开', READY: '已就绪', WAITING_HUMAN_APPROVAL: '待人工审批',
  QUEUED: '已排队', GENERATING: '生成中', GENERATED: '已生成',
  VALIDATING: '校验中', WAITING_HUMAN_REVIEW: '待人工审核',
  ACCEPTED: '已接受', REJECTED: '已拒绝', ASSEMBLED: '已组装',
  FAILED: '失败', TIMED_OUT: '超时', CANCELLED: '已取消',
}

const STATUS_COLORS = {
  PENDING: 'bg-gray-100 text-gray-700', READY: 'bg-blue-100 text-blue-800',
  WAITING_HUMAN_APPROVAL: 'bg-amber-100 text-amber-800',
  QUEUED: 'bg-indigo-100 text-indigo-800', GENERATING: 'bg-cyan-100 text-cyan-800',
  GENERATED: 'bg-cyan-100 text-cyan-800', VALIDATING: 'bg-violet-100 text-violet-800',
  WAITING_HUMAN_REVIEW: 'bg-amber-100 text-amber-800',
  ACCEPTED: 'bg-emerald-100 text-emerald-800', REJECTED: 'bg-rose-100 text-rose-800',
  ASSEMBLED: 'bg-emerald-100 text-emerald-800', FAILED: 'bg-rose-100 text-rose-800',
  TIMED_OUT: 'bg-rose-100 text-rose-800', CANCELLED: 'bg-gray-200 text-gray-700',
}

const EXECUTABLE = ['READY']
const REVIEWABLE = ['WAITING_HUMAN_REVIEW']
const RETRYABLE = ['FAILED', 'TIMED_OUT']

function StatusTag({ status }) {
  const cls = STATUS_COLORS[status] || 'bg-gray-100 text-gray-700'
  return (
    <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${cls}`}>
      {STATUS_LABELS[status] || status}
    </span>
  )
}

function Panel({ title, icon: Icon, children, actions }) {
  return (
    <section className="bg-white rounded-lg shadow-sm border border-gray-200 mb-4">
      <header className="flex items-center justify-between px-4 py-3 border-b border-gray-100">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-800">
          {Icon && <Icon size={16} className="text-indigo-600" />}
          {title}
        </h2>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}

function EmptyBlock({ text }) {
  return <div className="text-sm text-gray-400 py-6 text-center">{text}</div>
}

function KV({ k, v }) {
  return (
    <div className="flex gap-2 text-sm py-1">
      <span className="text-gray-500 w-32 shrink-0">{k}</span>
      <span className="text-gray-800 break-all">{v ?? '—'}</span>
    </div>
  )
}

export default function ProposalGenerationWorkbench() {
  const [plans, setPlans] = useState([])
  const [selectedPlanId, setSelectedPlanId] = useState(null)
  const [plan, setPlan] = useState(null)
  const [planStatus, setPlanStatus] = useState(null)
  const [context, setContext] = useState(null)
  const [quality, setQuality] = useState(null)
  const [preview, setPreview] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [newPlan, setNewPlan] = useState({ bid_id: '', generation_strategy: 'mixed', solution_id: '' })

  // ---- 数据加载 ----
  const loadPlans = useCallback(async () => {
    try {
      const data = await api.pgListPlans()
      setPlans(Array.isArray(data) ? data : [])
    } catch (e) {
      setPlans([])
    }
  }, [])

  const loadPlanDetail = useCallback(async (planId) => {
    if (!planId) return
    setLoading(true)
    setError('')
    try {
      const [p, s, c] = await Promise.all([
        api.pgGetPlan(planId),
        api.pgPlanStatus(planId).catch(() => null),
        api.pgPlanContext(planId).catch(() => null),
      ])
      setPlan(p)
      setPlanStatus(s)
      setContext(c)
      setQuality(null)
      setPreview(null)
    } catch (e) {
      setError(e.message || '计划加载失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadPlans() }, [loadPlans])
  useEffect(() => { if (selectedPlanId) loadPlanDetail(selectedPlanId) }, [selectedPlanId, loadPlanDetail])
  useEffect(() => { if (selectedPlanId) loadOutlines() }, [selectedPlanId])

  const refresh = () => {
    if (selectedPlanId) loadPlanDetail(selectedPlanId)
    loadPlans()
  }

  // ---- 计划操作 ----
  const createPlan = async () => {
    if (!newPlan.bid_id) { setError('请输入 bid_id'); return }
    try {
      const r = await api.pgCreatePlan({
        bid_id: Number(newPlan.bid_id),
        generation_strategy: newPlan.generation_strategy,
        solution_id: newPlan.solution_id ? Number(newPlan.solution_id) : null,
      })
      setNotice(r.idempotent ? '已存在同输入计划（幂等复用）' : '计划已创建')
      setNewPlan({ bid_id: '', generation_strategy: 'mixed', solution_id: '' })
      loadPlans()
      if (r.plan_id) setSelectedPlanId(r.plan_id)
    } catch (e) {
      setError(e.message || '创建失败')
    }
  }

  const generateSections = async () => {
    try {
      const r = await api.pgGenerateSections(selectedPlanId)
      setNotice(`章节任务已展开（新建 ${r.created?.length || 0}，复用 ${r.existing?.length || 0}）`)
      refresh()
    } catch (e) { setError(e.message || '展开失败') }
  }

  const runQuality = async () => {
    try {
      const r = await api.pgPlanQuality(selectedPlanId)
      setQuality(r)
      setNotice(r.passed ? '质量门禁通过（无严重阻断）' : '质量门禁存在阻断项，需人工处理')
    } catch (e) { setError(e.message || '质量门禁失败') }
  }

  const assemble = async () => {
    if (!window.confirm('确认组装已接受章节为草稿？（仅写 ai_draft，恒 HUMAN_REVIEW_REQUIRED，不写 final）')) return
    try {
      const r = await api.pgAssemble(selectedPlanId)
      setNotice(`组装完成：已组装 ${r.assembled?.length || 0}，缺失 ${r.missing_sections?.length || 0}，冲突 ${r.conflicting_sections?.length || 0}`)
      refresh()
      loadPreview()
    } catch (e) { setError(e.message || '组装失败') }
  }

  const loadPreview = async () => {
    try {
      const r = await api.pgDraftPreview(selectedPlanId)
      setPreview(r)
    } catch (e) { setError(e.message || '草稿预览失败') }
  }

  // ---- 章节操作（服务端裁决，前端只发请求）----
  const openTaskPackage = async (st) => {
    setPkgLoading(true)
    try {
      const pkg = await api.pgTaskPackage(st.section_task_id)
      setTaskPkg({ ...pkg, _title: SECTION_TITLES[st.section_type] || st.section_type })
    } catch (e) {
      notify(`任务包加载失败：${e?.message || e}`)
    } finally {
      setPkgLoading(false)
    }
  }

  const copyPrompt = () => {
    if (!taskPkg?.prompt) return
    navigator.clipboard?.writeText(taskPkg.prompt)
      .then(() => notify('提示词已复制到剪贴板，可粘贴到任意执行端'))
      .catch(() => notify('复制失败，请手动选择文本复制'))
  }

  const submitExternalResult = async (st) => {
    if (!pasteText.trim()) { notify('请先粘贴外部执行端生成的正文'); return }
    try {
      const r = await api.pgSubmitExternalResult(st.section_task_id, pasteText,
        pasteExecutor, '')
      notify(`已回传（${r.content_len} 字），进入人工审核；接受后才形成正式版本`)
      setPasteFor(null); setPasteText('')
      await loadStatus()
    } catch (e) {
      notify(`回传失败：${e?.message || e}`)
    }
  }

  const loadOutlines = async () => {
    if (!selectedPlanId) return
    try {
      const r = await api.pgListOutlines(selectedPlanId)
      setOutlines(r.outlines || [])
    } catch { setOutlines([]) }
  }

  const generateOutlines = async (useLlm = false) => {
    if (!selectedPlanId) return
    try {
      const r = await api.pgGenerateOutlines(selectedPlanId, useLlm, outlineContext)
      const n = r.generated?.length || 0
      const fell = (r.generated || []).filter((g) => g.fallback_reason).length
      let msg = `已生成 ${n} 个章节的编写思路与大纲（未确认草稿，请核对后确认）`
      if (useLlm && fell > 0) msg += `；其中 ${fell} 个因大模型不可用已回退规则生成`
      notify(msg)
      await loadOutlines()
    } catch (e) {
      notify(`生成失败：${e?.message || e}`)
    }
  }

  const saveOutline = async (row, confirm) => {
    try {
      await api.pgSaveOutline(selectedPlanId, row.section_type, {
        thinking: row.thinking, outline: row.outline, confirm,
      })
      notify(confirm ? '已确认，将作为执行端编写依据' : '已保存（未确认）')
      setOutlineEditing(null)
      await loadOutlines()
    } catch (e) {
      notify(`保存失败：${e?.message || e}`)
    }
  }

  const execInternal = async (st) => {
    const instruction = window.prompt(`内部执行章节「${SECTION_TITLES[st.section_type] || st.section_type}」\n请输入生成指令：`) || ''
    try {
      await api.pgExecuteInternal(st.section_task_id, instruction)
      setNotice('内部执行完成，进入待人工审核')
      refresh()
    } catch (e) { setError(e.message || '内部执行失败') }
  }

  const execExternal = async (st) => {
    const instruction = window.prompt(`外部发起章节「${SECTION_TITLES[st.section_type] || st.section_type}」\n（经 TASK-005 Gateway，Gate A 人工审批不可绕）\n请输入生成指令：`) || ''
    try {
      await api.pgExecuteExternal(st.section_task_id, instruction)
      setNotice('已发起外部任务（经 Gateway，待 Gate A 审批）')
      refresh()
    } catch (e) { setError(e.message || '外部发起失败') }
  }

  const advanceExternal = async (st) => {
    try {
      const r = await api.pgAdvanceExternal(st.section_task_id)
      setNotice(r.note || '外部状态已推进')
      refresh()
    } catch (e) { setError(e.message || '推进失败') }
  }

  const reviewSection = async (st, approved) => {
    const op = approved ? '接受' : '拒绝'
    const notes = window.prompt(`Human Review：确认${op}章节「${SECTION_TITLES[st.section_type] || st.section_type}」？\n（职责分离：计划创建者不得审核自己计划；AI 推荐 ≠ 已批准）\n请输入审核意见：`)
    if (notes === null) return
    try {
      await api.pgReviewSection(st.section_task_id, approved, notes)
      setNotice(`章节已${op}`)
      refresh()
    } catch (e) { setError(e.message || '审核失败') }
  }

  const retrySection = async (st) => {
    try {
      await api.pgRetrySection(st.section_task_id)
      setNotice('章节已重试')
      refresh()
    } catch (e) { setError(e.message || '重试失败') }
  }

  const cancelSection = async (st) => {
    const reason = window.prompt('请输入取消原因')
    if (!reason) return
    try {
      await api.pgCancelSection(st.section_task_id, reason)
      setNotice('章节已取消')
      refresh()
    } catch (e) { setError(e.message || '取消失败') }
  }

  // ---- 派生数据 ----
  const [pasteFor, setPasteFor] = useState(null)
  const [pasteText, setPasteText] = useState('')
  const [pasteExecutor, setPasteExecutor] = useState('WorkBuddy')
  const [taskPkg, setTaskPkg] = useState(null)
  const [pkgLoading, setPkgLoading] = useState(false)
  const [outlines, setOutlines] = useState([])
  const [outlineEditing, setOutlineEditing] = useState(null)
  const sections = plan?.sections || []
  const citations = (plan?.citation_trace) || null

  return (
    <div className="p-6 max-w-6xl mx-auto">
      <div className="mb-4">
        <h1 className="text-xl font-bold text-gray-900 flex items-center gap-2">
          <FileText size={22} className="text-indigo-600" />
          方案生成工作台
        </h1>
        <p className="text-sm text-gray-500 mt-1">
          红线条例：AI 推荐 ≠ 已批准（须人工显式审核）；仅生成 Draft（组装恒 HUMAN_REVIEW_REQUIRED，不写 final）。
        </p>
      </div>

      {error && (
        <div className="mb-3 px-3 py-2 rounded bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-center gap-2">
          <AlertTriangle size={14} /> {error}
          <button className="ml-auto text-rose-500" onClick={() => setError('')}>✕</button>
        </div>
      )}
      {notice && (
        <div className="mb-3 px-3 py-2 rounded bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm flex items-center gap-2">
          <CheckCircle size={14} /> {notice}
          <button className="ml-auto text-emerald-500" onClick={() => setNotice('')}>✕</button>
        </div>
      )}

      {/* 1. 计划创建与列表 */}
      <Panel title="生成计划" icon={ListChecks}>
        <div className="flex flex-wrap items-end gap-3 mb-4">
          <div>
            <label className="block text-xs text-gray-500 mb-1">Bid 项目 ID</label>
            <input className="border rounded px-2 py-1 text-sm w-28" value={newPlan.bid_id}
              onChange={(e) => setNewPlan({ ...newPlan, bid_id: e.target.value })} placeholder="如 1" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">生成策略</label>
            <select className="border rounded px-2 py-1 text-sm" value={newPlan.generation_strategy}
              onChange={(e) => setNewPlan({ ...newPlan, generation_strategy: e.target.value })}>
              <option value="mixed">混合（mixed）</option>
              <option value="internal">内部（internal）</option>
              <option value="external">外部（external）</option>
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">目标方案 ID（可选）</label>
            <input className="border rounded px-2 py-1 text-sm w-28" value={newPlan.solution_id}
              onChange={(e) => setNewPlan({ ...newPlan, solution_id: e.target.value })} placeholder="Solution ID" />
          </div>
          <button className="px-3 py-1.5 bg-indigo-600 text-white rounded text-sm" onClick={createPlan}>
            创建计划
          </button>
        </div>
        {plans.length === 0 ? <EmptyBlock text="暂无生成计划" /> : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-gray-500 border-b">
                <th className="py-2">计划</th><th>Bid</th><th>策略</th><th>状态</th><th>版本</th><th>创建时间</th>
              </tr>
            </thead>
            <tbody>
              {plans.map((p) => (
                <tr key={p.plan_id}
                  className={`border-b cursor-pointer hover:bg-indigo-50 ${selectedPlanId === p.plan_id ? 'bg-indigo-50' : ''}`}
                  onClick={() => setSelectedPlanId(p.plan_id)}>
                  <td className="py-2 font-medium">#{p.plan_id}</td>
                  <td>{p.bid_id}</td>
                  <td>{p.generation_strategy}</td>
                  <td><StatusTag status={p.status} /></td>
                  <td>{p.version}</td>
                  <td className="text-gray-500">{p.created_at ? String(p.created_at).slice(0, 16).replace('T', ' ') : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      {!plan ? <EmptyBlock text="请选择或创建一个生成计划" /> : (
        <>
          {/* 计划聚合状态 */}
          <Panel title="计划状态聚合" icon={GitBranch} actions={
            <div className="flex gap-2">
              <button className="px-2 py-1 text-xs border rounded" onClick={refresh}>
                <RefreshCw size={12} className="inline mr-1" />刷新
              </button>
              <button className="px-2 py-1 text-xs bg-indigo-600 text-white rounded" onClick={generateSections}>
                展开章节任务
              </button>
            </div>
          }>
            {planStatus ? (
              <div className="flex flex-wrap gap-6 text-sm">
                <KV k="聚合状态" v={planStatus.aggregate} />
                <KV k="章节总数" v={planStatus.sections} />
                <KV k="已接受" v={planStatus.accepted} />
                <KV k="失败/拒绝" v={planStatus.failed} />
              </div>
            ) : <EmptyBlock text="暂无聚合状态" />}
          </Panel>

          {/* 2. 招标要求与评分项 */}
          <Panel title="招标要求与评分项（只读上下文）" icon={BookOpen}>
            {!context ? <EmptyBlock text="暂无上下文" /> : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <div className="text-xs font-semibold text-gray-600 mb-2">
                    招标要求（{context.requirements?.length || 0}）
                  </div>
                  {(context.requirements || []).length === 0 ? <EmptyBlock text="无要求" /> : (
                    <ul className="space-y-1 max-h-48 overflow-auto">
                      {context.requirements.map((r) => (
                        <li key={r.id} className="text-sm border rounded px-2 py-1">
                          <span className="font-medium">{r.name}</span>
                          <span className="ml-2 text-xs text-gray-500">{r.category} / {r.requirement_type}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <div className="text-xs font-semibold text-gray-600 mb-2">
                    评分项（{context.score_items?.length || 0}）
                  </div>
                  {(context.score_items || []).length === 0 ? <EmptyBlock text="无评分项" /> : (
                    <ul className="space-y-1 max-h-48 overflow-auto">
                      {context.score_items.map((s) => (
                        <li key={s.id} className="text-sm border rounded px-2 py-1 flex justify-between">
                          <span>{s.name}</span>
                          <span className="text-xs text-gray-500">权重 {s.weight} / 满分 {s.max_score}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </Panel>

          {/* 3+4. 章节规划 & 生成状态 */}
          <Panel title="章节规划与生成状态" icon={Layers}>
            {sections.length === 0 ? <EmptyBlock text="尚未展开章节任务，请点击「展开章节任务」" /> : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-gray-500 border-b">
                    <th className="py-2">章节</th><th>模式</th><th>状态</th><th>置信度</th><th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {sections.map((st) => (
                    <tr key={st.section_task_id} className="border-b align-top">
                      <td className="py-2 font-medium">{SECTION_TITLES[st.section_type] || st.section_type}</td>
                      <td className="text-gray-600">{st.execution_mode}</td>
                      <td><StatusTag status={st.status} /></td>
                      <td className="text-gray-600">{st.confidence != null ? st.confidence.toFixed(2) : '—'}</td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          <button className="px-2 py-0.5 text-xs border rounded"
                            disabled={pkgLoading}
                            onClick={() => openTaskPackage(st)}>查看任务包</button>
                          {EXECUTABLE.includes(st.status) && st.execution_mode === 'internal' && (
                            <button className="px-2 py-0.5 text-xs bg-cyan-600 text-white rounded" onClick={() => execInternal(st)}>内部执行</button>
                          )}
                          {EXECUTABLE.includes(st.status) && st.execution_mode === 'external' && (
                            <button className="px-2 py-0.5 text-xs bg-violet-600 text-white rounded" onClick={() => execExternal(st)}>外部发起</button>
                          )}
                          {st.execution_mode === 'external' && ['QUEUED', 'GENERATING', 'GENERATED', 'VALIDATING'].includes(st.status) && (
                            <button className="px-2 py-0.5 text-xs border rounded" onClick={() => advanceExternal(st)}>推进</button>
                          )}
                          {st.execution_mode === 'external' && ['QUEUED', 'GENERATING', 'GENERATED', 'VALIDATING'].includes(st.status) && (
                            <button className="px-2 py-0.5 text-xs bg-violet-500 text-white rounded"
                              onClick={() => { setPasteFor(st.section_task_id); setPasteText('') }}>粘贴结果</button>
                          )}
                          {REVIEWABLE.includes(st.status) && (
                            <>
                              <button className="px-2 py-0.5 text-xs bg-emerald-600 text-white rounded" onClick={() => reviewSection(st, true)}>接受</button>
                              <button className="px-2 py-0.5 text-xs bg-rose-600 text-white rounded" onClick={() => reviewSection(st, false)}>拒绝</button>
                            </>
                          )}
                          {RETRYABLE.includes(st.status) && (
                            <button className="px-2 py-0.5 text-xs border rounded" onClick={() => retrySection(st)}>重试</button>
                          )}
                          {!['ASSEMBLED', 'CANCELLED'].includes(st.status) && (
                            <button className="px-2 py-0.5 text-xs text-gray-500 border rounded" onClick={() => cancelSection(st)}>取消</button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          {/* 外部执行端结果回传 */}
          {pasteFor && (
            <Panel title="粘贴外部执行端结果" icon={FileText}>
              <div className="mb-2 text-xs text-gray-500">
                把外部执行端（WorkBuddy / 豆包 / 其他 AI）按任务包生成的正文粘贴回来。
                平台只会存为<b>待审核草稿</b>，经人工接受后才形成正式版本。
              </div>
              <div className="flex items-center gap-2 mb-2">
                <span className="text-xs text-gray-500">执行端</span>
                <select className="border rounded px-2 py-1 text-xs"
                  value={pasteExecutor}
                  onChange={(e) => setPasteExecutor(e.target.value)}>
                  <option value="WorkBuddy">WorkBuddy</option>
                  <option value="豆包">豆包</option>
                  <option value="中转站">中转站</option>
                  <option value="本地模型">本地模型</option>
                </select>
              </div>
              <textarea className="w-full border rounded p-2 text-xs" rows={10}
                placeholder="在此粘贴正文…"
                value={pasteText}
                onChange={(e) => setPasteText(e.target.value)} />
              <div className="flex gap-2 mt-2">
                <button className="px-3 py-1 text-xs bg-violet-600 text-white rounded"
                  onClick={() => submitExternalResult({ section_task_id: pasteFor })}>提交回传</button>
                <button className="px-3 py-1 text-xs border rounded"
                  onClick={() => { setPasteFor(null); setPasteText('') }}>取消</button>
              </div>
            </Panel>
          )}


          {/* 评分点编写思路与框架大纲（人工可改、确认后进入任务包） */}
          {selectedPlanId && (
            <Panel title="评分点编写思路与框架大纲" icon={Layers}>
              <div className="mb-2 text-xs text-gray-500">
                按真实评分项生成各章节的编写思路与框架大纲；生成后一律为<b>未确认草稿</b>，
                请逐章节核对或改写后再确认。<b>只有确认后的大纲</b>才会进入章节任务包，
                供平台内部或外部执行端（豆包 / WorkBuddy / 灵犀）据此编写。
              </div>
              <div className="mb-2">
                <div className="text-xs text-gray-500 mb-1">项目概况（可选，供 AI 起草时使用）</div>
                <textarea className="w-full border rounded p-2 text-xs" rows={3}
                  placeholder="例如：本项目为某市智慧城市政务云平台建设，含基础设施、数据中台、应用集成三大部分…"
                  value={outlineContext}
                  onChange={(e) => setOutlineContext(e.target.value)} />
              </div>
              <div className="flex gap-2 mb-2">
                <button className="px-2 py-1 text-xs bg-violet-600 text-white rounded"
                  onClick={() => generateOutlines(false)}>规则生成</button>
                <button className="px-2 py-1 text-xs bg-emerald-600 text-white rounded"
                  onClick={() => generateOutlines(true)}>用 AI 起草</button>
              </div>

              {outlines.length === 0 ? (
                <EmptyBlock text="尚未生成。点击上方「生成编写思路与大纲」开始" />
              ) : (
                outlines.map((row) => (
                  <div key={row.id} className="border rounded p-2 mb-2">
                    <div className="flex items-center justify-between">
                      <div className="text-sm font-medium">
                        {row.section_title}
                        <span className="ml-2 text-xs text-gray-500">
                          评分项 {row.score_item_ids?.length || 0} 个
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Tag tone={row.status === 'CONFIRMED' ? 'green' : 'gray'}>
                          {row.status === 'CONFIRMED' ? '已确认' : '未确认'}
                        </Tag>
                        {outlineEditing === row.id ? (
                          <>
                            <button className="px-2 py-0.5 text-xs bg-emerald-600 text-white rounded"
                              onClick={() => saveOutline(row, true)}>保存并确认</button>
                            <button className="px-2 py-0.5 text-xs border rounded"
                              onClick={() => saveOutline(row, false)}>仅保存</button>
                            <button className="px-2 py-0.5 text-xs text-gray-500 border rounded"
                              onClick={() => { setOutlineEditing(null); loadOutlines() }}>取消</button>
                          </>
                        ) : (
                          <button className="px-2 py-0.5 text-xs border rounded"
                            onClick={() => setOutlineEditing(row.id)}>修改</button>
                        )}
                      </div>
                    </div>
                    {outlineEditing === row.id ? (
                      <div className="mt-2">
                        <div className="text-xs text-gray-500 mb-1">编写思路</div>
                        <textarea className="w-full border rounded p-2 text-xs" rows={8}
                          defaultValue={row.thinking}
                          onChange={(e) => { row.thinking = e.target.value }} />
                        <div className="text-xs text-gray-500 mb-1 mt-2">框架大纲</div>
                        <textarea className="w-full border rounded p-2 text-xs" rows={8}
                          defaultValue={row.outline}
                          onChange={(e) => { row.outline = e.target.value }} />
                      </div>
                    ) : (
                      <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-2">
                        <div>
                          <div className="text-xs text-gray-500 mb-1">编写思路</div>
                          <pre className="text-xs whitespace-pre-wrap max-h-48 overflow-auto border rounded p-2">{row.thinking}</pre>
                        </div>
                        <div>
                          <div className="text-xs text-gray-500 mb-1">框架大纲</div>
                          <pre className="text-xs whitespace-pre-wrap max-h-48 overflow-auto border rounded p-2">{row.outline}</pre>
                        </div>
                      </div>
                    )}
                  </div>
                ))
              )}
            </Panel>
          )}

          {/* 章节写作任务包（多执行端共用输入依据） */}
          {taskPkg && (
            <Panel title={`写作任务包 · ${taskPkg._title}`} icon={FileText}>
              <div className="mb-2 text-xs text-gray-500">
                以下为依据平台权威数据自动装配的写作依据。缺失项表示平台暂无该数据，
                请提示执行端不要编造。
              </div>
              <div className="flex gap-2 mb-2">
                <button className="px-2 py-1 text-xs bg-violet-600 text-white rounded"
                  onClick={copyPrompt}>复制提示词</button>
                <button className="px-2 py-1 text-xs border rounded"
                  onClick={() => setTaskPkg(null)}>关闭</button>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
                {[['必须响应项', taskPkg['必须响应项']],
                  ['评分项', taskPkg['评分项']],
                  ['投标策略', taskPkg['投标策略']],
                  ['产品与技术指标', taskPkg['产品与技术指标']]].map(([k, rows]) => (
                  <div key={k} className="border rounded p-2">
                    <div className="text-xs font-semibold mb-1">{k}（{rows?.length || 0}）</div>
                    {rows && rows.length > 0 ? (
                      <pre className="text-xs whitespace-pre-wrap max-h-40 overflow-auto">
{JSON.stringify(rows, null, 1)}
                      </pre>
                    ) : (
                      <div className="text-xs text-gray-400">平台暂无数据，请勿编造</div>
                    )}
                  </div>
                ))}
              </div>
              <div className="border rounded p-2">
                <div className="text-xs font-semibold mb-1">可直接粘贴给执行端的提示词</div>
                <pre className="text-xs whitespace-pre-wrap max-h-64 overflow-auto">{taskPkg.prompt}</pre>
              </div>
            </Panel>
          )}

          {/* 5+6. 来源引用 & Validation Findings */}
          <Panel title="来源引用与验证发现" icon={Package}>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <div className="text-xs font-semibold text-gray-600 mb-2">引用追溯（citation trace）</div>
                {citations ? (
                  <pre className="text-xs bg-gray-50 border rounded p-2 overflow-auto max-h-48">
                    {JSON.stringify(citations, null, 2)}
                  </pre>
                ) : <EmptyBlock text="无引用追溯" />}
              </div>
              <div>
                <div className="text-xs font-semibold text-gray-600 mb-2">章节验证发现</div>
                {sections.filter((s) => s.validation_findings).length === 0 ? <EmptyBlock text="无验证发现" /> : (
                  <ul className="space-y-1 max-h-48 overflow-auto">
                    {sections.filter((s) => s.validation_findings).map((s) => (
                      <li key={s.section_task_id} className="text-xs border rounded px-2 py-1">
                        <span className="font-medium">{SECTION_TITLES[s.section_type] || s.section_type}：</span>
                        <span className="text-gray-600">{JSON.stringify(s.validation_findings)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </Panel>

          {/* 8. Draft Preview + Version History */}
          <Panel title="组装草稿预览（Draft Preview）" icon={Eye} actions={
            <div className="flex gap-2">
              <button className="px-2 py-1 text-xs border rounded" onClick={loadPreview}>
                <Download size={12} className="inline mr-1" />加载预览
              </button>
              <button className="px-2 py-1 text-xs bg-indigo-600 text-white rounded" onClick={assemble}>
                组装草稿
              </button>
            </div>
          }>
            {!preview ? <EmptyBlock text="点击「加载预览」查看组装落点与版本历史" /> : (
              <div>
                <div className="flex flex-wrap gap-6 text-sm mb-3">
                  <KV k="当前版本" v={preview.current_version} />
                  <KV k="章节数" v={preview.chapters?.length || 0} />
                  <KV k="正文数" v={preview.contents?.length || 0} />
                  <KV k="人工复核" v={preview.human_review_required ? 'HUMAN_REVIEW_REQUIRED' : '—'} />
                </div>
                <div className="text-xs font-semibold text-gray-600 mb-1">版本历史</div>
                {(preview.version_history || []).length === 0 ? <EmptyBlock text="无版本历史" /> : (
                  <ul className="space-y-1 max-h-40 overflow-auto">
                    {preview.version_history.map((v) => (
                      <li key={v.version_no} className="text-xs border rounded px-2 py-1 flex justify-between">
                        <span>v{v.version_no}（{v.content_type}）{v.note ? ` — ${v.note}` : ''}</span>
                        <span className="text-gray-500">{v.created_at}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </Panel>

          {/* 9. Quality Gate */}
          <Panel title="质量门禁（Quality Gate）" icon={ShieldCheck} actions={
            <button className="px-2 py-1 text-xs bg-indigo-600 text-white rounded" onClick={runQuality}>
              运行质量门禁
            </button>
          }>
            {!quality ? <EmptyBlock text="点击「运行质量门禁」查看聚合结果" /> : (
              <div>
                <div className={`mb-3 px-3 py-2 rounded text-sm font-medium flex items-center gap-2 ${quality.passed ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>
                  {quality.passed ? <CheckCircle size={14} /> : <AlertTriangle size={14} />}
                  {quality.passed ? '通过（无严重阻断项）' : '存在阻断项，需人工处理'}
                  <span className="ml-auto text-xs">auto_approved = {String(quality.auto_approved)}（绝不自动批准）</span>
                </div>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm mb-3">
                  <KV k="缺失章节" v={(quality.missing_sections || []).length} />
                  <KV k="冲突章节" v={(quality.conflicting_sections || []).length} />
                  <KV k="低置信度" v={(quality.low_confidence_sections || []).length} />
                  <KV k="未审核" v={(quality.unreviewed_sections || []).length} />
                </div>
                {(quality.blocking_findings || []).length > 0 && (
                  <div>
                    <div className="text-xs font-semibold text-gray-600 mb-1">阻断项</div>
                    <ul className="space-y-1">
                      {quality.blocking_findings.map((b, i) => (
                        <li key={i} className="text-xs border-l-2 border-rose-400 bg-rose-50 rounded px-2 py-1">
                          <span className="font-medium">[{b.severity}] {b.kind}</span> — {b.message}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  )
}
