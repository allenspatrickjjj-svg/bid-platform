import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  PageTitle, Panel, Tag, EmptyBlock, LoadingBlock, notify,
  useProjects, useDashboard, ProjectSelect, useReload,
} from '../components'
import { useCurrentProject } from '../hooks/useProjectScope'
import { api, defaultTenant } from '../api'
import type {
  InquiryLetter, InquiryLetterSummary, InquiryLetterStatus,
} from '../api'
import {
  INQUIRY_STATUS_LABELS, INQUIRY_STATUS_TONES, inquiryNeedsAttention,
} from '../procurement'

/* ------------------------------------------------------------------
 * Phase 39.2 — 问题 / 问询函中心（/inquiries，canonical 域）
 *
 * 真实链路：新建疑问 → AI 起草（advisory，engine 诚实标注）→ 人工发函
 * （服务端记录 sent_by/sent_at）→ 登记回函 → 关闭。
 *
 * 红线：
 * - AI 只起草，前端不提供"一键发函"的隐式路径；发函必须人工点击确认；
 * - 状态机不可绕过（页面不提供直接改 status 的入口）；
 * - 渠道仅 email/platform/onsite/other（与后端一致）；
 * - legacy `inquiries` 保留只读展示（不做双写，历史数据不消失）。
 *
 * TD-13：零内联样式，全部为 styles.css 的 iq-* 语义类。
 * ------------------------------------------------------------------ */

interface LegacyInquiry {
  id: number | string
  question: string
  status?: string | null
  source?: string | null
  suggested?: string | null
}

interface LegacyDashboard {
  project: { name?: string | null }
  inquiries: LegacyInquiry[]
}

const TENDER_KEY = 'bid.inquiry.tenderId'

export default function InquiryCenter() {
  const [tenders, setTenders] = useState<Array<{ tender_id: number; code?: string | null; title?: string | null }>>([])
  const [tenderId, setTenderId] = useState<number | null>(() => {
    const raw = localStorage.getItem(TENDER_KEY)
    return raw ? Number(raw) : null
  })
  const [letters, setLetters] = useState<InquiryLetter[]>([])
  const [summary, setSummary] = useState<InquiryLetterSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const [form, setForm] = useState({
    topic: '', question: '', source_ref: '', reference_no: '',
  })
  const [replyFor, setReplyFor] = useState<number | null>(null)
  const [replyText, setReplyText] = useState('')
  const [replyRef, setReplyRef] = useState('')

  // legacy 只读区（不参与写路径）
  const projects = useProjects()
  const { projectId: pid, setProject: setPid } = useCurrentProject()
  const projectId = pid ?? undefined
  const [rk] = useReload()
  const legacy = useDashboard(projectId, rk) as LegacyDashboard | null

  const loadTenders = useCallback(async () => {
    try {
      const data = await api.listCanonicalTenders(defaultTenant()) as
        { tenders?: Array<{ tender_id: number }>; items?: Array<{ tender_id: number }> } | Array<{ tender_id: number }>
      // 后端 /api/canonical/tenders 契约为 { tenant_id, count, items }
      // （与 AnalysisCenter / SelectionWorkspace 同口径；Phase 64 修复按不存在的
      //  data.tenders 解析导致问询函页招标下拉恒空的缺陷）。
      const list = Array.isArray(data) ? data : (data.items || data.tenders || [])
      setTenders(list)
      setTenderId((prev) => {
        if (prev != null && list.some((t) => t.tender_id === prev)) return prev
        const first = list[0]
        return first ? first.tender_id : null
      })
    } catch (e) {
      setError((e as Error).message || '招标列表加载失败')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadLetters = useCallback(async (tid: number | null) => {
    setBusy(true); setError('')
    try {
      const data = await api.inqListLetters(tid != null ? { tender_id: tid } : {})
      setLetters(data.items)
      setSummary(data.summary)
    } catch (e) {
      setError((e as Error).message || '问询函加载失败')
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => { loadTenders() }, [loadTenders])
  useEffect(() => {
    if (tenderId != null) {
      localStorage.setItem(TENDER_KEY, String(tenderId))
    }
    void loadLetters(tenderId)
  }, [tenderId, loadLetters])

  const counters = useMemo(() => ({
    draft: summary?.counts?.DRAFT ?? 0,
    sent: summary?.counts?.SENT ?? 0,
    replied: summary?.counts?.REPLIED ?? 0,
    closed: summary?.counts?.CLOSED ?? 0,
  }), [summary])

  const createLetter = async () => {
    if (!form.topic.trim() || !form.question.trim()) {
      setError('请填写主题与待澄清问题')
      return
    }
    setBusy(true); setError('')
    try {
      await api.inqCreateLetter({
        topic: form.topic.trim(),
        question: form.question.trim(),
        source_ref: form.source_ref.trim() || undefined,
        reference_no: form.reference_no.trim() || undefined,
        tender_id: tenderId ?? undefined,
      })
      setForm({ topic: '', question: '', source_ref: '', reference_no: '' })
      notify('问询函已创建（草稿）', 'ok')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || '创建失败')
    } finally { setBusy(false) }
  }

  const draftLetter = async (row: InquiryLetter) => {
    setBusy(true); setError('')
    try {
      const out = await api.inqDraftLetter(row.id)
      notify(
        out.engine === 'llm'
          ? '已由大模型起草，请人工审阅后发函'
          : `已生成规则化草稿（${out.note || '未配置大模型'}），请人工改写后发函`,
        out.engine === 'llm' ? 'ok' : 'warn')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || 'AI 起草失败')
    } finally { setBusy(false) }
  }

  const sendLetter = async (row: InquiryLetter) => {
    if (!window.confirm('确认已向招标方发出该问询函？发函人与时间将记入审计。')) return
    setBusy(true); setError('')
    try {
      await api.inqSendLetter(row.id, { sent_channel: 'email' })
      notify('已登记发函', 'ok')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || '发函失败')
    } finally { setBusy(false) }
  }

  const submitReply = async (row: InquiryLetter) => {
    if (!replyText.trim()) {
      setError('请填写回函内容')
      return
    }
    setBusy(true); setError('')
    try {
      await api.inqReplyLetter(row.id, {
        reply_body: replyText.trim(),
        reply_ref: replyRef.trim() || undefined,
      })
      setReplyFor(null); setReplyText(''); setReplyRef('')
      notify('回函已登记', 'ok')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || '回函登记失败')
    } finally { setBusy(false) }
  }

  const closeLetter = async (row: InquiryLetter) => {
    setBusy(true); setError('')
    try {
      await api.inqCloseLetter(row.id)
      notify('问询函已关闭', 'ok')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || '关闭失败')
    } finally { setBusy(false) }
  }

  const cancelLetter = async (row: InquiryLetter) => {
    if (!window.confirm('确认取消该草稿？')) return
    setBusy(true); setError('')
    try {
      await api.inqCancelLetter(row.id)
      notify('草稿已取消', 'ok')
      await loadLetters(tenderId)
    } catch (e) {
      setError((e as Error).message || '取消失败')
    } finally { setBusy(false) }
  }

  if (loading) return <div className="iq-page"><LoadingBlock text="加载招标与问询函…" /></div>

  if (!pid) {
    return (
      <Panel title="请选择项目">
        <div className="iq-need-project">
          未选择当前项目。请在顶部「当前项目」中选择，或从「作战项目」进入。
          <div className="iq-need-project-hint">本页不会默认使用第一个项目。</div>
        </div>
      </Panel>
    )
  }

  return (
    <div className="iq-page">
      <PageTitle
        title="✉️ 问题 / 问询函中心"
        sub="AI 起草 → 人工发函 → 回函登记 → 关闭；全过程留痕可跟踪（AI 只起草，绝不自动发函）"
      />

      {error && <div className="iq-error">{error}</div>}

      <Panel title="招标与跟踪概览" extra={busy ? '处理中…' : ''}>
        <div className="iq-toolbar">
          <label className="iq-label" htmlFor="iq-tender">招标</label>
          <select id="iq-tender" className="iq-select"
                  value={tenderId ?? ''}
                  onChange={(e) => setTenderId(Number(e.target.value))}
                  disabled={busy || !tenders.length}>
            <option value="">（全部招标）</option>
            {tenders.map((t) => (
              <option key={t.tender_id} value={t.tender_id}>
                {t.code ? `${t.code} · ` : ''}{t.title ?? `招标 #${t.tender_id}`}
              </option>
            ))}
          </select>
          <div className="iq-counters">
            <span className="iq-counter">草稿 <b>{counters.draft}</b></span>
            <span className="iq-counter">已发函待回 <b>{counters.sent}</b></span>
            <span className="iq-counter">已回函 <b>{counters.replied}</b></span>
            <span className="iq-counter">已关闭 <b>{counters.closed}</b></span>
          </div>
        </div>
      </Panel>

      <Panel title="新建疑问（草稿）">
        <div className="iq-form">
          <div className="iq-field">
            <span className="iq-label">主题</span>
            <input className="iq-input" value={form.topic}
                   placeholder="如：存储容量描述不一致"
                   onChange={(e) => setForm({ ...form, topic: e.target.value })} />
          </div>
          <div className="iq-field">
            <span className="iq-label">原文依据</span>
            <input className="iq-input" value={form.source_ref}
                   placeholder="章节 / 页码 / 原文摘录"
                   onChange={(e) => setForm({ ...form, source_ref: e.target.value })} />
          </div>
          <div className="iq-field">
            <span className="iq-label">我方编号（选填）</span>
            <input className="iq-input" value={form.reference_no}
                   placeholder="如：XXCX-2026-001"
                   onChange={(e) => setForm({ ...form, reference_no: e.target.value })} />
          </div>
          <div className="iq-field iq-field-wide">
            <span className="iq-label">待澄清问题</span>
            <textarea className="iq-input iq-textarea" rows={3} value={form.question}
                      placeholder="如：P.32 要求 100TB，P.57 要求 120TB，以哪一处为准？"
                      onChange={(e) => setForm({ ...form, question: e.target.value })} />
          </div>
          <div className="iq-actions">
            <button type="button" className="iq-btn" onClick={createLetter} disabled={busy}>
              创建草稿
            </button>
          </div>
        </div>
      </Panel>

      <Panel title={`问询函清单（${letters.length}）`} extra={summary?.awaiting_reply ? `待回函 ${summary.awaiting_reply}` : ''}>
        {letters.length === 0 ? (
          <EmptyBlock>暂无问询函。上方创建草稿后，可用「AI 起草」生成正式函件正文。</EmptyBlock>
        ) : (
          <div className="iq-list">
            {letters.map((row) => {
              const status = row.status as InquiryLetterStatus
              const tone = INQUIRY_STATUS_TONES[status] ?? 'gray'
              const needs = inquiryNeedsAttention(row)
              return (
                <div key={row.id} className={'iq-item iq-item-' + status.toLowerCase()}>
                  <div className="iq-item-head">
                    <span className="iq-topic">{row.topic}</span>
                    <Tag tone={tone}>{INQUIRY_STATUS_LABELS[status] ?? row.status}</Tag>
                    {row.ai_engine && (
                      <Tag tone={row.ai_engine === 'llm' ? 'blue' : 'gray'}>
                        {row.ai_engine === 'llm' ? '大模型起草' : '规则化草稿'}
                      </Tag>
                    )}
                    {needs && <Tag tone="amber">待跟进</Tag>}
                  </div>
                  <div className="iq-meta">
                    <span>原文依据：{row.source_ref || '—'}</span>
                    <span>编号：{row.reference_no || '—'}</span>
                    {row.sent_at && <span>发函：{row.sent_at}（{row.sent_by || '—'} / {row.sent_channel || '—'}）</span>}
                    {row.replied_at && <span>回函：{row.replied_at}{row.reply_ref ? `（${row.reply_ref}）` : ''}</span>}
                  </div>
                  <div className="iq-question">疑问：{row.question}</div>
                  {row.draft_body && (
                    <details className="iq-draft">
                      <summary>函件正文（{row.draft_body.length} 字）</summary>
                      <pre className="iq-pre">{row.draft_body}</pre>
                      {row.ai_note && <div className="iq-note">AI 归因：{row.ai_note}</div>}
                    </details>
                  )}
                  {row.reply_body && (
                    <details className="iq-draft">
                      <summary>回函内容</summary>
                      <pre className="iq-pre">{row.reply_body}</pre>
                    </details>
                  )}

                  {replyFor === row.id && (
                    <div className="iq-reply">
                      <textarea className="iq-input iq-textarea" rows={3}
                                placeholder="粘贴招标方回函要点"
                                value={replyText}
                                onChange={(e) => setReplyText(e.target.value)} />
                      <input className="iq-input" placeholder="回函文号（选填）"
                             value={replyRef}
                             onChange={(e) => setReplyRef(e.target.value)} />
                      <div className="iq-actions">
                        <button type="button" className="iq-btn"
                                onClick={() => submitReply(row)} disabled={busy}>
                          保存回函
                        </button>
                        <button type="button" className="iq-btn iq-btn-ghost"
                                onClick={() => { setReplyFor(null); setReplyText(''); setReplyRef('') }}>
                          取消
                        </button>
                      </div>
                    </div>
                  )}

                  <div className="iq-actions">
                    {status === 'DRAFT' && (
                      <button type="button" className="iq-btn-sm" disabled={busy}
                              onClick={() => draftLetter(row)}>
                        AI 起草
                      </button>
                    )}
                    {status === 'DRAFT' && (
                      <button type="button" className="iq-btn-sm iq-btn-primary" disabled={busy}
                              onClick={() => sendLetter(row)}>
                        确认发函
                      </button>
                    )}
                    {status === 'SENT' && (
                      <button type="button" className="iq-btn-sm" disabled={busy}
                              onClick={() => { setReplyFor(row.id); setReplyText(''); setReplyRef('') }}>
                        登记回函
                      </button>
                    )}
                    {(status === 'SENT' || status === 'REPLIED') && (
                      <button type="button" className="iq-btn-sm iq-btn-ghost" disabled={busy}
                              onClick={() => closeLetter(row)}>
                        关闭
                      </button>
                    )}
                    {status === 'DRAFT' && (
                      <button type="button" className="iq-btn-sm iq-btn-danger" disabled={busy}
                              onClick={() => cancelLetter(row)}>
                        取消草稿
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </Panel>

      <Panel title="历史疑问（legacy 只读）" extra={projectId ? '' : '请选择项目'}>
        <div className="iq-toolbar">
          <ProjectSelect projects={projects} value={projectId} onChange={setPid} />
          <span className="iq-note">
            旧版疑问仅只读展示（不做双写）；如需纳入 AI 起草与发函跟踪，请在上方新建问询函。
          </span>
        </div>
        {!legacy ? <LoadingBlock compact /> : (
          legacy.inquiries.length === 0 ? (
            <EmptyBlock compact>该项目暂无历史疑问记录</EmptyBlock>
          ) : (
            <ul className="iq-legacy">
              {legacy.inquiries.map((it) => (
                <li key={it.id} className="iq-legacy-item">
                  <Tag tone="gray">{it.status || '未知'}</Tag>
                  <span className="iq-legacy-text">{it.question}</span>
                </li>
              ))}
            </ul>
          )
        )}
      </Panel>
    </div>
  )
}
